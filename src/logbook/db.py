"""Logbook 异步数据库操作层 (asyncpg + PostgreSQL 18)

特性:
- 二进制协议直连，零外部 C 库依赖
- 连接池严格硬锁 (min_size=1, max_size=3, 符合 CPU*2 黄金法则)
- 双平面 Schema 隔离自动路由
- 向量 HNSW 距离与全文混合召回
"""

import asyncio
import logging
import os
import json
import math
import re
from contextlib import asynccontextmanager
from datetime import datetime, date
from decimal import Decimal
from typing import Any
import asyncpg
from .observability import log_event, stage_timer
from .models import (
    Project, slug_to_schema_name,
    Dataset, DataRecord
)
from .normalizer import (
    embedding_text_hash,
    extract_record_embed_text,
    record_content_hash,
)
from .time_sync import get_beijing_now

logger = logging.getLogger(__name__)


# LIMIT 统一钳制上限 (P1-4: 防 f-string 注入面 + 防 token 肥胖)
MAX_LIMIT = 200

# 混合检索融合参数 (RRF, reciprocal rank fusion)
HYBRID_RRF_K = 60
HYBRID_POOL_MIN = 30
HYBRID_POOL_FACTOR = 2
HYBRID_POOL_MAX = 100
# 通道权重: 对称 RRF (1:1) 是标准做法; 早期把全文降权到 0.5 会让"文号精确命中"
# 排到 30 条向量近邻之后 (实测 drop 出前 10), 故恢复等权。
HYBRID_VECTOR_WEIGHT = float(os.getenv("LOGBOOK_HYBRID_VECTOR_WEIGHT", "1.0"))
HYBRID_FULLTEXT_WEIGHT = float(os.getenv("LOGBOOK_HYBRID_FULLTEXT_WEIGHT", "1.0"))
# 文号精确通道: 结构化标识符查询 (如 财税〔2019〕13号) 必须压过语义近邻
HYBRID_EXACT_WEIGHT = float(os.getenv("LOGBOOK_HYBRID_EXACT_WEIGHT", "3.0"))
# 关键词覆盖度加成: 空格分隔查询在已召回候选内按命中词占比微调排序 (零额外 I/O)
HYBRID_KEYWORD_BOOST = float(os.getenv("LOGBOOK_HYBRID_KEYWORD_BOOST", "0.15"))
# 中文多关键词通道 (pg_trgm): 表达式必须与 sql/24_trgm_keyword_index.sql 的索引逐字一致,
# 否则规划器认不出索引, 又会退回全表子串扫描 (生产实测 3 词 5.8s)。
TRGM_TEXT_EXPR = "coalesce(payload->>'text', '') || ' ' || coalesce(payload->>'body', '')"
HYBRID_TRGM_WEIGHT = float(os.getenv("LOGBOOK_HYBRID_TRGM_WEIGHT", "1.0"))
# pg_trgm 无法为少于 3 字符的 LIKE 模式抽取三元组, 2 字词进该通道会退化成全表扫描
TRGM_MIN_TOKEN_LEN = 3
TRGM_MAX_TOKENS = 4

# 法规简称归一: 用户嘴里是"税收征管法", 库里标题是"中华人民共和国税收征收管理法",
# 两者字符串不共享前缀, 全文/trgm 通道都命中不了, 只能靠向量排到第 9~10 名。
# 这里把简称还原成全称, 再走标题通道 (doc_no / parent_doc_no 子串匹配) 精确召回。
LAW_NAME_ALIASES = {
    "税收征管法": "税收征收管理法",
    "征管法": "税收征收管理法",
    "个税法": "个人所得税法",
    "企税法": "企业所得税法",
    "增值税条例": "增值税暂行条例",
    "发票管理办法": "发票管理办法",
}
HYBRID_TITLE_WEIGHT = float(os.getenv("LOGBOOK_HYBRID_TITLE_WEIGHT", "2.5"))


def law_name_variants(text: str) -> list[str]:
    """从查询里抽出具名法规 (简称已归一到全称), 供标题通道精确召回。"""
    raw = (text or "").strip()
    if not raw:
        return []
    variants: list[str] = []
    for alias, full in LAW_NAME_ALIASES.items():
        if alias in raw and full not in variants:
            variants.append(full)
    return variants

# 结构化文号特征: 年份方括号、第 N 号、〔…〕 包裹
DOCNO_IDENTIFIER_RE = re.compile(r"[〔\[【（(]\s*(?:19|20)\d{2}\s*[〕\]】）)]|第\s*\d+\s*号")
# 全角/半角括号归一, 便于"财税[2019]13号"命中库内"财税〔2019〕13号"
_DOCNO_BRACKET_MAP = str.maketrans({"[": "〔", "]": "〕", "【": "〔", "】": "〕", "（": "(", "）": ")"})


def looks_like_doc_number(text: str) -> bool:
    """判断查询是否形如文号 (年份方括号 / 第N号), 用于开启文号精确通道。"""
    value = (text or "").strip()
    if not value or len(value) > 60:
        return False
    return bool(DOCNO_IDENTIFIER_RE.search(value))


def doc_number_variants(text: str) -> list[str]:
    """生成文号归一化变体 (去空白 + 括号全半角互转), 去重保序。"""
    base = re.sub(r"\s+", "", (text or "").strip())
    if not base:
        return []
    variants: list[str] = []
    for candidate in (base, base.translate(_DOCNO_BRACKET_MAP)):
        if candidate and candidate not in variants:
            variants.append(candidate)
    return variants


def _like_prefix_pattern(prefix: str) -> str:
    """把文号前缀转成 LIKE 模式 (转义 % / _ / \\, 追加 '#%')。

    片段号形如 "父单号#A001"; 用常量 LIKE 模式而不是相关子查询 starts_with,
    规划器才能对 (project_id, doc_no text_pattern_ops) 索引做 BitmapOr。
    """
    escaped = prefix.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
    return escaped + "#%"


def keyword_tokens(text: str, max_tokens: int = 6) -> list[str]:
    """把"小微企业 增值税 免税"这类空格分隔查询拆成关键词; 整句问法返回空。

    Postgres simple 分词不切中文, 整句会变成一个 lexeme, tsvector 通道对中文整句
    检索等于失效; 关键词式查询改走子串匹配 (strpos), 不依赖分词器。
    """
    tokens = [t for t in re.split(r"\s+", (text or "").strip()) if len(t) >= 2]
    if len(tokens) < 2:
        return []
    return tokens[:max_tokens]


def trgm_tokens(text: str, max_tokens: int = TRGM_MAX_TOKENS) -> list[str]:
    """抽取可走 pg_trgm 索引的关键词: 空格分隔、长度 >= 3、剔除 LIKE 通配符。

    pg_trgm 对少于 3 个字符的 LIKE 模式抽不出三元组, 2 字词 (如"免税") 送进该通道
    会让规划器退化回全表扫描, 故在此过滤; 长词更具体, 排序后优先保留, 同时把
    AND 条件收得更紧、命中集更小。
    """
    tokens: list[str] = []
    for raw in re.split(r"\s+", (text or "").strip()):
        cleaned = raw.replace("%", "").replace("_", "").replace("\\", "")
        if len(cleaned) < TRGM_MIN_TOKEN_LEN or not any(ch.isalnum() for ch in cleaned):
            continue
        if cleaned not in tokens:
            tokens.append(cleaned)
    if len(tokens) < 2:
        return []
    tokens.sort(key=len, reverse=True)
    return tokens[:max_tokens]

# 时效加权: 仅对法规类数据集生效, 依据 payload 中已采集的时效列
VALIDITY_AWARE_DATASETS = {"tax_regulation", "tax_regulation_article"}
INVALID_VALIDITY = {
    "abolished",
    "repealed",
    "invalid",
    "expired",
    "失效",
    "废止",
    "已废止",
    "已失效",
}
VALIDITY_PENALTY = float(os.getenv("LOGBOOK_VALIDITY_PENALTY", "0.85"))
# 权威性先验: effect_level='other' 多为政策指引/公报汇编 (派生解读), 正式发文优先
AUTHORITY_PENALTY = float(os.getenv("LOGBOOK_AUTHORITY_PENALTY", "0.95"))

# 时效意图: 查询显式要"最新/现行"时, 给近年法规小幅加权 (仅法规数据集)
RECENCY_INTENT_RE = re.compile(r"最新|最新版|现行|现在|目前|当前|今年|新规")
RECENCY_BOOST = float(os.getenv("LOGBOOK_RECENCY_BOOST", "0.03"))
RECENCY_WINDOW_YEARS = 3
_YEAR_RE = re.compile(r"(?:19|20)\d{2}")


def doc_year(entry: dict[str, Any]) -> int | None:
    """从 payload / 文号 / 标题中提取法规年份, 用于时效意图加权。"""
    payload = entry.get("payload") if isinstance(entry, dict) else None
    if not isinstance(payload, dict):
        payload = {}
    for raw in (
        payload.get("formulated_year"),
        payload.get("parent_doc_no"),
        entry.get("doc_no") if isinstance(entry, dict) else None,
        payload.get("title"),
        payload.get("law_title"),
    ):
        if raw is None or isinstance(raw, (dict, list)):
            continue
        m = _YEAR_RE.search(str(raw))
        if m:
            return int(m.group(0))
    return None


def recency_factor(year: int | None, query_text: str | None, current_year: int | None = None) -> float:
    """时效意图加权系数: 仅当查询含"最新/现行"等词时, 近 3 年线性加成。"""
    if not year or not query_text or not RECENCY_INTENT_RE.search(query_text):
        return 1.0
    current = current_year or date.today().year
    age = max(0, current - year)
    if age >= RECENCY_WINDOW_YEARS:
        return 1.0
    return 1.0 + RECENCY_BOOST * (1.0 - age / RECENCY_WINDOW_YEARS)

# 批量写入单语句超时: 大 payload 或 GIN pending list 清理在慢磁盘上可能耗时数分钟。
# 2026-12-29 事故: trgm pending list 清理 270s > 原 180s 预算，清理随事务回滚后
# 每次 INSERT 重复触发，形成永久 180s 超时。默认值已按实测上调。
BULK_STATEMENT_TIMEOUT = float(os.getenv("LOGBOOK_BULK_TIMEOUT", "600"))
BULK_TOTAL_TIMEOUT = max(1.0, float(os.getenv("LOGBOOK_BULK_TOTAL_TIMEOUT", "900")))
BULK_MAX_RECORDS = max(1, int(os.getenv("LOGBOOK_BULK_MAX_RECORDS", "1000")))
BULK_WRITE_CONCURRENCY = max(1, int(os.getenv("LOGBOOK_BULK_WRITE_CONCURRENCY", "1")))
BULK_QUEUE_TIMEOUT = max(1.0, float(os.getenv("LOGBOOK_BULK_QUEUE_TIMEOUT", "60")))
POOL_ACQUIRE_TIMEOUT = max(1.0, float(os.getenv("LOGBOOK_POOL_ACQUIRE_TIMEOUT", "30")))

# shared.records 上需要维护的 GIN 索引 (pending list 清理对象)
GIN_MAINTENANCE_INDEXES = (
    "idx_records_text_trgm",
    "idx_records_tsv",
    "idx_records_payload",
)


async def bulk_executemany(conn: asyncpg.Connection, sql: str, params: list[tuple]) -> None:
    """带可操作提示的 executemany：超时多半来自 GIN pending list 清理。"""
    try:
        await conn.executemany(sql, params, timeout=BULK_STATEMENT_TIMEOUT)
    except TimeoutError as exc:
        raise TimeoutError(
            f"批量写入语句超过 {BULK_STATEMENT_TIMEOUT:.0f}s 被取消，事务已回滚。"
            "常见原因是 GIN 索引 pending list 清理（大文本批量入库后）超时；"
            "请执行 `logbook clean-gin` 清理 pending list，"
            "或调大 LOGBOOK_BULK_TIMEOUT 后重试。"
        ) from exc


class Database:
    @staticmethod
    def _clamp_limit(limit: int | None, default: int = 50) -> int:
        """钳制 LIMIT 到 [1, MAX_LIMIT]，非法值回落 default。"""
        try:
            n = int(limit)
        except (TypeError, ValueError):
            return default
        if n < 1:
            return default
        return min(n, MAX_LIMIT)

    def __init__(self, database_url: str | None = None):
        db_url = database_url or os.getenv("DATABASE_URL")
        if db_url:
            from urllib.parse import urlparse
            u = urlparse(db_url)
            self.host = u.hostname or "127.0.0.1"
            self.port = u.port or 5432
            self.user = u.username or "postgres"
            self.password = u.password or ""
            self.database = u.path.lstrip("/") or "logbook"
        else:
            self.host = os.getenv("LOGBOOK_PG_HOST", "127.0.0.1")
            self.port = int(os.getenv("LOGBOOK_PG_PORT", "5432"))
            self.user = os.getenv("LOGBOOK_PG_USER", os.getenv("POSTGRES_USER", "logbook"))
            self.password = os.getenv("LOGBOOK_PG_PASSWORD", os.getenv("POSTGRES_PASSWORD", "logbook_dev_secret"))
            self.database = os.getenv("LOGBOOK_PG_DB", os.getenv("POSTGRES_DB", "logbook"))
        # 单用户模式 (0.9.0): identity 仅作为审计归属写入会话, 不再映射 PG 角色;
        # 系统面池 (self._system_pool) 仍以登录身份执行 DDL 等特权操作。
        self.identity: str | None = os.getenv("LOGBOOK_AGENT_ID", "").strip() or None
        self._pool: asyncpg.Pool | None = None
        self._system_pool: asyncpg.Pool | None = None
        self._runtime_loop: asyncio.AbstractEventLoop | None = None
        self._async_locks: dict[str, asyncio.Lock] = {}
        self._write_semaphore: asyncio.Semaphore | None = None
        self._write_semaphore_loop: asyncio.AbstractEventLoop | None = None
        self._datasets_and_records_schema_ensured: bool = False
        self._project_ready: set[str] = set()

    def _get_lock(self, name: str) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._runtime_loop is not loop:
            self._runtime_loop = loop
            self._async_locks.clear()
            self._project_ready.clear()
            self._datasets_and_records_schema_ensured = False
        lock = self._async_locks.get(name)
        if lock is None:
            lock = asyncio.Lock()
            self._async_locks[name] = lock
        return lock

    def _get_write_semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._write_semaphore is None or self._write_semaphore_loop is not loop:
            self._write_semaphore = asyncio.Semaphore(BULK_WRITE_CONCURRENCY)
            self._write_semaphore_loop = loop
        return self._write_semaphore

    @asynccontextmanager
    async def _write_gate(self):
        started = stage_timer()
        semaphore = self._get_write_semaphore()
        try:
            async with asyncio.timeout(BULK_QUEUE_TIMEOUT):
                await semaphore.acquire()
        except TimeoutError as exc:
            duration_ms = started.ms()
            log_event(
                logger,
                logging.WARNING,
                "database.write_queue_timeout",
                queue_wait_ms=duration_ms,
                queue_timeout_s=BULK_QUEUE_TIMEOUT,
                write_concurrency=BULK_WRITE_CONCURRENCY,
                pool_size=3,
            )
            raise TimeoutError(
                f"数据库写入队列等待超过 {BULK_QUEUE_TIMEOUT:.1f}s，"
                "请减少并发写入或稍后重试。"
            ) from exc
        try:
            yield started.ms()
        finally:
            semaphore.release()

    @asynccontextmanager
    async def _data_connection(self, *, timeout: float | None = None):
        started = stage_timer()
        try:
            conn = await self._pool.acquire(
                timeout=POOL_ACQUIRE_TIMEOUT if timeout is None else timeout
            )
        except TimeoutError as exc:
            duration_ms = started.ms()
            log_event(
                logger,
                logging.WARNING,
                "database.pool_acquire_timeout",
                pool_wait_ms=duration_ms,
                pool_timeout_s=POOL_ACQUIRE_TIMEOUT if timeout is None else timeout,
                pool_size=3,
            )
            raise TimeoutError(
                f"数据库连接池等待超过 "
                f"{POOL_ACQUIRE_TIMEOUT if timeout is None else timeout:.1f}s。"
            ) from exc
        pool_wait_ms = started.ms()
        try:
            yield conn, pool_wait_ms
        finally:
            await self._pool.release(conn)

    async def connect(self, plane: str = "data"):
        loop = asyncio.get_running_loop()
        async with self._get_lock(f"connect:{plane}"):
            if plane == "data":
                pool_attr, init_hook = "_pool", self._init_data_conn
            else:
                pool_attr, init_hook = "_system_pool", None
            pool = getattr(self, pool_attr)
            if pool is not None and getattr(pool, "_loop", None) != loop:
                setattr(self, pool_attr, None)
                try:
                    pool.terminate()
                except Exception:
                    pass
                pool = None

            if pool is None:
                # 20s 在 NAS 慢盘 + 大 payload 的批量写入上会误杀 (2026-12-03 实测);
                # 交互查询仍受 MCP 层时限约束, 这里放宽到 60s, 批量另有 BULK_STATEMENT_TIMEOUT。
                cmd_timeout = float(os.getenv("LOGBOOK_COMMAND_TIMEOUT", "60.0"))
                pool = await asyncpg.create_pool(
                    host=self.host,
                    port=self.port,
                    user=self.user,
                    password=self.password,
                    database=self.database,
                    min_size=1,
                    max_size=3,
                    command_timeout=cmd_timeout,
                    init=init_hook,
                    reset=self._reset_data_conn if plane == "data" else None,
                )
                setattr(self, pool_attr, pool)

    async def _init_data_conn(self, conn: asyncpg.Connection):
        """数据面连接初始化 (单用户模式): 定制计划 + 身份归属标注。

        0.9.0 起不再 SET ROLE, 也不再启用 RLS: 单用户下可见性判定恒为真,
        角色降权只会让全文检索失去 GIN 索引 (实测 47ms -> 970ms 热 / 13s 冷)。
        `logbook.agent` 仍写入会话, 用于审计与归属, 不参与权限判定。
        """
        # HNSW 近邻查询必须走定制计划: 一旦 PG 切到通用计划, 向量排序会退化为
        # 全表扫描 (实测 5k 行 250ms -> 2.5ms)。该 GUC 与会话身份无关, 先行设置。
        await conn.execute("SET plan_cache_mode = force_custom_plan")
        if self.identity:
            await conn.execute("SELECT set_config('logbook.agent', $1, false)", self.identity)

    async def _reset_data_conn(self, conn: asyncpg.Connection):
        """数据面连接归还钩子: 替换 asyncpg 默认 reset。

        默认 reset 会执行 RESET ALL, 把 init 钩子设置的 logbook.agent 会话
        变量清空 (角色保留但身份 GUC 丢失, RLS 语义被破坏); 此处改为归还时
        重新断言会话身份, 同时重置会话级 GUC 参数 (如 hnsw.ef_search, OPT-17)。
        """
        if self.identity:
            await conn.execute("SELECT set_config('logbook.agent', $1, false)", self.identity)
        try:
            await conn.execute("RESET hnsw.ef_search;")
        except Exception:
            pass

    async def _acquire_system(self) -> asyncpg.pool.Pool:
        """系统面连接池 (登录角色, 用于 DDL/授权/引导等特权操作)。"""
        await self.connect(plane="system")
        return self._system_pool

    def _data_plane_ready(self) -> bool:
        return self._pool is not None

    async def close(self):
        loop = asyncio.get_running_loop()
        async with self._get_lock("connect:data"):
            pool = self._pool
            self._pool = None
            self._project_ready.clear()
            self._datasets_and_records_schema_ensured = False
            if pool is not None:
                if getattr(pool, "_loop", None) != loop:
                    try:
                        pool.terminate()
                    except Exception:
                        pass
                else:
                    await pool.close()
        async with self._get_lock("connect:system"):
            spool = self._system_pool
            self._system_pool = None
            if spool is not None:
                if getattr(spool, "_loop", None) != loop:
                    try:
                        spool.terminate()
                    except Exception:
                        pass
                else:
                    await spool.close()

    async def ensure_project(self, project: str):
        """Ensure a project schema once per process and event loop.

        Schema/表 DDL 以系统面 (登录身份) 执行。
        """
        await self.connect()
        if project in self._project_ready:
            return
        async with self._get_lock(f"project:{project}"):
            if project in self._project_ready:
                return
            spool = await self._acquire_system()
            async with spool.acquire() as conn:
                await conn.execute("SELECT shared.init_project_schema($1)", project)
            self._project_ready.add(project)

    async def register_project(
        self,
        slug: str,
        title: str,
        description: str | None = None,
        schema_name: str | None = None
    ) -> Project:
        """注册新项目：初始化物理 Schema 并登记至 shared.projects 元数据中心 (系统面特权操作)。"""
        await self.connect()
        s_name = schema_name or slug_to_schema_name(slug)
        spool = await self._acquire_system()
        async with spool.acquire() as conn:
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS shared.projects (
                    slug VARCHAR(64) PRIMARY KEY,
                    schema_name VARCHAR(32) NOT NULL UNIQUE,
                    title VARCHAR(256) NOT NULL,
                    description TEXT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_projects_schema ON shared.projects(schema_name);
            """)
            await conn.execute("SELECT shared.init_project_schema($1)", s_name)
            # 若已存在同名 schema_name 但 slug 不同的历史记录，做幂等保护更新
            existing_by_schema = await conn.fetchval(
                "SELECT slug FROM shared.projects WHERE schema_name = $1", s_name
            )
            target_slug = existing_by_schema or slug

            row = await conn.fetchrow("""
                INSERT INTO shared.projects (slug, schema_name, title, description)
                VALUES ($1, $2, $3, $4)
                ON CONFLICT (slug) DO UPDATE
                SET schema_name = EXCLUDED.schema_name,
                    title = EXCLUDED.title,
                    description = COALESCE(EXCLUDED.description, shared.projects.description),
                    updated_at = CURRENT_TIMESTAMP
                RETURNING slug, schema_name, title, description, created_at, updated_at;
            """, target_slug, s_name, title, description)
            return Project(**dict(row))

    async def update_project(
        self,
        identifier: str,
        title: str | None = None,
        description: str | None = None,
    ) -> Project | None:
        """更新项目元数据 (title, description)。通过 slug 或 schema_name 匹配。"""
        await self.connect()
        proj = await self.get_project(identifier)
        if not proj:
            return None

        spool = await self._acquire_system()
        async with spool.acquire() as conn:
            row = await conn.fetchrow("""
                UPDATE shared.projects
                SET title = COALESCE($2, title),
                    description = COALESCE($3, description),
                    updated_at = CURRENT_TIMESTAMP
                WHERE slug = $1 OR schema_name = $1
                RETURNING slug, schema_name, title, description, created_at, updated_at;
            """, proj.slug, title, description)
            if row:
                return Project(**dict(row))
            return None

    async def get_project(self, identifier: str) -> Project | None:
        """按 slug (如 bpfio/brix) 或 schema_name (如 brix) 获取项目元数据。"""
        await self.connect()
        async with self._pool.acquire() as conn:
            has_table = await conn.fetchval("""
                SELECT EXISTS (
                    SELECT FROM information_schema.tables 
                    WHERE table_schema = 'shared' AND table_name = 'projects'
                );
            """)
            if has_table:
                row = await conn.fetchrow("""
                    SELECT slug, schema_name, title, description, created_at, updated_at
                    FROM shared.projects
                    WHERE slug = $1 OR schema_name = $1
                    LIMIT 1;
                """, identifier)
                if row:
                    return Project(**dict(row))

            # 兼容模式：若 shared.projects 未登记该 slug，但已存在同名物理 Schema
            # 或者根据 slug_to_schema_name 派生的 schema 存在，则向下兼容映射
            candidates = [identifier.lower()]
            try:
                cand = slug_to_schema_name(identifier)
                if cand not in candidates:
                    candidates.append(cand)
            except Exception:
                pass

            for sch in candidates:
                has_schema = await conn.fetchval("""
                    SELECT EXISTS (
                        SELECT FROM information_schema.schemata
                        WHERE schema_name = $1
                    );
                """, sch)
                if has_schema:
                    return Project(
                        slug=identifier,
                        schema_name=sch,
                        title=identifier,
                        description="系统内置/历史初始化项目"
                    )
            return None

    async def list_projects(self) -> list[Project]:
        """获取所有已注册项目元数据列表。"""
        await self.connect()
        async with self._pool.acquire() as conn:
            projects: dict[str, Project] = {}
            has_table = await conn.fetchval("""
                SELECT EXISTS (
                    SELECT FROM information_schema.tables 
                    WHERE table_schema = 'shared' AND table_name = 'projects'
                );
            """)
            if has_table:
                rows = await conn.fetch("""
                    SELECT slug, schema_name, title, description, created_at, updated_at
                    FROM shared.projects
                    ORDER BY created_at ASC;
                """)
                for r in rows:
                    p = Project(**dict(r))
                    projects[p.schema_name] = p

            schemata = await conn.fetch("""
                SELECT schema_name 
                FROM information_schema.schemata 
                WHERE schema_name NOT IN ('pg_catalog', 'information_schema', 'shared', 'public')
                  AND schema_name NOT LIKE 'pg_%'
                ORDER BY schema_name;
            """)
            for s in schemata:
                s_name = s["schema_name"].lower()
                if s_name not in projects:
                    projects[s_name] = Project(
                        slug=s_name,
                        schema_name=s_name,
                        title=s_name,
                        description="物理 Schema (未登记 Git 坐标)"
                    )
            return list(projects.values())

    # =========================================================================
    # P1-1: 项目简报 digest (供 mcp brief 工具消费，单包 ≤2K token)
    # =========================================================================

    async def brief_project(self, project_id: str, devlog_limit: int = 5) -> dict:
        """一次查询拼装项目全貌简报 (OPT-03 & OPT-07: 单次单表聚合，消灭 5 次网络 RTT)。

        返回 dict，键固定 (跨线接口契约，不得更改):
          - tasks_open:     未结任务 (planned/running/blocked) 精简列 list[dict]
          - findings_open:  未闭环发现 (open/infix/blocked) 精简列 list[dict]
          - waitings_open:  待办/阻塞中 (open) 精简列 list[dict]
          - batch_running:  running 批次 list[dict]
          - recent_devlogs: 最近 N 条手记 (id/task_id/title/updated_at) list[dict]
        """
        await self.connect()
        n = self._clamp_limit(devlog_limit, default=5)
        async with self._pool.acquire() as conn:
            rows = await conn.fetch("""
                SELECT dataset_code, doc_no AS id, entity_name, status, payload, updated_at
                FROM shared.records
                WHERE project_id = $1
                  AND (
                      (dataset_code = 'sys_task' AND status IN ('planned', 'running', 'blocked'))
                   OR (dataset_code = 'sys_finding' AND status IN ('open', 'infix', 'blocked'))
                   OR (dataset_code = 'sys_waiting' AND status = 'open')
                   OR (dataset_code = 'sys_batch' AND status = 'running')
                   OR (dataset_code = 'sys_devlog')
                  )
                ORDER BY updated_at DESC;
            """, project_id)

        tasks_open = []
        findings_open = []
        waitings_open = []
        batch_running = []
        recent_devlogs = []

        for r in rows:
            d_code = r["dataset_code"]
            p = r["payload"] if isinstance(r["payload"], dict) else json.loads(r["payload"] or "{}")
            if d_code == "sys_task":
                tasks_open.append({
                    "id": r["id"],
                    "title": r["entity_name"],
                    "status": r["status"],
                    "priority": p.get("priority", "P2"),
                    "assignee": p.get("assignee"),
                    "updated_at": r["updated_at"],
                })
            elif d_code == "sys_finding":
                findings_open.append({
                    "id": r["id"],
                    "severity": p.get("severity", "P2"),
                    "status": r["status"],
                    "task_id": p.get("task_id"),
                    "summary": p.get("summary") or r["entity_name"],
                })
            elif d_code == "sys_waiting":
                waitings_open.append({
                    "id": r["id"],
                    "category": p.get("category", "user"),
                    "owner": p.get("owner", "user"),
                    "description": p.get("description") or r["entity_name"],
                })
            elif d_code == "sys_batch":
                batch_running.append({
                    "id": r["id"],
                    "title": r["entity_name"],
                })
            elif d_code == "sys_devlog" and len(recent_devlogs) < n:
                recent_devlogs.append({
                    "id": p.get("devlog_id") or r["id"],
                    "task_id": p.get("task_id"),
                    "title": r["entity_name"],
                    "updated_at": r["updated_at"],
                })

        return {
            "tasks_open": tasks_open,
            "findings_open": findings_open,
            "waitings_open": waitings_open,
            "batch_running": batch_running,
            "recent_devlogs": recent_devlogs,
        }

    # =========================================================================
    # 通用事实引擎与数据集 (shared.datasets & shared.records) (0.5.0)
    # =========================================================================

    async def ensure_datasets_and_records_schema(self):
        """确保 shared.datasets 与 shared.records 物理表与索引就绪 (幂等)。"""
        await self.connect()
        if self._datasets_and_records_schema_ensured:
            return
        async with self._get_lock("datasets_records_schema"):
            if self._datasets_and_records_schema_ensured:
                return
            spool = await self._acquire_system()
            async with spool.acquire() as conn:
                await conn.execute("""
                CREATE TABLE IF NOT EXISTS shared.datasets (
                    code            VARCHAR(64) PRIMARY KEY,
                    name            VARCHAR(256) NOT NULL,
                    category        VARCHAR(32) NOT NULL DEFAULT 'general',
                    field_schema    JSONB NOT NULL DEFAULT '[]'::jsonb,
                    alias_map       JSONB NOT NULL DEFAULT '{}'::jsonb,
                    description     TEXT,
                    created_at      TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at      TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_datasets_category ON shared.datasets(category);

                CREATE TABLE IF NOT EXISTS shared.records (
                    id              BIGSERIAL PRIMARY KEY,
                    project_id      VARCHAR(64) NOT NULL,
                    dataset_code    VARCHAR(64) NOT NULL REFERENCES shared.datasets(code) ON DELETE RESTRICT,
                    parent_id       BIGINT REFERENCES shared.records(id) ON DELETE CASCADE,
                    batch_id        VARCHAR(64),
                    doc_no          VARCHAR(128) NOT NULL,
                    entity_name     VARCHAR(256),
                    amount          NUMERIC(18, 4) NOT NULL DEFAULT 0,
                    currency        VARCHAR(16) NOT NULL DEFAULT 'CNY',
                    event_date      DATE NOT NULL,
                    status          VARCHAR(32) NOT NULL DEFAULT 'recorded',
                    payload         JSONB NOT NULL DEFAULT '{}'::jsonb,
                    tsv_content     tsvector GENERATED ALWAYS AS (
                        to_tsvector('simple', coalesce(doc_no, '') || ' ' || coalesce(entity_name, '') || ' ' || payload::text)
                    ) STORED,
                    created_at      TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at      TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                );

                CREATE INDEX IF NOT EXISTS idx_records_scope ON shared.records (project_id, dataset_code, event_date);
                CREATE INDEX IF NOT EXISTS idx_records_doc ON shared.records (project_id, doc_no);
                CREATE INDEX IF NOT EXISTS idx_records_parent ON shared.records (parent_id) WHERE parent_id IS NOT NULL;
                CREATE INDEX IF NOT EXISTS idx_records_payload ON shared.records USING GIN (payload jsonb_path_ops);
                CREATE INDEX IF NOT EXISTS idx_records_tsv ON shared.records USING GIN (tsv_content);

                ALTER TABLE shared.records ADD COLUMN IF NOT EXISTS embedding vector(768);
                ALTER TABLE shared.records ADD COLUMN IF NOT EXISTS record_hash TEXT;
                ALTER TABLE shared.records ADD COLUMN IF NOT EXISTS embedding_text_hash TEXT;
                ALTER TABLE shared.records
                    ADD COLUMN IF NOT EXISTS embedding_status VARCHAR(16) NOT NULL DEFAULT 'pending';
                CREATE INDEX IF NOT EXISTS idx_records_vector_hnsw ON shared.records USING hnsw (embedding vector_cosine_ops)
                    WITH (m = 16, ef_construction = 64);
                CREATE INDEX IF NOT EXISTS idx_records_embedding_pending
                    ON shared.records (project_id, dataset_code, id)
                    WHERE embedding IS NULL;

                DO $auth$
                BEGIN
                    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'logbook_authenticated') THEN
                        GRANT SELECT, INSERT, UPDATE ON shared.datasets TO logbook_authenticated;
                        GRANT SELECT, INSERT, UPDATE, DELETE ON shared.records TO logbook_authenticated;
                        GRANT USAGE, SELECT ON SEQUENCE shared.records_id_seq TO logbook_authenticated;
                    END IF;
                END $auth$;
                """)
                # 单用户模式 (0.9.0): 不再启用 RLS, 也不再校验可见性策略;
                # 策略定义仍保留在库中, 需要多用户时可经 sql/ 迁移重新 ENABLE。
            self._datasets_and_records_schema_ensured = True

    async def clean_gin_pending_lists(
        self, indexes: list[str] | None = None
    ) -> dict[str, int]:
        """清理 shared.records 的 GIN 索引 pending list，返回 {索引: 清理页数}。

        大文本批量入库后 pending list 可能积累到分钟级清理量。在下一次普通 INSERT
        触发清理（并可能被 LOGBOOK_BULK_TIMEOUT 打断回滚）之前先主动清掉。
        """
        await self.connect()
        targets = [name.split(".")[-1] for name in (indexes or GIN_MAINTENANCE_INDEXES)]
        cleaned: dict[str, int] = {}
        async with self._write_gate():
            async with self._data_connection() as (conn, _pool_wait_ms):
                for name in targets:
                    qualified = name if "." in name else f"shared.{name}"
                    exists = await conn.fetchval(
                        "SELECT to_regclass($1) IS NOT NULL", qualified
                    )
                    if not exists:
                        continue
                    pages = await conn.fetchval(
                        "SELECT gin_clean_pending_list($1::regclass)", qualified
                    )
                    cleaned[qualified] = int(pages or 0)
        return cleaned

    async def upsert_dataset(self, dataset: Dataset) -> dict:
        """注册或更新数据集元数据规范 (幂等)。"""
        await self.ensure_datasets_and_records_schema()
        async with self._pool.acquire() as conn:
            sql = """
                INSERT INTO shared.datasets (
                    code, name, category, field_schema, alias_map, json_schema, description, created_at, updated_at
                ) VALUES ($1, $2, $3, $4::jsonb, $5::jsonb, $6::jsonb, $7, $8, $9)
                ON CONFLICT (code) DO UPDATE SET
                    name = EXCLUDED.name,
                    category = EXCLUDED.category,
                    field_schema = EXCLUDED.field_schema,
                    alias_map = EXCLUDED.alias_map,
                    json_schema = COALESCE(EXCLUDED.json_schema, shared.datasets.json_schema),
                    description = COALESCE(EXCLUDED.description, shared.datasets.description),
                    updated_at = EXCLUDED.updated_at
                RETURNING code, name, category, field_schema, alias_map, json_schema, description, created_at, updated_at;
            """
            row = await conn.fetchrow(
                sql,
                dataset.code,
                dataset.name,
                dataset.category,
                json.dumps(dataset.field_schema, ensure_ascii=False),
                json.dumps(dataset.alias_map, ensure_ascii=False),
                json.dumps(dataset.json_schema, ensure_ascii=False) if dataset.json_schema is not None else None,
                dataset.description,
                dataset.created_at,
                dataset.updated_at,
            )
            d = dict(row)
            if isinstance(d.get("field_schema"), str):
                d["field_schema"] = json.loads(d["field_schema"])
            if isinstance(d.get("alias_map"), str):
                d["alias_map"] = json.loads(d["alias_map"])
            if isinstance(d.get("json_schema"), str):
                d["json_schema"] = json.loads(d["json_schema"])
            try:
                from .engine import fact_engine
                fact_engine.invalidate_schema_cache(dataset.code)
            except Exception:
                pass
            return d

    async def get_dataset(self, code: str) -> dict | None:
        """获取单个数据集元数据规范。"""
        await self.ensure_datasets_and_records_schema()
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM shared.datasets WHERE code = $1;", code.strip().lower())
            if not row:
                return None
            d = dict(row)
            if isinstance(d.get("field_schema"), str):
                d["field_schema"] = json.loads(d["field_schema"])
            if isinstance(d.get("alias_map"), str):
                d["alias_map"] = json.loads(d["alias_map"])
            if isinstance(d.get("json_schema"), str):
                d["json_schema"] = json.loads(d["json_schema"])
            return d

    async def list_datasets(self, category: str | None = None, limit: int = 50) -> list[dict]:
        """查询数据集定义列表。"""
        await self.ensure_datasets_and_records_schema()
        limit = self._clamp_limit(limit, default=50)
        conditions = []
        params: list[Any] = []
        if category:
            params.append(category.strip().lower())
            conditions.append(f"category = ${len(params)}")
        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        params.append(limit)
        sql = f"""
            SELECT code, name, category, field_schema, alias_map, json_schema, description, created_at, updated_at
            FROM shared.datasets
            {where_clause}
            ORDER BY code ASC
            LIMIT ${len(params)};
        """
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(sql, *params)
            res = []
            for r in rows:
                d = dict(r)
                if isinstance(d.get("field_schema"), str):
                    d["field_schema"] = json.loads(d["field_schema"])
                if isinstance(d.get("alias_map"), str):
                    d["alias_map"] = json.loads(d["alias_map"])
                res.append(d)
            return res

    async def upsert_record(self, record: DataRecord, patch: bool = False) -> dict:
        """插入或更新单个事实记录 (如果指定 id 或匹配到同单号同主键则更新，支持自动注册未定义数据集)。"""
        await self.ensure_datasets_and_records_schema()
        ev_date = record.event_date
        if isinstance(ev_date, str):
            cleaned = ev_date.strip().replace("/", "-")
            if len(cleaned) == 8 and cleaned.isdigit():
                ev_date = date(int(cleaned[:4]), int(cleaned[4:6]), int(cleaned[6:8]))
            elif len(cleaned) >= 10:
                ev_date = date.fromisoformat(cleaned[:10])
            else:
                ev_date = None
        elif not isinstance(ev_date, date):
            ev_date = None

        vec_literal = f"[{','.join(str(x) for x in record.embedding)}]" if record.embedding else None

        async with self._pool.acquire() as conn:
            # 自动登记未注册数据集 (防止外键约束报错)
            await conn.execute("""
                INSERT INTO shared.datasets (code, name, category, field_schema)
                VALUES ($1, $1, 'custom', '[]'::jsonb)
                ON CONFLICT (code) DO NOTHING;
            """, record.dataset_code)

            async with conn.transaction():
                clean_doc_no = record.doc_no.strip() if record.doc_no and str(record.doc_no).strip() else None
                existing_id = record.id

                # 同一事实键的写入在数据库侧串行化，覆盖多连接/多进程并发。
                # 锁在事务结束时自动释放，不依赖进程内锁。
                if clean_doc_no:
                    await conn.execute(
                        "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
                        f"logbook:record:doc:{record.project_id}:{record.dataset_code}:{clean_doc_no}",
                    )
                if existing_id is not None:
                    await conn.execute(
                        "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
                        f"logbook:record:id:{record.project_id}:{existing_id}",
                    )

                existing_row = None
                if existing_id is None:
                    if clean_doc_no:
                        existing_row = await conn.fetchrow(
                            """
                            SELECT id, project_id, dataset_code, doc_no, payload,
                                   entity_name, amount, currency,
                                   event_date, status, batch_id, parent_id,
                                   record_hash, embedding_text_hash, embedding_status,
                                   embedding IS NOT NULL AS has_embedding,
                                   created_at, updated_at
                            FROM shared.records
                            WHERE project_id = $1 AND dataset_code = $2 AND doc_no = $3
                            LIMIT 1;
                            """,
                            record.project_id, record.dataset_code, clean_doc_no
                        )
                        if existing_row:
                            existing_row = dict(existing_row)
                            existing_id = existing_row["id"]
                else:
                    existing_row = await conn.fetchrow(
                        """
                        SELECT id, project_id, dataset_code, doc_no, payload,
                               entity_name, amount, currency,
                               event_date, status, batch_id, parent_id,
                               record_hash, embedding_text_hash, embedding_status,
                               embedding IS NOT NULL AS has_embedding,
                               created_at, updated_at
                        FROM shared.records
                        WHERE id = $1 AND project_id = $2
                        LIMIT 1;
                        """,
                        existing_id, record.project_id
                    )
                    if not existing_row:
                        raise ValueError(f"指定更新的事实记录 ID [{existing_id}] 在项目 [{record.project_id}] 中不存在！")
                    existing_row = dict(existing_row)

                is_patch = patch or getattr(record, "patch", False)
                fields_set = getattr(record, "model_fields_set", set())

                if existing_id is not None and existing_row is not None:
                    final_doc_no = record.doc_no.strip() if record.doc_no and str(record.doc_no).strip() else existing_row["doc_no"]
                    final_entity_name = record.entity_name.strip() if "entity_name" in fields_set and record.entity_name and str(record.entity_name).strip() else existing_row["entity_name"]
                    final_batch_id = record.batch_id.strip() if "batch_id" in fields_set and record.batch_id and str(record.batch_id).strip() else existing_row["batch_id"]
                    final_parent_id = record.parent_id if "parent_id" in fields_set else existing_row["parent_id"]

                    if is_patch:
                        final_status = record.status if "status" in fields_set else existing_row["status"]
                        final_amount = record.amount if "amount" in fields_set else existing_row["amount"]
                        final_currency = record.currency if "currency" in fields_set else existing_row["currency"]
                        final_ev_date = ev_date if "event_date" in fields_set else existing_row["event_date"]

                        old_p = existing_row["payload"]
                        if isinstance(old_p, str):
                            try:
                                old_p = json.loads(old_p)
                            except Exception:
                                old_p = {}
                        elif not isinstance(old_p, dict):
                            old_p = {}
                        final_payload = {**old_p, **(record.payload or {})}
                    else:
                        final_status = record.status
                        final_amount = record.amount
                        final_currency = record.currency
                        final_ev_date = ev_date
                        final_payload = record.payload or {}
                    final_record_data = {
                        "project_id": record.project_id,
                        "dataset_code": record.dataset_code,
                        "parent_id": final_parent_id,
                        "batch_id": final_batch_id,
                        "doc_no": final_doc_no,
                        "entity_name": final_entity_name,
                        "amount": final_amount,
                        "currency": final_currency,
                        "event_date": final_ev_date,
                        "status": final_status,
                        "payload": final_payload,
                    }
                    final_record_hash = record_content_hash(final_record_data)
                    final_embed_text = extract_record_embed_text(final_record_data)
                    final_embedding_hash = embedding_text_hash(final_embed_text)
                    if record.embedding is not None:
                        final_embedding_status = "ready"
                    elif record.embedding_requested and record.embedding_status == "failed":
                        final_embedding_status = "failed"
                    else:
                        final_embedding_status = (
                            "pending" if final_embed_text else "skipped"
                        )
                    # F-SCHEMA-GAP: patch / 全量覆盖 / 新增三条写入路径统一执行契约校验
                    from logbook.engine import fact_engine
                    await fact_engine.validate_payload_schema(
                        record.dataset_code, final_payload, conn=conn
                    )

                    existing_record_hash = (
                        existing_row.get("record_hash")
                        or record_content_hash(existing_row)
                    )
                    existing_embedding_hash = existing_row.get("embedding_text_hash")
                    if existing_row.get("has_embedding") and not existing_embedding_hash:
                        existing_embedding_hash = embedding_text_hash(
                            extract_record_embed_text(existing_row)
                        )
                    content_same = existing_record_hash == final_record_hash
                    vector_current = (
                        existing_row.get("has_embedding", False)
                        and existing_embedding_hash is not None
                        and existing_embedding_hash == final_embedding_hash
                    )
                    if content_same and (record.embedding is None or vector_current):
                        skipped = dict(existing_row)
                        skipped.pop("has_embedding", None)
                        skipped["_embedding_status"] = skipped.pop(
                            "embedding_status", final_embedding_status
                        )
                        skipped.pop("record_hash", None)
                        skipped.pop("embedding_text_hash", None)
                        if isinstance(skipped.get("payload"), str):
                            skipped["payload"] = json.loads(skipped["payload"])
                        return skipped

                    vector_update_sql = """
                        UPDATE shared.records
                        SET embedding = $1::vector,
                            embedding_text_hash = $2,
                            embedding_status = $3,
                            updated_at = NOW()
                        WHERE id = $4 AND project_id = $5
                        RETURNING id, project_id, dataset_code, parent_id, batch_id,
                                  doc_no, entity_name, amount, currency, event_date,
                                  status, payload, created_at, updated_at,
                                  embedding_status AS _embedding_status;
                    """
                    if content_same and record.embedding is not None:
                        res = await conn.fetchrow(
                            vector_update_sql,
                            vec_literal,
                            final_embedding_hash,
                            final_embedding_status,
                            existing_id,
                            record.project_id,
                        )
                        if res:
                            d = dict(res)
                            if isinstance(d.get("payload"), str):
                                d["payload"] = json.loads(d["payload"])
                            return d

                    update_sql = """
                        UPDATE shared.records
                        SET dataset_code = $2,
                            parent_id = $3,
                            batch_id = $4,
                            doc_no = $5,
                            entity_name = $6,
                            amount = $7,
                            currency = $8,
                            event_date = $9,
                            status = $10,
                            payload = $11::jsonb,
                            embedding = CASE
                                WHEN $17 THEN shared.records.embedding
                                ELSE $12::vector
                            END,
                            record_hash = $14,
                            embedding_text_hash = $15,
                            embedding_status = CASE
                                WHEN $17 THEN 'ready'
                                ELSE $16
                            END,
                            updated_at = NOW()
                        WHERE id = $1 AND project_id = $13
                    RETURNING id, project_id, dataset_code, parent_id, batch_id,
                              doc_no, entity_name, amount, currency, event_date,
                              status, payload, created_at, updated_at,
                              embedding_status AS _embedding_status;
                    """
                    res = await conn.fetchrow(
                        update_sql,
                        existing_id,
                        record.dataset_code,
                        final_parent_id,
                        final_batch_id,
                        final_doc_no,
                        final_entity_name,
                        final_amount,
                        final_currency,
                        final_ev_date,
                        final_status,
                        json.dumps(final_payload, ensure_ascii=False),
                        vec_literal,
                        record.project_id,
                        final_record_hash,
                        final_embedding_hash,
                        final_embedding_status,
                        bool(record.embedding is None and vector_current),
                    )
                    if res:
                        d = dict(res)
                        if isinstance(d.get("payload"), str):
                            d["payload"] = json.loads(d["payload"])
                        return d

                # 新增插入分支
                if not clean_doc_no:
                    raise ValueError("新增事实单据必须提供有效 doc_no 单据号！")

                final_doc_no = clean_doc_no
                final_status = record.status or "recorded"
                final_amount = record.amount if record.amount is not None else Decimal("0.0000")
                final_currency = record.currency or "CNY"
                final_ev_date = ev_date or date.today()
                final_entity_name = record.entity_name.strip() if record.entity_name else None
                final_batch_id = record.batch_id.strip() if record.batch_id else None
                final_parent_id = record.parent_id
                final_payload = record.payload or {}
                final_record_data = {
                    "project_id": record.project_id,
                    "dataset_code": record.dataset_code,
                    "parent_id": final_parent_id,
                    "batch_id": final_batch_id,
                    "doc_no": final_doc_no,
                    "entity_name": final_entity_name,
                    "amount": final_amount,
                    "currency": final_currency,
                    "event_date": final_ev_date,
                    "status": final_status,
                    "payload": final_payload,
                }
                final_record_hash = record_content_hash(final_record_data)
                final_embed_text = extract_record_embed_text(final_record_data)
                final_embedding_hash = embedding_text_hash(final_embed_text)
                if record.embedding is not None:
                    final_embedding_status = "ready"
                elif record.embedding_requested and record.embedding_status == "failed":
                    final_embedding_status = "failed"
                else:
                    final_embedding_status = (
                        "pending" if final_embed_text else "skipped"
                    )

                # F-SCHEMA-GAP: 新增 (含无既有单可合并的 patch) 同样执行契约校验
                from logbook.engine import fact_engine
                await fact_engine.validate_payload_schema(
                    record.dataset_code, final_payload, conn=conn
                )

                insert_sql = """
                    INSERT INTO shared.records (
                        project_id, dataset_code, parent_id, batch_id,
                        doc_no, entity_name, amount, currency, event_date,
                        status, payload, embedding, record_hash,
                        embedding_text_hash, embedding_status, created_at, updated_at
                    ) VALUES (
                        $1, $2, $3, $4,
                        $5, $6, $7, $8, $9,
                        $10, $11::jsonb, $12::vector, $13,
                        $14, $15, $16, $17
                    )
                    RETURNING id, project_id, dataset_code, parent_id, batch_id,
                              doc_no, entity_name, amount, currency, event_date,
                              status, payload, created_at, updated_at,
                              embedding_status AS _embedding_status;
                """
                res = await conn.fetchrow(
                    insert_sql,
                    record.project_id,
                    record.dataset_code,
                    final_parent_id,
                    final_batch_id,
                    final_doc_no,
                    final_entity_name,
                    final_amount,
                    final_currency,
                    final_ev_date,
                    final_status,
                    json.dumps(final_payload, ensure_ascii=False),
                    vec_literal,
                    final_record_hash,
                    final_embedding_hash,
                    final_embedding_status,
                    record.created_at,
                    record.updated_at,
                )
                d = dict(res)
                if isinstance(d.get("payload"), str):
                    d["payload"] = json.loads(d["payload"])
                return d

    async def bulk_import_records(self, records: list[DataRecord]) -> int:
        """兼容入口：委托统一批量 upsert，返回本次受理记录总数。"""

        if not records:
            return 0
        result = await self.bulk_upsert_records(records)
        return int(result["total"])

    async def get_bulk_write_states(
        self,
        records: list[DataRecord],
    ) -> dict[tuple[str, str], dict[str, Any]]:
        """读取批量记录当前的写入状态，供嵌入前跳过与写入去重复用。"""

        if not records:
            return {}
        await self.ensure_datasets_and_records_schema()
        project_id = records[0].project_id
        dataset_codes = list({record.dataset_code for record in records})
        doc_nos = [record.doc_no for record in records if record.doc_no]
        if not doc_nos:
            return {}
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT id, project_id, parent_id, batch_id, dataset_code, doc_no,
                       entity_name, amount, currency, event_date, status, payload,
                       record_hash, embedding_text_hash,
                       embedding IS NOT NULL AS has_embedding,
                       embedding_status
                FROM shared.records
                WHERE project_id = $1
                  AND dataset_code = ANY($2)
                  AND doc_no = ANY($3);
                """,
                project_id,
                dataset_codes,
                doc_nos,
            )
        states: dict[tuple[str, str], dict[str, Any]] = {}
        for row in rows:
            state = dict(row)
            payload = state.get("payload") or {}
            if isinstance(payload, str):
                payload = json.loads(payload)
            state["payload"] = payload
            if not state.get("record_hash"):
                state["record_hash"] = record_content_hash(state)
            has_embedding = bool(state.get("has_embedding"))
            if has_embedding and not state.get("embedding_text_hash"):
                state["embedding_text_hash"] = embedding_text_hash(
                    extract_record_embed_text(state)
                )
            states[(state["dataset_code"], state["doc_no"])] = state
        return states

    async def bulk_upsert_records(
        self,
        records: list[DataRecord] | str,
        records_alt: list[DataRecord] | None = None,
    ) -> dict:
        """受限单写者队列保护的批量写入入口。"""

        actual_records: list[DataRecord] = records_alt if isinstance(records, str) and records_alt is not None else records  # type: ignore
        operation_started = stage_timer()
        if not actual_records:
            return await self._bulk_upsert_records_impl(
                actual_records,
                operation_started=operation_started,
                queue_wait_ms=0.0,
            )
        async with self._write_gate() as queue_wait_ms:
            return await self._bulk_upsert_records_impl(
                actual_records,
                operation_started=operation_started,
                queue_wait_ms=queue_wait_ms,
            )

    async def _bulk_upsert_records_impl(
        self,
        actual_records: list[DataRecord],
        *,
        operation_started: Any,
        queue_wait_ms: float,
    ) -> dict:
        """批量写入或更新通用事实单据 (单事务批处理，支持同单号幂等更新)。"""

        await self.ensure_datasets_and_records_schema()
        if not actual_records:
            return {
                "inserted": 0,
                "updated": 0,
                "skipped": 0,
                "total": 0,
                "duration_ms": operation_started.ms(),
            }
        if len(actual_records) > BULK_MAX_RECORDS:
            raise ValueError(
                f"批量写入最多允许 {BULK_MAX_RECORDS} 条记录，"
                "请拆分为多个批次后重试。"
            )

        for record in actual_records:
            if not record.record_hash:
                record.record_hash = record_content_hash(record)
            if record.embedding_text_hash is None:
                record.embedding_text_hash = embedding_text_hash(
                    extract_record_embed_text(record)
                )
            if record.embedding_status is None:
                record.embedding_status = (
                    "ready"
                    if record.embedding is not None
                    else (
                        "pending"
                        if extract_record_embed_text(record)
                        else "skipped"
                    )
                )

        inserted_cnt = updated_cnt = skipped_cnt = 0

        async with self._data_connection() as (conn, pool_wait_ms):
            validation_started = stage_timer()
            async with conn.transaction():
                for code in list({r.dataset_code for r in actual_records}):
                    await conn.execute("""
                        INSERT INTO shared.datasets (code, name, category, field_schema)
                        VALUES ($1, $1, 'custom', '[]'::jsonb)
                        ON CONFLICT (code) DO NOTHING;
                    """, code)

                # 与单条写入使用同一数据库层契约校验，任何一条非法即整批回滚。
                from logbook.engine import fact_engine
                for r in actual_records:
                    await fact_engine.validate_payload_schema(
                        r.dataset_code, r.payload or {}, conn=conn
                    )
                validation_ms = validation_started.ms()

                proj = actual_records[0].project_id
                dataset_codes = list({r.dataset_code for r in actual_records})
                doc_nos = [r.doc_no for r in actual_records]

                # 与单条 upsert 相同的事实键锁；固定顺序降低并发导入死锁概率。
                # 先取锁再读取当前状态，避免嵌入预检后状态已变化的竞态。
                lock_keys = sorted(
                    {(record.dataset_code, record.doc_no) for record in actual_records}
                )
                for dataset_code, record_doc_no in lock_keys:
                    await conn.execute(
                        "SELECT pg_advisory_xact_lock(hashtextextended($1, 0))",
                        f"logbook:record:doc:{proj}:{dataset_code}:{record_doc_no}",
                    )

                # OPT-32: 采用 (dataset_code, doc_no) 复合键匹配，支持同批次多数据集与杜绝跨数据集覆盖
                existing_query_started = stage_timer()
                existing_rows = await conn.fetch(
                    """
                    SELECT id, project_id, parent_id, batch_id, dataset_code, doc_no,
                           entity_name, amount, currency, event_date, status, payload,
                           record_hash, embedding_text_hash,
                           embedding IS NOT NULL AS has_embedding
                    FROM shared.records
                    WHERE project_id = $1 AND dataset_code = ANY($2) AND doc_no = ANY($3);
                    """,
                    proj, dataset_codes, doc_nos
                )
                existing_map: dict[tuple[str, str], dict[str, Any]] = {}
                for row in existing_rows:
                    state = dict(row)
                    payload = state.get("payload") or {}
                    if isinstance(payload, str):
                        payload = json.loads(payload)
                    state["payload"] = payload
                    if not state.get("record_hash"):
                        state["record_hash"] = record_content_hash(state)
                    if state.get("has_embedding") and not state.get("embedding_text_hash"):
                        state["embedding_text_hash"] = embedding_text_hash(
                            extract_record_embed_text(state)
                        )
                    existing_map[(state["dataset_code"], state["doc_no"])] = state
                existing_query_ms = existing_query_started.ms()

                insert_sql = """
                    INSERT INTO shared.records (
                        project_id, dataset_code, parent_id, batch_id,
                        doc_no, entity_name, amount, currency, event_date,
                        status, payload, embedding, record_hash,
                        embedding_text_hash, embedding_status, created_at, updated_at
                    ) VALUES (
                        $1, $2, $3, $4,
                        $5, $6, $7, $8, $9,
                        $10, $11::jsonb, $12::vector, $13,
                        $14, $15, $16, $17
                    )
                    ON CONFLICT (project_id, dataset_code, doc_no) DO UPDATE
                    SET parent_id = EXCLUDED.parent_id,
                        batch_id = COALESCE(EXCLUDED.batch_id, shared.records.batch_id),
                        entity_name = COALESCE(EXCLUDED.entity_name, shared.records.entity_name),
                        amount = EXCLUDED.amount,
                        currency = EXCLUDED.currency,
                        event_date = EXCLUDED.event_date,
                        status = EXCLUDED.status,
                        payload = EXCLUDED.payload,
                        embedding = CASE
                            WHEN EXCLUDED.embedding IS NULL
                                 AND shared.records.embedding IS NOT NULL
                                 AND shared.records.embedding_text_hash
                                     IS NOT DISTINCT FROM EXCLUDED.embedding_text_hash
                            THEN shared.records.embedding
                            ELSE EXCLUDED.embedding
                        END,
                        record_hash = EXCLUDED.record_hash,
                        embedding_text_hash = EXCLUDED.embedding_text_hash,
                        embedding_status = CASE
                            WHEN EXCLUDED.embedding IS NULL
                                 AND shared.records.embedding IS NOT NULL
                                 AND shared.records.embedding_text_hash
                                     IS NOT DISTINCT FROM EXCLUDED.embedding_text_hash
                            THEN 'ready'
                            ELSE EXCLUDED.embedding_status
                        END,
                        updated_at = NOW();
                """

                update_sql = """
                    UPDATE shared.records
                    SET parent_id = $2,
                        batch_id = COALESCE($3, shared.records.batch_id),
                        entity_name = COALESCE($4, shared.records.entity_name),
                        amount = $5,
                        currency = $6,
                        event_date = $7,
                        status = $8,
                        payload = $9::jsonb,
                        embedding = CASE
                            WHEN $15 THEN shared.records.embedding
                            ELSE $10::vector
                        END,
                        record_hash = $12,
                        embedding_text_hash = $13,
                        embedding_status = CASE
                            WHEN $15 THEN 'ready'
                            ELSE $14
                        END,
                        updated_at = NOW()
                    WHERE id = $1 AND project_id = $11;
                """

                vector_update_sql = """
                    UPDATE shared.records
                    SET embedding = $1::vector,
                        embedding_text_hash = $2,
                        embedding_status = $3,
                        updated_at = NOW()
                    WHERE id = $4 AND project_id = $5;
                """

                write_started = stage_timer()
                insert_params: list[tuple[Any, ...]] = []
                update_params: list[tuple[Any, ...]] = []
                vector_update_params: list[tuple[Any, ...]] = []
                new_keys: set[tuple[str, str | None]] = set()
                for r in actual_records:
                    ev_date = r.event_date
                    if isinstance(ev_date, str):
                        cleaned = ev_date.strip().replace("/", "-")
                        if len(cleaned) == 8 and cleaned.isdigit():
                            ev_date = date(int(cleaned[:4]), int(cleaned[4:6]), int(cleaned[6:8]))
                        else:
                            ev_date = date.fromisoformat(cleaned[:10])

                    vec_literal = f"[{','.join(str(x) for x in r.embedding)}]" if r.embedding else None

                    # 子记录（parent_id 非空）同样按 (dataset_code, doc_no) 幂等更新，
                    # 否则切片等派生数据重跑会撞唯一索引而中断。
                    state = existing_map.get((r.dataset_code, r.doc_no))
                    if state is not None:
                        target_id = state["id"]
                        content_same = (
                            state["record_hash"] is not None
                            and state["record_hash"] == r.record_hash
                        )
                        if content_same and r.embedding is None:
                            skipped_cnt += 1
                            continue
                        vector_current = (
                            state["has_embedding"]
                            and state["embedding_text_hash"] is not None
                            and state["embedding_text_hash"] == r.embedding_text_hash
                        )
                        if content_same and vector_current:
                            skipped_cnt += 1
                            continue
                        if content_same and r.embedding is not None:
                            vector_update_params.append((
                                vec_literal,
                                r.embedding_text_hash,
                                r.embedding_status,
                                target_id,
                                r.project_id,
                            ))
                            continue
                        update_params.append((
                            target_id,
                            r.parent_id,
                            r.batch_id,
                            r.entity_name,
                            r.amount,
                            r.currency,
                            ev_date,
                            r.status,
                            json.dumps(r.payload, ensure_ascii=False),
                            vec_literal,
                            r.project_id,
                            r.record_hash,
                            r.embedding_text_hash,
                            r.embedding_status,
                            bool(
                                r.embedding is None
                                and state.get("has_embedding")
                                and state.get("embedding_text_hash")
                                == r.embedding_text_hash
                            ),
                        ))
                    else:
                        insert_params.append((
                            r.project_id,
                            r.dataset_code,
                            r.parent_id,
                            r.batch_id,
                            r.doc_no,
                            r.entity_name,
                            r.amount,
                            r.currency,
                            ev_date,
                            r.status,
                            json.dumps(r.payload, ensure_ascii=False),
                            vec_literal,
                            r.record_hash,
                            r.embedding_text_hash,
                            r.embedding_status,
                            r.created_at,
                            r.updated_at,
                        ))
                        new_keys.add((r.dataset_code, r.doc_no))

                if insert_params:
                    await bulk_executemany(conn, insert_sql, insert_params)
                if update_params:
                    await bulk_executemany(conn, update_sql, update_params)
                if vector_update_params:
                    await bulk_executemany(conn, vector_update_sql, vector_update_params)
                if operation_started.ms() / 1000 > BULK_TOTAL_TIMEOUT:
                    raise TimeoutError(
                        f"批量写入超过整批预算 {BULK_TOTAL_TIMEOUT:.1f}s，事务已回滚。"
                    )
                inserted_cnt = len(new_keys)
                updated_cnt = (
                    len(update_params)
                    + len(vector_update_params)
                    + len(insert_params)
                    - len(new_keys)
                )
                write_group_count = sum(
                    1
                    for group in (insert_params, update_params, vector_update_params)
                    if group
                )
                write_ms = write_started.ms()
                commit_started = stage_timer()
            commit_ms = commit_started.ms()

        duration_ms = operation_started.ms()
        result = {
            "inserted": inserted_cnt,
            "updated": updated_cnt,
            "skipped": skipped_cnt,
            "total": len(actual_records),
            "duration_ms": duration_ms,
            "stage_timings": {
                "write_queue_wait_ms": queue_wait_ms,
                "pool_wait_ms": pool_wait_ms,
                "validation_ms": validation_ms,
                "existing_query_ms": existing_query_ms,
                "write_ms": write_ms,
                "commit_ms": commit_ms,
                "existing_state_queries": 1,
                "lock_statements": len(lock_keys),
                "write_groups": write_group_count,
                "total_ms": duration_ms,
            },
        }
        log_event(
            logger,
            logging.INFO,
            "database.bulk_complete",
            records=len(actual_records),
            write_queue_wait_ms=queue_wait_ms,
            pool_wait_ms=pool_wait_ms,
            write_concurrency=BULK_WRITE_CONCURRENCY,
            inserted=inserted_cnt,
            updated=updated_cnt,
            skipped=skipped_cnt,
            validation_ms=validation_ms,
            existing_query_ms=existing_query_ms,
            write_ms=write_ms,
            commit_ms=commit_ms,
            existing_state_queries=1,
            lock_statements=len(lock_keys),
            write_groups=write_group_count,
            duration_ms=duration_ms,
        )
        return result

    async def query_records(
        self,
        project_id: str | None = None,
        dataset_code: str | None = None,
        doc_no: str | None = None,
        entity_name: str | None = None,
        date_from: date | str | None = None,
        date_to: date | str | None = None,
        amount_min: Decimal | float | None = None,
        amount_max: Decimal | float | None = None,
        status: str | list[str] | None = None,
        batch_id: str | None = None,
        parent_id: int | None = None,
        payload_filter: dict | None = None,
        query_text: str | None = None,
        limit: int = 50,
        offset: int = 0,
        project: str | None = None,
        id: int | list[int] | None = None,
        order_by: str | None = None,
    ) -> list[dict]:
        """多维度查询事实数据记录。"""
        actual_proj = (project_id or project or "").strip()
        if not actual_proj:
            raise ValueError("project_id 或 project 必填！")
        await self.ensure_datasets_and_records_schema()
        limit = self._clamp_limit(limit, default=50)
        try:
            offset = max(0, int(offset or 0))
        except (TypeError, ValueError):
            offset = 0

        conditions = ["project_id = $1"]
        params: list[Any] = [actual_proj]

        if id is not None:
            if isinstance(id, (list, tuple, set)):
                id_list = []
                for x in id:
                    if x is not None and not isinstance(x, bool):
                        if isinstance(x, int) and x > 0:
                            id_list.append(x)
                        elif isinstance(x, str) and re.match(r"^[1-9]\d*$", x.strip()):
                            id_list.append(int(x.strip()))
                        else:
                            raise ValueError(f"id 必须为正整数 (收到: {x!r})")
                    else:
                        raise ValueError(f"id 必须为正整数 (收到: {x!r})")
                if not id_list:
                    raise ValueError("id 列表不能为空！")
                params.append(id_list)
                conditions.append(f"id = ANY(${len(params)})")
            else:
                if not isinstance(id, bool) and isinstance(id, int) and id > 0:
                    clean_int = id
                elif isinstance(id, str) and re.match(r"^[1-9]\d*$", id.strip()):
                    clean_int = int(id.strip())
                else:
                    raise ValueError(f"id 必须为正整数 (收到: {id!r})")
                params.append(clean_int)
                conditions.append(f"id = ${len(params)}")

        if dataset_code:
            params.append(dataset_code.strip().lower())
            conditions.append(f"dataset_code = ${len(params)}")
        if doc_no:
            params.append(doc_no.strip())
            conditions.append(f"doc_no = ${len(params)}")
        if entity_name:
            params.append(f"%{entity_name.strip()}%")
            conditions.append(f"entity_name ILIKE ${len(params)}")
        if date_from:
            d_from = date_from if isinstance(date_from, date) else date.fromisoformat(str(date_from).strip()[:10])
            params.append(d_from)
            conditions.append(f"event_date >= ${len(params)}")
        if date_to:
            d_to = date_to if isinstance(date_to, date) else date.fromisoformat(str(date_to).strip()[:10])
            params.append(d_to)
            conditions.append(f"event_date <= ${len(params)}")
        if amount_min is not None:
            params.append(Decimal(str(amount_min)))
            conditions.append(f"amount >= ${len(params)}")
        if amount_max is not None:
            params.append(Decimal(str(amount_max)))
            conditions.append(f"amount <= ${len(params)}")
        if status:
            if isinstance(status, (list, tuple, set)):
                st_arr = [str(s).strip().lower() for s in status if s and str(s).strip()]
                if st_arr:
                    params.append(st_arr)
                    conditions.append(f"status = ANY(${len(params)})")
            else:
                params.append(str(status).strip().lower())
                conditions.append(f"status = ${len(params)}")
        if batch_id:
            params.append(batch_id.strip())
            conditions.append(f"batch_id = ${len(params)}")
        if parent_id is not None:
            params.append(int(parent_id))
            conditions.append(f"parent_id = ${len(params)}")
        if payload_filter:
            params.append(json.dumps(payload_filter, ensure_ascii=False))
            conditions.append(f"payload @> ${len(params)}::jsonb")

        where_clause = " AND ".join(conditions)

        is_asc = False
        if order_by and str(order_by).strip():
            clean_order = str(order_by).strip().lower()
            if clean_order in ("asc", "id_asc", "event_date_asc", "date_asc", "oldest_first"):
                is_asc = True
            elif clean_order in ("desc", "id_desc", "event_date_desc", "date_desc", "recent_first"):
                is_asc = False
            else:
                raise ValueError(
                    f"未知 order_by: {order_by!r}。合法值为 'id_desc', 'id_asc', 'event_date_desc', 'event_date_asc', 'desc', 'asc'"
                )

        dir_sql = "ASC" if is_asc else "DESC"

        if query_text and query_text.strip():
            params.append(query_text.strip())
            q_idx = len(params)
            where_clause += f" AND tsv_content @@ plainto_tsquery('simple', ${q_idx})"
            order_clause = f"ORDER BY ts_rank_cd(tsv_content, plainto_tsquery('simple', ${q_idx})) DESC, event_date {dir_sql}, id {dir_sql}"
        else:
            order_clause = f"ORDER BY event_date {dir_sql}, id {dir_sql}"

        params.append(limit)
        lim_idx = len(params)
        params.append(offset)
        off_idx = len(params)

        sql = f"""
            SELECT id, project_id, dataset_code, parent_id, batch_id,
                   doc_no, entity_name, amount, currency, event_date,
                   status, payload, created_at, updated_at
            FROM shared.records
            WHERE {where_clause}
            {order_clause}
            LIMIT ${lim_idx} OFFSET ${off_idx};
        """
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(sql, *params)
            results = []
            for r in rows:
                d = dict(r)
                if isinstance(d.get("payload"), str):
                    d["payload"] = json.loads(d["payload"])
                results.append(d)
            return results

    async def search_records(
        self,
        project_id: str,
        query_vector: list[float] | None = None,
        query_text: str | None = None,
        dataset_code: str | None = None,
        status: str | list[str] | None = None,
        limit: int = 10,
        offset: int = 0,
        min_score: float | None = None,
        return_mode: bool = False,
        search_mode: str | None = None,
    ) -> list[dict] | tuple[list[dict], str]:
        """语义向量与全文混合检索事实数据记录 (支持 768 维 HNSW 余弦与 tsvector 降级)。"""
        await self.ensure_datasets_and_records_schema()
        limit = self._clamp_limit(limit, default=10)
        try:
            offset = max(0, int(offset or 0))
        except (TypeError, ValueError):
            offset = 0

        parsed_min_score: float | None = None
        if min_score is not None:
            try:
                parsed_min_score = max(0.0, min(1.0, float(min_score)))
            except (TypeError, ValueError):
                parsed_min_score = None

        # 缺省走 hybrid: legacy "向量优先, 零命中才降级全文" 会让文号类精确查询永远进不了全文通道
        mode_name = (search_mode or "hybrid").strip().lower()
        if mode_name in {"hybrid", "hybrid_rrf", "auto", "semantic", "vector", "fulltext", "keyword"}:
            channels = {
                "hybrid": ("vector", "fulltext"),
                "hybrid_rrf": ("vector", "fulltext"),
                "auto": ("vector", "fulltext"),
                "semantic": ("vector",),
                "vector": ("vector",),
                "fulltext": ("fulltext",),
                "keyword": ("fulltext",),
            }[mode_name]
            return await self._search_fused(
                project_id=project_id,
                query_vector=query_vector,
                query_text=query_text,
                dataset_code=dataset_code,
                status=status,
                limit=limit,
                offset=max(0, int(offset or 0)),
                min_score=parsed_min_score,
                return_mode=return_mode,
                channels=channels,
            )

        base_conditions = ["project_id = $1"]
        base_params: list[Any] = [project_id]

        if dataset_code:
            base_params.append(dataset_code.strip().lower())
            base_conditions.append(f"dataset_code = ${len(base_params)}")
        if status:
            if isinstance(status, (list, tuple, set)):
                st_arr = [str(s).strip().lower() for s in status if s and str(s).strip()]
                if st_arr:
                    base_params.append(st_arr)
                    base_conditions.append(f"status = ANY(${len(base_params)})")
            else:
                s_val = str(status).strip().lower()
                if s_val:
                    base_params.append(s_val)
                    base_conditions.append(f"status = ${len(base_params)}")
        else:
            # 检索默认排除已取消记录 (回滚 --mode cancel 才能真正下线, 而非仅改状态)
            base_conditions.append("status <> 'cancelled'")

        async with self._pool.acquire() as conn:
            # 探测当前过滤范围下是否存在已建立向量的记录 (F-SEARCH-08)
            has_vectors = False
            if query_vector:
                has_vectors = await conn.fetchval(
                    f"SELECT EXISTS(SELECT 1 FROM shared.records WHERE {' AND '.join(base_conditions)} AND embedding IS NOT NULL);",
                    *base_params,
                )

            # 1. 语义向量检索优先 (仅当当前过滤范围内存在已建向量时执行)
            if query_vector and has_vectors:
                params = list(base_params)
                conditions = list(base_conditions)
                conditions.append("embedding IS NOT NULL")

                vec_literal = f"[{','.join(str(x) for x in query_vector)}]"
                params.append(vec_literal)
                vec_idx = len(params)

                if parsed_min_score is not None:
                    params.append(parsed_min_score)
                    ms_idx = len(params)
                    conditions.append(f"(1 - (embedding <=> ${vec_idx}::vector)) >= ${ms_idx}")

                where_clause = " AND ".join(conditions)

                params.append(limit)
                lim_idx = len(params)
                params.append(offset)
                off_idx = len(params)

                sql = f"""
                    SELECT id, project_id, dataset_code, parent_id, batch_id,
                           doc_no, entity_name, amount, currency, event_date,
                           status, payload, created_at, updated_at,
                           (1 - (embedding <=> ${vec_idx}::vector)) AS score
                    FROM shared.records
                    WHERE {where_clause}
                    ORDER BY embedding <=> ${vec_idx}::vector ASC
                    LIMIT ${lim_idx} OFFSET ${off_idx};
                """
                ef_val = max(40, min(400, (limit + offset) * 2))
                try:
                    await conn.execute(f"SET hnsw.ef_search = {ef_val};")
                except Exception:
                    pass
                rows = await conn.fetch(sql, *params)
                if rows:
                    results = []
                    for r in rows:
                        d = dict(r)
                        if isinstance(d.get("payload"), str):
                            d["payload"] = json.loads(d["payload"])
                        if "score" in d:
                            d["score"] = round(float(d["score"]), 4)
                        if parsed_min_score is not None and d.get("score") is not None:
                            if d["score"] < parsed_min_score:
                                continue
                        results.append(d)
                    results = self._apply_validity_boost(results, dataset_code)
                    return (results, "semantic_vector") if return_mode else results

                # F-SEARCH-06: 该项目已建立向量，若语义向量检索 0 命中且 min_score >= 0.40，严禁静默穿透降级全文导致全文假命中
                if parsed_min_score is not None and parsed_min_score >= 0.40:
                    return ([], "semantic_vector") if return_mode else []

            # 2. 降级分支: 全文关键词检索 (tsvector)
            # 若无 query_vector 或当前范围全量无向量 (not has_vectors) 或向量检索未命中且 min_score < 0.40，且提供了有效 query_text 时尝试全文召回
            if query_text and query_text.strip():
                params = list(base_params)
                conditions = list(base_conditions)
                q_text = query_text.strip()
                params.append(q_text)
                q_idx = len(params)
                conditions.append(f"tsv_content @@ plainto_tsquery('simple', ${q_idx})")

                # 注意: 凡是向量通道不可用 (嵌入降级 query_vector 为空, 或库内无向量),
                # parsed_min_score 是为余弦相似度设定的阈值, 不应用于阻断全文结果 (F-SEARCH-08)。
                # 否则嵌入一挂, 默认 0.40 会把全文命中全部筛空, 检索直接失效。
                is_vector_fallback = query_vector is None or not has_vectors
                if parsed_min_score is not None and not is_vector_fallback:
                    # 归一化得分 score_norm = raw / (1 + raw) >= min_score => raw >= min_score / (1 - min_score)
                    if parsed_min_score < 1.0:
                        raw_cutoff = parsed_min_score / (1.0 - parsed_min_score)
                    else:
                        raw_cutoff = 9999.0
                    params.append(raw_cutoff)
                    ms_idx = len(params)
                    conditions.append(f"ts_rank_cd(tsv_content, plainto_tsquery('simple', ${q_idx})) >= ${ms_idx}")

                where_clause = " AND ".join(conditions)

                params.append(limit)
                lim_idx = len(params)
                params.append(offset)
                off_idx = len(params)

                sql = f"""
                    SELECT id, project_id, dataset_code, parent_id, batch_id,
                           doc_no, entity_name, amount, currency, event_date,
                           status, payload, created_at, updated_at,
                           ts_rank_cd(tsv_content, plainto_tsquery('simple', ${q_idx})) AS score
                    FROM shared.records
                    WHERE {where_clause}
                    ORDER BY ts_rank_cd(tsv_content, plainto_tsquery('simple', ${q_idx})) DESC, event_date DESC, id DESC
                    LIMIT ${lim_idx} OFFSET ${off_idx};
                """
                rows = await conn.fetch(sql, *params)
                if rows:
                    results = []
                    for r in rows:
                        d = dict(r)
                        if isinstance(d.get("payload"), str):
                            d["payload"] = json.loads(d["payload"])
                        if "score" in d:
                            raw_score = float(d["score"])
                            # F-SEARCH-06: 强制单调归一化至 [0.0, 1.0) 契约域
                            d["score"] = round(raw_score / (1.0 + raw_score), 4)
                        if parsed_min_score is not None and not is_vector_fallback and d.get("score") is not None:
                            if d["score"] < parsed_min_score:
                                continue
                        results.append(d)
                    results = self._apply_validity_boost(results, dataset_code)
                    return (results, "fulltext_fallback") if return_mode else results

            # 若调用方显式提供了 query_vector 或 query_text，在未命中任何单据时安全返回空列表，绝不 Fallthrough 倾泻全表单据
            if query_vector or (query_text and query_text.strip()):
                mode = "semantic_vector" if (query_vector and has_vectors) else "fulltext_fallback"
                return ([], mode) if return_mode else []

            # 3. 仅在调用方未提供任何搜索词/向量时，作为常规浏览按时间倒序翻页
            params = list(base_params)
            where_clause = " AND ".join(base_conditions)
            params.append(limit)
            lim_idx = len(params)
            params.append(offset)
            off_idx = len(params)
            sql = f"""
                SELECT id, project_id, dataset_code, parent_id, batch_id,
                       doc_no, entity_name, amount, currency, event_date,
                       status, payload, created_at, updated_at
                FROM shared.records
                WHERE {where_clause}
                ORDER BY event_date DESC, id DESC
                LIMIT ${lim_idx} OFFSET ${off_idx};
            """
            rows = await conn.fetch(sql, *params)
            results = []
            for r in rows:
                d = dict(r)
                if isinstance(d.get("payload"), str):
                    d["payload"] = json.loads(d["payload"])
                results.append(d)
            return (results, "browse") if return_mode else results

    @staticmethod
    def _validity_factor(payload: dict | None) -> float:
        """时效加权系数: 已废止/已失效降权, 其余 (含未复核) 保持不变。"""
        if not isinstance(payload, dict) or not payload:
            return 1.0
        validity = str(payload.get("validity") or "").strip().lower()
        if validity in INVALID_VALIDITY:
            return VALIDITY_PENALTY
        abolish = str(payload.get("abolish_date") or "").strip()
        if abolish:
            try:
                if date.fromisoformat(abolish[:10]) <= date.today():
                    return VALIDITY_PENALTY * Database._authority_factor(payload)
            except ValueError:
                pass
        return Database._authority_factor(payload)

    @staticmethod
    def _authority_factor(payload: dict | None) -> float:
        """正式发文优先于政策指引/公报汇编 (effect_level='other')。"""
        if not isinstance(payload, dict):
            return 1.0
        effect = str(payload.get("effect_level") or "").strip().lower()
        if effect == "other":
            return AUTHORITY_PENALTY
        return 1.0

    def _apply_validity_boost(self, results: list[dict[str, Any]], dataset_code: str | None) -> list[dict[str, Any]]:
        """法规数据集: 按时效系数折算分数并重排 (已废止/失效下沉)。"""
        if not dataset_code or dataset_code.strip().lower() not in VALIDITY_AWARE_DATASETS:
            return results
        changed = False
        for d in results:
            factor = self._validity_factor(d.get("payload"))
            if factor != 1.0:
                d["score"] = round(float(d.get("score") or 0.0) * factor, 4)
                changed = True
        if changed:
            results.sort(key=lambda x: x.get("score") or 0.0, reverse=True)
        return results

    async def _search_fused(
        self,
        *,
        project_id: str,
        query_vector: list[float] | None,
        query_text: str | None,
        dataset_code: str | None,
        status: str | list[str] | None,
        limit: int,
        offset: int,
        min_score: float | None,
        return_mode: bool,
        channels: tuple[str, ...],
    ) -> list[dict] | tuple[list[dict], str]:
        """向量 + 全文双通道召回并按 RRF 融合, 显式暴露 search_mode。

        与旧路径的区别: 旧路径"向量优先, 向量零命中才降级全文", 文号类精确查询
        永远进不了全文通道; 本路径两路同取再融合, 并保留可解释的 score 供门限过滤。
        """
        base_conditions = ["project_id = $1"]
        base_params: list[Any] = [project_id]
        if dataset_code:
            base_params.append(dataset_code.strip().lower())
            base_conditions.append(f"dataset_code = ${len(base_params)}")
        if status:
            if isinstance(status, (list, tuple, set)):
                st_arr = [str(s).strip().lower() for s in status if s and str(s).strip()]
                if st_arr:
                    base_params.append(st_arr)
                    base_conditions.append(f"status = ANY(${len(base_params)})")
            else:
                s_val = str(status).strip().lower()
                if s_val:
                    base_params.append(s_val)
                    base_conditions.append(f"status = ${len(base_params)}")
        else:
            # 检索默认排除已取消记录 (与 legacy 路径一致)
            base_conditions.append("status <> 'cancelled'")

        wants_text = "fulltext" in channels and bool(query_text and query_text.strip())
        wants_vector = "vector" in channels and bool(query_vector)
        # 文号精确通道: 与 search_mode 无关, 只要查询形如文号就在同一份候选池里参与融合
        docno_variants = doc_number_variants(query_text) if (query_text and looks_like_doc_number(query_text)) else []
        title_variants = law_name_variants(query_text) if wants_text else []
        trgm_terms = trgm_tokens(query_text) if wants_text else []
        if not wants_text and not wants_vector and not docno_variants:
            # 请求了检索但所需通道不可用 (例如强制 semantic 而嵌入降级):
            # 必须返回空并显式标注, 绝不能退化成浏览全表
            if query_vector or (query_text and query_text.strip()):
                return ([], "unavailable") if return_mode else []
            legacy_rows = await self._search_records_browse(
                project_id=project_id, limit=limit, offset=offset, dataset_code=dataset_code, status=status
            )
            return (legacy_rows, "browse") if return_mode else legacy_rows

        pool = max(HYBRID_POOL_MIN, min(HYBRID_POOL_MAX, limit * HYBRID_POOL_FACTOR))
        fused: dict[Any, dict[str, Any]] = {}
        used_channels: list[str] = []

        def merge(row: Any, channel: str, rank: int, value: float) -> None:
            key = row["id"]
            entry = fused.get(key)
            if entry is None:
                entry = dict(row)
                payload = entry.get("payload")
                if isinstance(payload, str):
                    payload = json.loads(payload)
                entry["payload"] = payload if isinstance(payload, dict) else {}
                entry["_scores"] = {}
                entry["rrf"] = 0.0
                entry["channels"] = []
                fused[key] = entry
            entry["_scores"][channel] = max(value, entry["_scores"].get(channel, float("-inf")))
            entry["channels"].append(channel)
            weight = {
                "vector": HYBRID_VECTOR_WEIGHT,
                "fulltext": HYBRID_FULLTEXT_WEIGHT,
                "exact": HYBRID_EXACT_WEIGHT,
                "trgm": HYBRID_TRGM_WEIGHT,
                "title": HYBRID_TITLE_WEIGHT,
            }.get(channel, HYBRID_FULLTEXT_WEIGHT)
            entry["rrf"] += weight / (HYBRID_RRF_K + rank)

        async with self._pool.acquire() as conn:
            # 文号精确通道: 命中即给满权重, 保证"财税〔2019〕13号"这类结构化查询稳定排首位
            if docno_variants:
                params = list(base_params)
                conditions = list(base_conditions)
                params.append(docno_variants)
                vis_idx = len(params)
                # 前缀条件必须写成常量 LIKE 模式: 旧写法把 starts_with 放进相关子查询,
                # 每行执行一次, 生产 23,506 行实测 Seq Scan 733ms (SubPlan rows=16330)。
                like_clauses: list[str] = []
                for variant in docno_variants:
                    params.append(_like_prefix_pattern(variant))
                    like_clauses.append(f"doc_no LIKE ${len(params)}")
                prefix_clause = " OR ".join(like_clauses) or "FALSE"
                params.append(pool)
                lim_idx = len(params)
                # 主路径只走 doc_no (btree): 片段号形如 "父单号#A001", 等值/前缀即可命中。
                # 不在这里扫 payload —— 128MB 缓存的 NAS 上全表读 payload 冷缓存要数秒。
                sql = f"""
                    SELECT id, project_id, dataset_code, parent_id, batch_id,
                           doc_no, entity_name, amount, currency, event_date,
                           status, payload, created_at, updated_at,
                           1.0::float8 AS score
                    FROM shared.records
                    WHERE {' AND '.join(conditions)}
                      AND (
                        doc_no = ANY(${vis_idx}::text[])
                        OR {prefix_clause}
                      )
                    ORDER BY length(doc_no) ASC, id ASC
                    LIMIT ${lim_idx};
                """
                rows = await conn.fetch(sql, *params)
                if not rows:
                    # 兜底: 少数数据集 doc_no 不带父单前缀, 只能按 payload 父单号反查
                    fallback_sql = f"""
                        SELECT id, project_id, dataset_code, parent_id, batch_id,
                               doc_no, entity_name, amount, currency, event_date,
                               status, payload, created_at, updated_at,
                               1.0::float8 AS score
                        FROM shared.records
                        WHERE {' AND '.join(conditions)}
                          AND payload->>'parent_doc_no' = ANY(${vis_idx}::text[])
                        ORDER BY length(doc_no) ASC, id ASC
                        LIMIT ${lim_idx};
                    """
                    rows = await conn.fetch(fallback_sql, *params)
                if rows:
                    used_channels.append("exact")
                for rank, row in enumerate(rows, start=1):
                    merge(row, "exact", rank, 1.0)

            # 法规标题通道: 简称归一后按"标题/父单号包含全称"召回。
            # 与全文通道的本质区别: 正文里引用《税收征管法》的公告也会出现这些字,
            # 但只有法律本身 (doc_no / parent_doc_no) 带这个标题, 所以能一刀切开。
            if title_variants:
                params = list(base_params)
                conditions = list(base_conditions)
                # 前缀模式 (而非 %…%) 才能用上 idx_records_doc_pattern 的 text_pattern_ops:
                # 片段号形如"中华人民共和国税收征收管理法#A001", 父单 doc_no 就是标题本身,
                # 两种写法都以标题开头。实测 %name% 全表读 payload 520ms, 前缀匹配回到毫秒级。
                patterns: list[str] = []
                for name in title_variants:
                    for candidate in (name, f"中华人民共和国{name}"):
                        pattern = _like_prefix_pattern(candidate)
                        if pattern not in patterns:
                            patterns.append(pattern)
                params.append(patterns)
                like_idx = len(params)
                params.append(pool)
                lim_idx = len(params)
                sql = f"""
                    SELECT id, project_id, dataset_code, parent_id, batch_id,
                           doc_no, entity_name, amount, currency, event_date,
                           status, payload, created_at, updated_at,
                           1.0::float8 AS score
                    FROM shared.records
                    WHERE {' AND '.join(conditions)}
                      AND doc_no LIKE ANY(${like_idx}::text[])
                    ORDER BY length(doc_no) ASC, id ASC
                    LIMIT ${lim_idx};
                """
                rows = await conn.fetch(sql, *params)
                if rows:
                    used_channels.append("title")
                for rank, row in enumerate(rows, start=1):
                    merge(row, "title", rank, 1.0)

            if wants_vector:
                probe_sql = (
                    f"SELECT EXISTS(SELECT 1 FROM shared.records WHERE "
                    f"{' AND '.join(base_conditions)} AND embedding IS NOT NULL);"
                )
                has_vectors = await conn.fetchval(probe_sql, *base_params)
                if has_vectors:
                    params = list(base_params)
                    conditions = list(base_conditions) + ["embedding IS NOT NULL"]
                    vec_literal = f"[{','.join(str(x) for x in query_vector)}]"
                    params.append(vec_literal)
                    vec_idx = len(params)
                    params.append(pool)
                    lim_idx = len(params)
                    sql = f"""
                        SELECT id, project_id, dataset_code, parent_id, batch_id,
                               doc_no, entity_name, amount, currency, event_date,
                               status, payload, created_at, updated_at,
                               (1 - (embedding <=> ${vec_idx}::vector)) AS score
                        FROM shared.records
                        WHERE {' AND '.join(conditions)}
                        ORDER BY embedding <=> ${vec_idx}::vector ASC
                        LIMIT ${lim_idx};
                    """
                    # pgvector 规划器在宽投影 (含 payload) + 较大 LIMIT 时会改走全表扫描,
                    # 5k 行实测 390ms -> 28ms。事务内关闭 seqscan 并锁定 ef_search 以稳定走 HNSW。
                    ef_val = max(40, min(400, pool))
                    async with conn.transaction():
                        await conn.execute("SET LOCAL enable_seqscan = off")
                        await conn.execute(f"SET LOCAL hnsw.ef_search = {ef_val}")
                        rows = await conn.fetch(sql, *params)
                    if rows:
                        used_channels.append("vector")
                    for rank, row in enumerate(rows, start=1):
                        merge(row, "vector", rank, float(row["score"]))

            if wants_text:
                params = list(base_params)
                conditions = list(base_conditions)
                q_text = query_text.strip()
                params.append(q_text)
                q_idx = len(params)
                params.append(pool)
                lim_idx = len(params)
                sql = f"""
                    SELECT id, project_id, dataset_code, parent_id, batch_id,
                           doc_no, entity_name, amount, currency, event_date,
                           status, payload, created_at, updated_at,
                           ts_rank_cd(tsv_content, plainto_tsquery('simple', ${q_idx})) AS score
                    FROM shared.records
                    WHERE {' AND '.join(conditions)}
                      AND tsv_content @@ plainto_tsquery('simple', ${q_idx})
                    ORDER BY score DESC, event_date DESC, id DESC
                    LIMIT ${lim_idx};
                """
                rows = await conn.fetch(sql, *params)
                if rows:
                    used_channels.append("fulltext")
                for rank, row in enumerate(rows, start=1):
                    raw = float(row["score"])
                    merge(row, "fulltext", rank, raw / (1.0 + raw))

            # 中文多关键词通道 (pg_trgm 表达式 GIN 索引): tsvector 对空格分隔的中文
            # 关键词零命中, 全表子串 AND 在 NAS 上 5.8 秒; 走三元组索引后是毫秒级。
            if trgm_terms:

                async def _trgm_rows(terms: list[str]) -> list[Any]:
                    t_params = list(base_params)
                    clauses: list[str] = []
                    for term in terms:
                        t_params.append(f"%{term}%")
                        clauses.append(f"{TRGM_TEXT_EXPR} ILIKE ${len(t_params)}")
                    t_params.append(pool)
                    t_lim = len(t_params)
                    t_sql = f"""
                        SELECT id, project_id, dataset_code, parent_id, batch_id,
                               doc_no, entity_name, amount, currency, event_date,
                               status, payload, created_at, updated_at,
                               1.0::float8 AS score
                        FROM shared.records
                        WHERE {' AND '.join(base_conditions)}
                          AND {' AND '.join(clauses)}
                        ORDER BY event_date DESC, id DESC
                        LIMIT ${t_lim};
                    """
                    return await conn.fetch(t_sql, *t_params)

                t_rows = await _trgm_rows(trgm_terms)
                if not t_rows and len(trgm_terms) > 2:
                    # 严格 AND 过紧时退一步: 只留最具体的两个关键词, 仍走同一索引
                    t_rows = await _trgm_rows(trgm_terms[:2])
                if t_rows:
                    used_channels.append("trgm")
                for rank, row in enumerate(t_rows, start=1):
                    merge(row, "trgm", rank, 1.0)

        validity_aware = bool(dataset_code and dataset_code.strip().lower() in VALIDITY_AWARE_DATASETS)
        results: list[dict[str, Any]] = []
        max_rrf = max((e["rrf"] for e in fused.values()), default=0.0) or 1.0
        # 空格分隔的多关键词查询: 在已召回候选内按"命中词占比"微调排序。
        # 字面召回由 trgm 通道 (索引) 负责; 这里只对候选池 (<=100 行) 做覆盖度打分,
        # 额外 I/O 为零, 不会退回 5.8 秒级的全表子串扫描。
        kw_tokens = keyword_tokens(query_text) if (query_text and wants_text) else []
        for entry in fused.values():
            payload = entry.get("payload") or {}
            factor = self._validity_factor(payload) if validity_aware else 1.0
            if validity_aware:
                # 时效意图 (最新/现行): 近 3 年法规小幅加成, 不改动无时效意图的查询
                factor *= recency_factor(doc_year(entry), query_text)
            best = max(entry["_scores"].values()) if entry["_scores"] else 0.0
            score = round(best * factor, 4)
            entry["score"] = score
            coverage = 0.0
            if kw_tokens:
                haystack = " ".join(
                    [
                        str(entry.get("doc_no") or ""),
                        str(entry.get("entity_name") or ""),
                        json.dumps(payload, ensure_ascii=False),
                    ]
                )
                coverage = sum(1 for token in kw_tokens if token in haystack) / len(kw_tokens)
                entry["keyword_coverage"] = round(coverage, 3)
            entry["_boost"] = HYBRID_KEYWORD_BOOST * coverage
            # 归一化 RRF 仅在双通道融合时对外暴露; 单通道用可解释分数排序
            entry["rank_score"] = (
                round((entry["rrf"] / max_rrf) * factor, 6) if len(used_channels) >= 2 else None
            )
            raw_vec = entry["_scores"].get("vector")
            if raw_vec is not None:
                entry["vector_score"] = round(raw_vec, 4)
            entry.pop("_scores", None)
            # min_score 契约是"余弦相似度", 只约束"纯向量命中";
            # 命中全文/文号精确通道的记录不受该阈值约束——各通道分数量纲不同,
            # 套用 0.40 会把"文号精确命中"直接筛成 0 条。
            non_vector_channels = {"fulltext", "exact", "trgm", "title"}
            if min_score is not None and not (non_vector_channels & set(entry["channels"])):
                vec_score = entry.get("vector_score")
                if vec_score is not None and vec_score < min_score:
                    continue
            results.append(entry)

        channels_used = list(dict.fromkeys(used_channels))
        if len(channels_used) >= 2:
            results.sort(
                key=lambda r: ((r.get("rank_score") or 0.0) + r.get("_boost", 0.0), r.get("score") or 0.0),
                reverse=True,
            )
        else:
            # 单通道时 RRF 只反映位次, 会与"分数×时效系数"打架; 直接按可解释分数排序
            results.sort(key=lambda r: (r.get("score") or 0.0) + r.get("_boost", 0.0), reverse=True)
        for entry in results:
            entry.pop("_boost", None)
        page = results[offset : offset + limit]

        if len(channels_used) >= 2:
            mode = "hybrid_rrf"
        elif channels_used == ["vector"]:
            mode = "semantic_vector"
        elif channels_used == ["fulltext"]:
            mode = "fulltext_fallback"
        elif channels_used == ["exact"]:
            mode = "docno_exact"
        elif channels_used == ["trgm"]:
            mode = "trgm_keyword"
        elif channels_used == ["title"]:
            mode = "law_title"
        else:
            mode = "hybrid_rrf"
        return (page, mode) if return_mode else page

    async def _search_records_browse(
        self,
        *,
        project_id: str,
        limit: int,
        offset: int,
        dataset_code: str | None = None,
        status: str | list[str] | None = None,
    ) -> list[dict]:
        conditions = ["project_id = $1"]
        params: list[Any] = [project_id]
        if dataset_code:
            params.append(dataset_code.strip().lower())
            conditions.append(f"dataset_code = ${len(params)}")
        if status:
            if isinstance(status, (list, tuple, set)):
                st_arr = [str(s).strip().lower() for s in status if s and str(s).strip()]
                if st_arr:
                    params.append(st_arr)
                    conditions.append(f"status = ANY(${len(params)})")
            else:
                s_val = str(status).strip().lower()
                if s_val:
                    params.append(s_val)
                    conditions.append(f"status = ${len(params)}")
        else:
            conditions.append("status <> 'cancelled'")
        params.append(limit)
        lim_idx = len(params)
        params.append(offset)
        off_idx = len(params)
        sql = f"""
            SELECT id, project_id, dataset_code, parent_id, batch_id,
                   doc_no, entity_name, amount, currency, event_date,
                   status, payload, created_at, updated_at
            FROM shared.records
            WHERE {' AND '.join(conditions)}
            ORDER BY event_date DESC, id DESC
            LIMIT ${lim_idx} OFFSET ${off_idx};
        """
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(sql, *params)
        results = []
        for r in rows:
            d = dict(r)
            if isinstance(d.get("payload"), str):
                d["payload"] = json.loads(d["payload"])
            results.append(d)
        return results

    async def aggregate_record_stats(
        self,
        project_id: str,
        dataset_code: str | None = None,
        date_from: date | str | None = None,
        date_to: date | str | None = None,
        group_by: str = "month",
        status: str | list[str] | None = None,
    ) -> dict:
        """统计与汇总事实数据指标 (总笔数、总金额、分组汇总)。"""
        await self.ensure_datasets_and_records_schema()
        conditions = ["project_id = $1"]
        params: list[Any] = [project_id]

        if dataset_code:
            params.append(dataset_code.strip().lower())
            conditions.append(f"dataset_code = ${len(params)}")
        if date_from:
            d_from = date_from if isinstance(date_from, date) else date.fromisoformat(str(date_from).strip()[:10])
            params.append(d_from)
            conditions.append(f"event_date >= ${len(params)}")
        if date_to:
            d_to = date_to if isinstance(date_to, date) else date.fromisoformat(str(date_to).strip()[:10])
            params.append(d_to)
            conditions.append(f"event_date <= ${len(params)}")
        if status:
            if isinstance(status, (list, tuple, set)):
                st_arr = [str(s).strip().lower() for s in status if s and str(s).strip()]
                if st_arr:
                    params.append(st_arr)
                    conditions.append(f"status = ANY(${len(params)})")
            else:
                params.append(str(status).strip().lower())
                conditions.append(f"status = ${len(params)}")

        where_clause = " AND ".join(conditions)

        async with self._pool.acquire() as conn:
            summary_sql = f"""
                SELECT COUNT(*)::bigint AS total_count,
                       COALESCE(SUM(amount), 0) AS total_amount,
                       COALESCE(MIN(amount), 0) AS min_amount,
                       COALESCE(MAX(amount), 0) AS max_amount,
                       COALESCE(AVG(amount), 0) AS avg_amount
                FROM shared.records
                WHERE {where_clause};
            """
            sum_row = await conn.fetchrow(summary_sql, *params)
            summary = {
                "total_count": sum_row["total_count"],
                "total_amount": float(sum_row["total_amount"]),
                "min_amount": float(sum_row["min_amount"]),
                "max_amount": float(sum_row["max_amount"]),
                "avg_amount": float(sum_row["avg_amount"]),
            }

            group_by_norm = (group_by or "none").strip().lower()
            breakdown = []
            if group_by_norm in ("day", "month", "year", "currency", "status", "entity", "dataset"):
                if group_by_norm == "day":
                    group_expr = "event_date::text"
                elif group_by_norm == "month":
                    group_expr = "to_char(event_date, 'YYYY-MM')"
                elif group_by_norm == "year":
                    group_expr = "to_char(event_date, 'YYYY')"
                elif group_by_norm == "currency":
                    group_expr = "currency"
                elif group_by_norm == "status":
                    group_expr = "status"
                elif group_by_norm == "entity":
                    group_expr = "COALESCE(entity_name, 'Unknown')"
                elif group_by_norm == "dataset":
                    group_expr = "dataset_code"
                else:
                    group_expr = "to_char(event_date, 'YYYY-MM')"

                breakdown_sql = f"""
                    SELECT {group_expr} AS dimension,
                           COUNT(*)::bigint AS count,
                           COALESCE(SUM(amount), 0) AS total_amount,
                           COALESCE(AVG(amount), 0) AS avg_amount
                    FROM shared.records
                    WHERE {where_clause}
                    GROUP BY dimension
                    ORDER BY dimension ASC;
                """
                b_rows = await conn.fetch(breakdown_sql, *params)
                for r in b_rows:
                    breakdown.append({
                        "dimension": r["dimension"],
                        "count": r["count"],
                        "total_amount": float(r["total_amount"]),
                        "avg_amount": float(r["avg_amount"]),
                    })

            return {
                "project_id": project_id,
                "dataset_code": dataset_code,
                "summary": summary,
                "group_by": group_by_norm,
                "breakdown": breakdown,
            }


db = Database()


