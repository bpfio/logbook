"""Logbook 异步数据库操作层 (asyncpg + PostgreSQL 18)

特性:
- 二进制协议直连，零外部 C 库依赖
- 连接池严格硬锁 (min_size=1, max_size=3, 符合 CPU*2 黄金法则)
- 双平面 Schema 隔离自动路由
- 向量 HNSW 距离与全文混合召回
"""

import asyncio
import hashlib
import logging
import os
import json
import re
from datetime import datetime, date
from decimal import Decimal
from typing import Any
import asyncpg
from .models import (
    Project, slug_to_schema_name,
    AgentMessage, FileLease,
    Dataset, DataRecord, DatasetCategory, RecordStatus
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


def keyword_tokens(text: str, max_tokens: int = 6) -> list[str]:
    """把"小微企业 增值税 免税"这类空格分隔查询拆成关键词; 整句问法返回空。

    Postgres simple 分词不切中文, 整句会变成一个 lexeme, tsvector 通道对中文整句
    检索等于失效; 关键词式查询改走子串匹配 (strpos), 不依赖分词器。
    """
    tokens = [t for t in re.split(r"\s+", (text or "").strip()) if len(t) >= 2]
    if len(tokens) < 2:
        return []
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

# 批量写入单语句超时: 大 payload/慢磁盘上单条 INSERT 可能远超默认命令超时
BULK_STATEMENT_TIMEOUT = float(os.getenv("LOGBOOK_BULK_TIMEOUT", "180"))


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
        # 多用户双平面: identity 来自可信环境变量 (SSH 会话/stdio 注入)。
        # 数据面池 (self._pool) init 钩子执行 SET ROLE 降权到账户角色,
        # 系统面池 (self._system_pool) 以登录角色执行 DDL/授权等特权操作。
        # identity 为空 (CLI/迁移/存量测试) 时数据面不降权, 行为与单用户时代完全一致。
        self.identity: str | None = os.getenv("LOGBOOK_AGENT_ID", "").strip() or None
        self._pool: asyncpg.Pool | None = None
        self._system_pool: asyncpg.Pool | None = None
        self._runtime_loop: asyncio.AbstractEventLoop | None = None
        self._async_locks: dict[str, asyncio.Lock] = {}
        self._messaging_schema_ensured: bool = False
        self._datasets_and_records_schema_ensured: bool = False
        self._rls_verified: bool = False
        self._project_ready: set[str] = set()
        self._acl_bootstrapped: bool = False
        self._identity_active: bool = False
        # 可见性模式 (冻结态): open = 无任何项目挂组, 数据面不降权;
        # restricted = 存在项目挂组, 数据面 SET ROLE 走 RLS 逐行判定。
        # 缺省 restricted 是安全侧缺省: 只有确认无挂组才放开。
        self._acl_mode: str = "restricted"

    def _get_lock(self, name: str) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._runtime_loop is not loop:
            self._runtime_loop = loop
            self._async_locks.clear()
            self._project_ready.clear()
            self._messaging_schema_ensured = False
            self._datasets_and_records_schema_ensured = False
        lock = self._async_locks.get(name)
        if lock is None:
            lock = asyncio.Lock()
            self._async_locks[name] = lock
        return lock

    # =========================================================================
    # 多用户 ACL: 角色/池基座 (0.5.0)
    # =========================================================================

    @staticmethod
    def _qi(ident: str) -> str:
        """PG 标识符安全引用 (角色名/schema 名均已由上游正则约束)。"""
        return '"' + ident.replace('"', '""') + '"'

    @staticmethod
    def pg_role_name(kind: str, name: str) -> str:
        """确定性 PG 角色名: lb_u_<principal> / lb_g_<group>。

        PG 标识符硬上限 63 字节, 超长时以内容哈希截断保持确定性。
        """
        base = f"lb_{kind}_{name}"
        if len(base.encode()) <= 63:
            return base
        return f"lb_{kind}_{hashlib.sha256(name.encode()).hexdigest()[:20]}"

    @property
    def data_role_name(self) -> str | None:
        return self.pg_role_name("u", self.identity) if self.identity else None

    @property
    def acl_bootstrapped(self) -> bool:
        """ACL 基座是否已引导成功 (决定 ensure_project 是否补开放授权)。"""
        return self._acl_bootstrapped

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
        """数据面连接降权: 会话身份绑定 (SET ROLE + logbook.agent GUC)。

        仅在身份引导 (ensure_principal) 成功后生效; 失败降级 legacy 不降权。
        """
        # HNSW 近邻查询必须走定制计划: 一旦 PG 切到通用计划, 向量排序会退化为
        # 全表扫描 (实测 5k 行 250ms -> 2.5ms)。该 GUC 与会话身份无关, 先行设置。
        await conn.execute("SET plan_cache_mode = force_custom_plan")
        if self._acl_mode == "open":
            # 冻结可见性参数面: 无任何项目挂组时, RLS 判定恒为真。
            # 此时若仍 SET ROLE, 逐行函数会让全文检索放弃 idx_records_tsv 改走全扫
            # (实测 47ms -> 970ms 热 / 13s 冷)。等价且更快的做法是直接以属主执行。
            await conn.execute("SELECT set_config('logbook.acl_mode', 'open', false)")
            if self.identity:
                await conn.execute("SELECT set_config('logbook.agent', $1, false)", self.identity)
            return
        if self._identity_active and self.data_role_name:
            await conn.execute("SELECT set_config('role', $1, false)", self.data_role_name)
            await conn.execute("SELECT set_config('logbook.agent', $1, false)", self.identity)
        elif self.identity:
            # 有身份但未引导成功 (如无 CREATEROLE 权限): 保持 legacy 全通并记录
            await conn.execute("SELECT set_config('logbook.agent', $1, false)", self.identity)

    async def _reset_data_conn(self, conn: asyncpg.Connection):
        """数据面连接归还钩子: 替换 asyncpg 默认 reset。

        默认 reset 会执行 RESET ALL, 把 init 钩子设置的 logbook.agent 会话
        变量清空 (角色保留但身份 GUC 丢失, RLS 语义被破坏); 此处改为归还时
        重新断言会话身份, 同时重置会话级 GUC 参数 (如 hnsw.ef_search, OPT-17)。
        """
        if self._acl_mode == "open":
            await conn.execute("SELECT set_config('logbook.acl_mode', 'open', false)")
            if self.identity:
                await conn.execute("SELECT set_config('logbook.agent', $1, false)", self.identity)
        elif self._identity_active and self.data_role_name:
            await conn.execute("SELECT set_config('role', $1, false)", self.data_role_name)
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
            self._messaging_schema_ensured = False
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

    async def reset_data_pool(self):
        """群组授权变更后重建数据面池: SET ROLE 的成员关系是连接级快照, 必须换新连接生效。"""
        await self.close()

    async def ensure_project(self, project: str):
        """Ensure a project schema once per process and event loop.

        Schema/表 DDL 以系统面 (登录角色) 执行, 普通账户角色无建表权;
        建成后若 ACL 已引导, 为未挂组的 legacy 项目补公共只读读写授权。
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
                if self._acl_bootstrapped:
                    await self._ensure_schema_open_grants(conn, project)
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
            if self._acl_bootstrapped:
                await self._ensure_schema_open_grants(conn, s_name)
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
    # 多 Agent 对讲信箱与代码文件租约 (0.3.0)
    # =========================================================================

    # =========================================================================
    # 多用户分组权限 (0.5.0): 引导 / 账户 / 群组 / 项目挂载
    # 语义 (方案 A): 组内互见互写, 跨组不可见; 未挂组项目 legacy 全通; admin 全见。
    # 全部特权操作走系统面连接, 数据面仅经降权角色访问。
    # =========================================================================

    async def _ensure_schema_open_grants(self, conn: asyncpg.Connection, schema: str):
        """legacy 开放授权: 未挂组项目对全体认证账户 (logbook_authenticated) 开放读写。

        已挂组项目跳过 (挂载即收口, 由 grant_group_project 精确授权)。
        """
        attached = await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM shared.project_groups WHERE schema_name = $1)", schema
        )
        if attached:
            return
        auth = self._qi("logbook_authenticated")
        s = self._qi(schema)
        u = self._qi(self.user)
        await conn.execute(f"""
            GRANT USAGE ON SCHEMA {s} TO {auth};
            GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {s} TO {auth};
            GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {s} TO {auth};
            ALTER DEFAULT PRIVILEGES FOR ROLE {u} IN SCHEMA {s}
                GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {auth};
            ALTER DEFAULT PRIVILEGES FOR ROLE {u} IN SCHEMA {s}
                GRANT USAGE, SELECT ON SEQUENCES TO {auth};
        """)

    async def ensure_acl_bootstrap(self):
        """ACL 基座引导 (系统面, 幂等): 公共认证角色 + shared 面授权 + 存量 schema 开放授权。

        迁移 09 已建 ACL 表与 RLS; 本函数负责依赖执行者权限的角色/GRANT 面:
        - logbook_authenticated (NOLOGIN): 全体账户角色的公共权限锚点
        - shared 面对象授权 + 默认权限 (未来新表自动继承)
        - 存量项目 schema 一次性开放授权 (legacy 兼容, 挂组时收回)
        任何失败向上抛出, 由调用方降级 legacy。
        """
        if self._acl_bootstrapped:
            return
        spool = await self._acquire_system()
        async with spool.acquire() as conn:
            role_exists = await conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'logbook_authenticated')"
            )
            if not role_exists:
                await conn.execute("CREATE ROLE logbook_authenticated NOLOGIN")
            auth = self._qi("logbook_authenticated")
            u = self._qi(self.user)
            await conn.execute(f"GRANT USAGE ON SCHEMA shared TO {auth};")
            # shared 面数据表 (逐表守卫, 缺表跳过以兼容未迁移库)
            for table, privs in (
                ("principals", "SELECT"),
                ("projects", "SELECT"),
                ("agent_messages", "SELECT, INSERT, UPDATE"),
                ("file_leases", "SELECT, INSERT, UPDATE, DELETE"),
                ("rules", "SELECT, INSERT, UPDATE"),
                ("devlogs", "SELECT, INSERT, UPDATE"),
                ("researches", "SELECT, INSERT, UPDATE"),
                ("datasets", "SELECT, INSERT, UPDATE"),
                ("records", "SELECT, INSERT, UPDATE, DELETE"),
                # 正典直读视图 (16 迁移重建后会丢失原授权，需每次引导补齐)
                ("v_tasks", "SELECT, INSERT, UPDATE, DELETE"),
                ("v_findings", "SELECT, INSERT, UPDATE, DELETE"),
                ("v_waitings", "SELECT, INSERT, UPDATE, DELETE"),
                ("v_batches", "SELECT, INSERT, UPDATE, DELETE"),
                ("v_devlogs", "SELECT, INSERT, UPDATE, DELETE"),
                ("v_rules", "SELECT, INSERT, UPDATE, DELETE"),
                ("v_researches", "SELECT, INSERT, UPDATE, DELETE"),
                ("v_agent_messages", "SELECT, INSERT, UPDATE, DELETE"),
            ):
                if await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", f"shared.{table}"):
                    await conn.execute(f"GRANT {privs} ON shared.{self._qi(table)} TO {auth};")
            await conn.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA shared TO {auth};")
            await conn.execute(f"""
                ALTER DEFAULT PRIVILEGES FOR ROLE {u} IN SCHEMA shared
                    GRANT SELECT, INSERT, UPDATE ON TABLES TO {auth};
                ALTER DEFAULT PRIVILEGES FOR ROLE {u} IN SCHEMA shared
                    GRANT USAGE, SELECT ON SEQUENCES TO {auth};
            """)
            # 存量项目 schema 开放授权 (幂等, 已挂组跳过)
            schemas = await conn.fetch("""
                SELECT nspname FROM pg_namespace
                WHERE nspname NOT IN ('pg_catalog', 'information_schema', 'shared', 'public')
                  AND nspname NOT LIKE 'pg_%';
            """)
            for row in schemas:
                await self._ensure_schema_open_grants(conn, row["nspname"])
        self._acl_bootstrapped = True
        await self.refresh_acl_mode()

    async def refresh_acl_mode(self) -> str:
        """重算可见性模式 (挂组/摘组后必须调用)。

        - open       : shared.project_groups 为空, 可见性判定恒为真,
                       数据面以属主执行, RLS 不参与, 全文检索可命中 GIN 索引;
        - restricted : 存在项目挂组, 数据面按身份 SET ROLE 走逐行判定。

        模式写入连接 init 钩子, 切换模式必须换池, 故变化时关闭数据面池。
        """
        spool = await self._acquire_system()
        async with spool.acquire() as conn:
            grouped = await conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM shared.project_groups);"
            )
        mode = "restricted" if grouped else "open"
        if mode != self._acl_mode:
            await self.close()
        self._acl_mode = mode
        return mode

    async def ensure_principal(self, agent_name: str | None = None, is_admin: bool | None = None) -> dict:
        """注册/刷新账户并同步 PG 角色 (系统面, 幂等)。

        - principals 行: LOGBOOK_ADMIN_AGENTS 环境变量中的身份强制置 admin
        - PG 账户角色 lb_u_<name> (NOLOGIN, INHERIT) + 公共角色成员
        - 群组成员关系同步: principal_groups → GRANT 群组角色
        成功后标记 _identity_active, 数据面连接 init 钩子开始执行 SET ROLE。
        """
        name = (agent_name or self.identity or "").strip()
        if not name:
            raise ValueError("principal agent_name is required")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", name):
            raise ValueError(f"invalid principal name: {name!r}")
        admin_env = {
            a.strip() for a in os.getenv("LOGBOOK_ADMIN_AGENTS", "").split(",") if a.strip()
        }
        want_admin = True if name in admin_env else (bool(is_admin) if is_admin is not None else None)

        spool = await self._acquire_system()
        async with spool.acquire() as conn:
            row = await conn.fetchrow("""
                INSERT INTO shared.principals (agent_name, is_admin)
                VALUES ($1, COALESCE($2, FALSE))
                ON CONFLICT (agent_name) DO UPDATE SET
                    is_admin = COALESCE($2, shared.principals.is_admin),
                    updated_at = CURRENT_TIMESTAMP
                RETURNING agent_name, is_admin;
            """, name, want_admin)

            user_role = self._qi(self.pg_role_name("u", name))
            if not await conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = $1)",
                self.pg_role_name("u", name),
            ):
                await conn.execute(f"CREATE ROLE {user_role} NOLOGIN INHERIT")
            else:
                await conn.execute(f"ALTER ROLE {user_role} NOLOGIN INHERIT")

            if await conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'logbook_authenticated')"
            ):
                await conn.execute(
                    f"GRANT logbook_authenticated TO {user_role}"
                )

            # 群组角色成员同步 (角色缺失则重建, 兼容手工 drop)
            memberships = await conn.fetch("""
                SELECT g.id, g.group_name FROM shared.principal_groups m
                JOIN shared.groups g ON g.id = m.group_id
                WHERE m.agent_name = $1;
            """, name)
            for g in memberships:
                grp_role_name = self.pg_role_name("g", g["group_name"])
                if not await conn.fetchval(
                    "SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = $1)", grp_role_name
                ):
                    await conn.execute(f"CREATE ROLE {self._qi(grp_role_name)} NOLOGIN NOINHERIT")
                await conn.execute(
                    f"GRANT {self._qi(grp_role_name)} TO {user_role}"
                )

        if name == (self.identity or ""):
            self._identity_active = True
        return dict(row)

    async def is_admin(self, agent_name: str) -> bool:
        await self.connect()
        async with self._pool.acquire() as conn:
            return bool(await conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM shared.principals WHERE agent_name = $1 AND is_admin)",
                agent_name,
            ))

    async def principal_exists(self, agent_name: str) -> bool:
        """收件人账户存在性校验 (SECURITY DEFINER, 数据面可调, 不暴露 principals 全表)。"""
        await self.connect()
        async with self._pool.acquire() as conn:
            return bool(await conn.fetchval(
                "SELECT shared.acl_principal_exists($1)", agent_name
            ))

    async def probe_project(self, schema_name: str, agent: str | None = None) -> dict:
        """系统面探测项目物理存在性与指定身份可见性 (供 project_init 语义化报错)。"""
        spool = await self._acquire_system()
        async with spool.acquire() as conn:
            exists = bool(await conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM information_schema.schemata WHERE schema_name = $1)",
                schema_name,
            ))
            visible = bool(await conn.fetchval(
                "SELECT shared.acl_project_visible($1, $2)", schema_name, agent
            )) if exists else False
            return {"exists": exists, "visible": visible}

    async def create_group(self, group_name: str, description: str | None, creator: str | None) -> dict:
        """创建群组 + 对应 PG 群组角色 (系统面, mcp 层 admin 门禁)。"""
        spool = await self._acquire_system()
        async with spool.acquire() as conn:
            row = await conn.fetchrow("""
                INSERT INTO shared.groups (group_name, description, created_by)
                VALUES ($1, $2, $3)
                ON CONFLICT (group_name) DO UPDATE SET description = COALESCE(EXCLUDED.description, shared.groups.description)
                RETURNING id, group_name, description, created_by, created_at;
            """, group_name, description, creator)
            role_name = self.pg_role_name("g", group_name)
            if not await conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = $1)", role_name
            ):
                await conn.execute(f"CREATE ROLE {self._qi(role_name)} NOLOGIN NOINHERIT")
            return dict(row)

    async def list_groups(self) -> list[dict]:
        """群组列表: 成员与挂载项目汇总 (系统面元数据读, 成员关系表不对数据面授权)。"""
        spool = await self._acquire_system()
        async with spool.acquire() as conn:
            groups = await conn.fetch("""
                SELECT g.id, g.group_name, g.description, g.created_by, g.created_at,
                       COALESCE(m.members, '{}') AS members,
                       COALESCE(p.schemas, '{}') AS schemas
                FROM shared.groups g
                LEFT JOIN LATERAL (
                    SELECT array_agg(mg.agent_name ORDER BY mg.agent_name) AS members
                    FROM shared.principal_groups mg WHERE mg.group_id = g.id
                ) m ON TRUE
                LEFT JOIN LATERAL (
                    SELECT array_agg(pg.schema_name ORDER BY pg.schema_name) AS schemas
                    FROM shared.project_groups pg WHERE pg.group_id = g.id
                ) p ON TRUE
                ORDER BY g.group_name;
            """)
            return [dict(r) for r in groups]

    async def _group_id(self, conn: asyncpg.Connection, group_name: str) -> int:
        gid = await conn.fetchval(
            "SELECT id FROM shared.groups WHERE group_name = $1", group_name
        )
        if gid is None:
            raise ValueError(f"group not found: {group_name}")
        return gid

    async def grant_group_project(self, group_name: str, schema_name: str, operator: str | None) -> None:
        """项目挂载到群组 (挂载即收口): 挂组并精确授权, 同时收回公共开放授权。"""
        spool = await self._acquire_system()
        async with spool.acquire() as conn:
            gid = await self._group_id(conn, group_name)
            await conn.execute("""
                INSERT INTO shared.project_groups (schema_name, group_id, granted_by)
                VALUES ($1, $2, $3)
                ON CONFLICT (schema_name, group_id) DO NOTHING;
            """, schema_name, gid, operator)
            await self._apply_schema_group_grants(conn, schema_name)
        # 挂组即从开放态切换到受限态, 必须换池让新连接启用 RLS 身份
        await self.refresh_acl_mode()

    async def revoke_group_project(self, group_name: str, schema_name: str, operator: str | None) -> None:
        """项目摘除群组: 若摘后无任何挂载组, 项目回到 legacy 开放态。"""
        spool = await self._acquire_system()
        async with spool.acquire() as conn:
            gid = await self._group_id(conn, group_name)
            await conn.execute(
                "DELETE FROM shared.project_groups WHERE schema_name = $1 AND group_id = $2",
                schema_name, gid,
            )
            await self._apply_schema_group_grants(conn, schema_name)
        # 摘组后若无任何挂载, 回到开放态 (快路径)
        await self.refresh_acl_mode()

    async def _apply_schema_group_grants(self, conn: asyncpg.Connection, schema: str):
        """重算项目 schema 授权面: 无挂组 → 开放; 有挂组 → 仅挂载群组角色 (含默认权限)。"""
        rows = await conn.fetch("""
            SELECT g.group_name FROM shared.project_groups pg
            JOIN shared.groups g ON g.id = pg.group_id
            WHERE pg.schema_name = $1 ORDER BY g.group_name;
        """, schema)
        auth = self._qi("logbook_authenticated")
        s = self._qi(schema)
        u = self._qi(self.user)
        if not rows:
            await conn.execute(f"GRANT USAGE ON SCHEMA {s} TO {auth};")
            await self._ensure_schema_open_grants(conn, schema)
            return
        # 收口: 先收回公共授权
        await conn.execute(f"""
            REVOKE ALL ON SCHEMA {s} FROM {auth};
            REVOKE ALL ON ALL TABLES IN SCHEMA {s} FROM {auth};
            REVOKE ALL ON ALL SEQUENCES IN SCHEMA {s} FROM {auth};
            ALTER DEFAULT PRIVILEGES FOR ROLE {u} IN SCHEMA {s}
                REVOKE ALL ON TABLES FROM {auth};
            ALTER DEFAULT PRIVILEGES FOR ROLE {u} IN SCHEMA {s}
                REVOKE ALL ON SEQUENCES FROM {auth};
        """)
        # 再按挂载群组逐一授权
        grp_roles = [self.pg_role_name("g", r["group_name"]) for r in rows]
        for role_name in grp_roles:
            if not await conn.fetchval(
                "SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = $1)", role_name
            ):
                await conn.execute(f"CREATE ROLE {self._qi(role_name)} NOLOGIN NOINHERIT")
            q = self._qi(role_name)
            await conn.execute(f"GRANT USAGE ON SCHEMA {s} TO {q};")
        await conn.execute(f"""
            GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {s} TO {', '.join(self._qi(r) for r in grp_roles)};
            GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA {s} TO {', '.join(self._qi(r) for r in grp_roles)};
            ALTER DEFAULT PRIVILEGES FOR ROLE {u} IN SCHEMA {s}
                GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {', '.join(self._qi(r) for r in grp_roles)};
            ALTER DEFAULT PRIVILEGES FOR ROLE {u} IN SCHEMA {s}
                GRANT USAGE, SELECT ON SEQUENCES TO {', '.join(self._qi(r) for r in grp_roles)};
        """)
        # 摘除已不在挂载列表中的群组角色残留授权
        for role_name in await self._all_group_role_names(conn):
            if role_name not in grp_roles:
                q = self._qi(role_name)
                await conn.execute(f"""
                    REVOKE ALL ON SCHEMA {s} FROM {q};
                    REVOKE ALL ON ALL TABLES IN SCHEMA {s} FROM {q};
                    REVOKE ALL ON ALL SEQUENCES IN SCHEMA {s} FROM {q};
                    ALTER DEFAULT PRIVILEGES FOR ROLE {u} IN SCHEMA {s}
                        REVOKE ALL ON TABLES FROM {q};
                    ALTER DEFAULT PRIVILEGES FOR ROLE {u} IN SCHEMA {s}
                        REVOKE ALL ON SEQUENCES FROM {q};
                """)

    async def _all_group_role_names(self, conn: asyncpg.Connection) -> list[str]:
        rows = await conn.fetch("SELECT group_name FROM shared.groups ORDER BY group_name")
        return [self.pg_role_name("g", r["group_name"]) for r in rows]

    async def add_group_member(self, group_name: str, agent_name: str, operator: str | None) -> None:
        """加人进群: 登记 principals + principal_groups 并 GRANT 群组角色。"""
        await self.ensure_principal(agent_name)
        spool = await self._acquire_system()
        async with spool.acquire() as conn:
            gid = await self._group_id(conn, group_name)
            await conn.execute("""
                INSERT INTO shared.principal_groups (agent_name, group_id, granted_by)
                VALUES ($1, $2, $3)
                ON CONFLICT (agent_name, group_id) DO NOTHING;
            """, agent_name, gid, operator)
            grp_role = self._qi(self.pg_role_name("g", group_name))
            user_role = self._qi(self.pg_role_name("u", agent_name))
            await conn.execute(f"GRANT {grp_role} TO {user_role}")

    async def remove_group_member(self, group_name: str, agent_name: str, operator: str | None) -> bool:
        """移出群组: 删关系行并 REVOKE 群组角色。返回是否确有移除。"""
        spool = await self._acquire_system()
        async with spool.acquire() as conn:
            gid = await self._group_id(conn, group_name)
            deleted = await conn.fetchval(
                "DELETE FROM shared.principal_groups WHERE agent_name = $1 AND group_id = $2 RETURNING 1",
                agent_name, gid,
            )
            if deleted:
                grp_role = self._qi(self.pg_role_name("g", group_name))
                user_role = self._qi(self.pg_role_name("u", agent_name))
                await conn.execute(f"REVOKE {grp_role} FROM {user_role}")
            return bool(deleted)

    async def get_principal_groups(self, agent_name: str) -> list[str]:
        spool = await self._acquire_system()
        async with spool.acquire() as conn:
            rows = await conn.fetch("""
                SELECT g.group_name FROM shared.principal_groups m
                JOIN shared.groups g ON g.id = m.group_id
                WHERE m.agent_name = $1 ORDER BY g.group_name;
            """, agent_name)
            return [r["group_name"] for r in rows]

    async def ensure_messaging_schema(self):
        """Verify the migration-managed messaging and lease schema once per loop."""
        await self.connect()
        if self._messaging_schema_ensured:
            return
        async with self._get_lock("messaging_schema"):
            if self._messaging_schema_ensured:
                return
            async with self._pool.acquire() as conn:
                ready = bool(await conn.fetchval("""
                    SELECT to_regclass('shared.agent_messages') IS NOT NULL
                       AND to_regclass('shared.file_leases') IS NOT NULL
                       AND EXISTS (
                           SELECT 1 FROM information_schema.columns
                           WHERE table_schema = 'shared'
                             AND table_name = 'agent_messages'
                             AND column_name = 'read_by_agent'
                       )
                """))
            if not ready:
                raise RuntimeError(
                    "messaging schema is not migrated; run python -m logbook.migrate up"
                )
            self._messaging_schema_ensured = True

    async def send_agent_message(
        self,
        project_id: str,
        from_agent: str,
        to_agent: str,
        subject: str,
        content: str,
        task_id: str | None = None,
        thread_id: str | None = None,
        from_ip: str = "0.0.0.0",
        to_ip: str = "0.0.0.0",
    ) -> AgentMessage:
        await self.ensure_messaging_schema()
        now = get_beijing_now()
        async with self._pool.acquire() as conn:
            # 收件箱余量防灌爆 (SECURITY DEFINER 函数, 发件人视角也可校验收件人余量)
            has_room = await conn.fetchval(
                "SELECT shared.acl_mailbox_has_room($1)", to_agent
            )
            if not has_room:
                from .errors import ToolError
                raise ToolError(
                    "RECIPIENT_MAILBOX_FULL",
                    f"收件人 [{to_agent}] 的未读信箱已达容量上限, 投递被拒收; 请其先查收清理信箱。",
                )
            # 生成新 message_id 并统一落入 shared.records
            msg_id = await conn.fetchval("""
                SELECT COALESCE(MAX((payload->>'message_id')::bigint), 0) + 1
                FROM shared.records WHERE dataset_code = 'sys_message';
            """)
            doc_no = f"MSG-{msg_id}"
            actual_thread_id = thread_id or f"t-{msg_id}"
            payload = {
                "message_id": msg_id,
                "from_agent": from_agent,
                "from_ip": from_ip,
                "to_agent": to_agent,
                "to_ip": to_ip,
                "subject": subject,
                "content": content,
                "task_id": task_id,
                "thread_id": actual_thread_id,
                "is_read": False,
                "read_at": None,
                "read_by_agent": None,
                "is_archived": False,
                "archived_at": None,
            }
            ev_date = now.date()
            await conn.execute("""
                INSERT INTO shared.records (
                    project_id, dataset_code, doc_no, entity_name, status, event_date, payload, created_at, updated_at
                ) VALUES (
                    $1, 'sys_message', $2, $3, 'unread', $4, $5::jsonb, $6, $7
                );
            """, project_id, doc_no, subject[:255], ev_date, json.dumps(payload, ensure_ascii=False), now, now)

            return AgentMessage(
                id=msg_id,
                project_id=project_id,
                from_agent=from_agent,
                from_ip=from_ip,
                to_agent=to_agent,
                to_ip=to_ip,
                subject=subject,
                content=content,
                task_id=task_id,
                thread_id=actual_thread_id,
                is_read=False,
                read_at=None,
                created_at=now,
            )

    async def get_agent_inbox(
        self,
        project_id: str | None,
        agent_name: str,
        unread_only: bool = True,
        limit: int = 20,
        include_archived: bool = False,
    ) -> list[AgentMessage]:
        await self.ensure_messaging_schema()
        limit = self._clamp_limit(limit, default=20)
        conditions = ["to_agent = $1", "is_archived = FALSE"]
        params: list[Any] = [agent_name]

        if unread_only:
            conditions.append("is_read = FALSE")
        if include_archived:
            conditions.pop(1)
        if project_id:
            params.append(project_id)
            conditions.append(f"project_id = ${len(params)}")

        where_clause = " AND ".join(conditions)
        params.append(limit)
        query = f"""
            SELECT id, project_id, from_agent, from_ip, to_agent, to_ip, subject, content,
                   task_id, thread_id, is_read, read_at, created_at
            FROM shared.agent_messages
            WHERE {where_clause}
            ORDER BY created_at DESC
            LIMIT ${len(params)};
        """
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(query, *params)
            return [AgentMessage(**dict(r)) for r in rows]

    async def get_agent_message(
        self,
        message_id: int,
        agent_name: str,
    ) -> AgentMessage | None:
        """按 id 取单封信 (仅收发双方可见, RLS 双保险)。"""
        await self.ensure_messaging_schema()
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow("""
                SELECT id, project_id, from_agent, from_ip, to_agent, to_ip, subject, content,
                       task_id, thread_id, is_read, read_at, created_at
                FROM shared.agent_messages
                WHERE id = $1 AND ($2 = '' OR from_agent = $2 OR to_agent = $2);
            """, message_id, agent_name)
            return AgentMessage(**dict(row)) if row else None

    async def reply_agent_message(
        self,
        message_id: int,
        me: str,
        content: str,
        subject: str | None = None,
        from_ip: str = "0.0.0.0",
        to_ip: str = "0.0.0.0",
    ) -> AgentMessage | None:
        """回复信件: 沿用父信 thread_id/project/task, 收件人取对方 (父信发件人或收件人)。

        父信不存在或非收发双方 → None (RLS 语义: 不可见即不存在)。
        """
        parent = await self.get_agent_message(message_id, me)
        if parent is None:
            return None
        other = parent.to_agent if me == parent.from_agent else parent.from_agent
        thread_id = parent.thread_id or f"t-{parent.id}"
        # 父信无线索时物化 thread_id, 保证会话视图能拉到根信 (仅收发双方可执行)
        if not parent.thread_id:
            msg_key = str(parent.id)
            async with self._pool.acquire() as conn:
                await conn.execute("""
                    UPDATE shared.records
                    SET payload = jsonb_set(payload, '{thread_id}', to_jsonb($2::text))
                    WHERE dataset_code = 'sys_message'
                      AND (doc_no = 'MSG-' || $1 OR payload->>'message_id' = $1)
                      AND (payload->>'thread_id' IS NULL OR payload->>'thread_id' = '');
                """, msg_key, thread_id)
        final_subject = subject or (parent.subject if parent.subject.startswith("Re:") else f"Re: {parent.subject}")
        return await self.send_agent_message(
            project_id=parent.project_id,
            from_agent=me,
            to_agent=other,
            subject=final_subject[:256],
            content=content,
            task_id=parent.task_id,
            thread_id=thread_id,
            from_ip=from_ip,
            to_ip=to_ip,
        )

    async def get_agent_thread(
        self,
        thread_id: str,
        agent_name: str,
        project_id: str | None = None,
        limit: int = 50,
    ) -> list[AgentMessage]:
        """拉取会话线索 (仅收发双方可见, 时间正序)。"""
        await self.ensure_messaging_schema()
        limit = self._clamp_limit(limit, default=50)
        conditions = ["thread_id = $1", "is_archived = FALSE",
                      "(from_agent = $2 OR to_agent = $2)"]
        params: list[Any] = [thread_id, agent_name]
        if project_id:
            params.append(project_id)
            conditions.append(f"project_id = ${len(params)}")
        params.append(limit)
        query = f"""
            SELECT id, project_id, from_agent, from_ip, to_agent, to_ip, subject, content,
                   task_id, thread_id, is_read, read_at, created_at
            FROM shared.agent_messages
            WHERE {" AND ".join(conditions)}
            ORDER BY created_at ASC, id ASC
            LIMIT ${len(params)};
        """
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(query, *params)
            return [AgentMessage(**dict(r)) for r in rows]

    async def get_agent_sent(
        self,
        agent_name: str,
        project_id: str | None = None,
        limit: int = 20,
    ) -> list[AgentMessage]:
        """已发送箱。"""
        await self.ensure_messaging_schema()
        limit = self._clamp_limit(limit, default=20)
        conditions = ["from_agent = $1"]
        params: list[Any] = [agent_name]
        if project_id:
            params.append(project_id)
            conditions.append(f"project_id = ${len(params)}")
        params.append(limit)
        query = f"""
            SELECT id, project_id, from_agent, from_ip, to_agent, to_ip, subject, content,
                   task_id, thread_id, is_read, read_at, created_at
            FROM shared.agent_messages
            WHERE {" AND ".join(conditions)}
            ORDER BY created_at DESC
            LIMIT ${len(params)};
        """
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(query, *params)
            return [AgentMessage(**dict(r)) for r in rows]

    async def search_agent_messages(
        self,
        agent_name: str,
        query: str,
        project_id: str | None = None,
        limit: int = 20,
    ) -> list[AgentMessage]:
        """信件全文模糊检索 (仅收发双方可见, pg_trgm ILIKE)。"""
        await self.ensure_messaging_schema()
        limit = self._clamp_limit(limit, default=20)
        conditions = ["(from_agent = $1 OR to_agent = $1)"]
        params: list[Any] = [agent_name]
        if project_id:
            params.append(project_id)
            conditions.append(f"project_id = ${len(params)}")
        if query and query.strip():
            params.append(query.strip())
            q_idx = len(params)
            conditions.append(f"(subject ILIKE '%' || ${q_idx} || '%' OR content ILIKE '%' || ${q_idx} || '%')")
        params.append(limit)
        sql = f"""
            SELECT id, project_id, from_agent, from_ip, to_agent, to_ip, subject, content,
                   task_id, thread_id, is_read, read_at, created_at
            FROM shared.agent_messages
            WHERE {" AND ".join(conditions)}
            ORDER BY created_at DESC
            LIMIT ${len(params)};
        """
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(sql, *params)
            return [AgentMessage(**dict(r)) for r in rows]

    async def archive_agent_message(
        self,
        message_id: int,
        agent_name: str,
        archived: bool = True,
    ) -> AgentMessage | None:
        """归档/恢复信件 (仅收件人可操作自己的信箱视图)。"""
        await self.ensure_messaging_schema()
        now = get_beijing_now()
        archived_at_str = now.isoformat() if archived else None
        msg_key = str(message_id)
        async with self._pool.acquire() as conn:
            row = await conn.fetchrow("""
                SELECT id, payload, status FROM shared.records
                WHERE dataset_code = 'sys_message'
                  AND (doc_no = 'MSG-' || $1 OR payload->>'message_id' = $1)
                  AND payload->>'to_agent' = $2;
            """, msg_key, agent_name)
            if not row:
                return None
            
            p = row["payload"] if isinstance(row["payload"], dict) else json.loads(row["payload"] or "{}")
            p["is_archived"] = archived
            p["archived_at"] = archived_at_str
            new_status = "archived" if archived else ("read" if p.get("is_read") else "unread")
            await conn.execute("""
                UPDATE shared.records
                SET status = $2, payload = $3::jsonb, updated_at = $4
                WHERE id = $1;
            """, row["id"], new_status, json.dumps(p, ensure_ascii=False), now)

            # 视图 id 取 COALESCE(payload.message_id, 记录ID)，与入参 message_id 未必同源；
            # 用物理记录 ID 精确回读，避免"更新成功但返回 None"。
            v_row = await conn.fetchrow("SELECT * FROM shared.v_agent_messages WHERE record_id = $1;", row["id"])
            return AgentMessage(**dict(v_row)) if v_row else None

    async def count_agent_unread(
        self,
        agent_name: str,
        project_id: str | None = None,
    ) -> int:
        """本人未读信件计数 (开工简报/信箱角标)。"""
        await self.ensure_messaging_schema()
        conditions = ["to_agent = $1", "is_read = FALSE", "is_archived = FALSE"]
        params: list[Any] = [agent_name]
        if project_id:
            params.append(project_id)
            conditions.append(f"project_id = ${len(params)}")
        async with self._pool.acquire() as conn:
            return int(await conn.fetchval(
                f"SELECT COUNT(*) FROM shared.v_agent_messages WHERE {' AND '.join(conditions)}",
                *params,
            ))

    async def read_agent_message(
        self,
        message_id: int,
        agent_name: str | None = None,
    ) -> AgentMessage | None:
        recipient = (agent_name or "").strip()
        if not recipient:
            raise ValueError("recipient agent identity is required")
        await self.ensure_messaging_schema()
        now = get_beijing_now()
        msg_key = str(message_id)
        # 信箱是点对点隐私边界：收件人可能不在项目组内，数据面 RLS 会误拦截。
        # 这里用系统面读取，并由下方显式 payload->>'to_agent' = 收件人 条件做鉴权。
        spool = await self._acquire_system()
        async with spool.acquire() as conn:
            row = await conn.fetchrow("""
                SELECT id, payload, status FROM shared.records
                WHERE dataset_code = 'sys_message'
                  AND (doc_no = 'MSG-' || $1 OR payload->>'message_id' = $1)
                  AND payload->>'to_agent' = $2;
            """, msg_key, recipient)
            if not row:
                exists = await conn.fetchval(
                    "SELECT EXISTS (SELECT 1 FROM shared.records WHERE dataset_code = 'sys_message' AND (doc_no = 'MSG-' || $1 OR payload->>'message_id' = $1))",
                    msg_key,
                )
                if exists:
                    logger.warning(
                        "Rejected mailbox read: message_id=%s recipient=%s",
                        message_id,
                        recipient,
                    )
                return None
            
            p = row["payload"] if isinstance(row["payload"], dict) else json.loads(row["payload"] or "{}")
            p["is_read"] = True
            if not p.get("read_at"):
                p["read_at"] = now.isoformat()
            if not p.get("read_by_agent"):
                p["read_by_agent"] = recipient
            new_status = "archived" if p.get("is_archived") else "read"
            await conn.execute("""
                UPDATE shared.records
                SET status = $2, payload = $3::jsonb, updated_at = $4
                WHERE id = $1;
            """, row["id"], new_status, json.dumps(p, ensure_ascii=False), now)

            v_row = await conn.fetchrow("SELECT * FROM shared.v_agent_messages WHERE id = $1;", message_id)
            return AgentMessage(**dict(v_row)) if v_row else None

    async def get_mailbox_summary(
        self,
        project_id: str,
    ) -> list[dict]:
        """获取项目内对讲信箱的未读信件概况与最新时间戳。"""
        await self.ensure_messaging_schema()
        async with self._pool.acquire() as conn:
            rows = await conn.fetch("""
                SELECT to_agent,
                       COUNT(*)::int AS unread_count,
                       MAX(created_at) AS latest_at,
                       array_agg(id ORDER BY id DESC) AS unread_ids
                FROM shared.agent_messages
                WHERE project_id = $1 AND is_read = FALSE
                GROUP BY to_agent
                ORDER BY latest_at DESC;
            """, project_id)
            return [dict(r) for r in rows]

    async def acquire_file_lease(
        self,
        project_id: str,
        agent_name: str,
        file_path: str,
        duration_seconds: int = 300,
        agent_ip: str = "0.0.0.0",
    ) -> tuple[bool, FileLease | None, str | None]:
        """申请代码文件租约。返回 (success, lease, conflict_agent_if_failed)。"""
        await self.ensure_messaging_schema()
        duration_seconds = max(10, min(duration_seconds, 3600))
        async with self._pool.acquire() as conn:
            result = await conn.fetchrow("""
                WITH attempted AS (
                    INSERT INTO shared.file_leases
                        (project_id, agent_name, agent_ip, file_path, lease_expires_at, created_at)
                    VALUES (
                        $1, $2, $3, $4,
                        CURRENT_TIMESTAMP + ($5 * INTERVAL '1 second'),
                        CURRENT_TIMESTAMP
                    )
                    ON CONFLICT (project_id, file_path) DO UPDATE SET
                        agent_name = EXCLUDED.agent_name,
                        agent_ip = EXCLUDED.agent_ip,
                        lease_expires_at = CURRENT_TIMESTAMP + ($5 * INTERVAL '1 second'),
                        created_at = CURRENT_TIMESTAMP
                    WHERE shared.file_leases.lease_expires_at <= CURRENT_TIMESTAMP
                       OR shared.file_leases.agent_name = EXCLUDED.agent_name
                    RETURNING id, project_id, agent_name, agent_ip, file_path,
                              lease_expires_at, created_at
                ), current AS (
                    SELECT id, project_id, agent_name, agent_ip, file_path,
                           lease_expires_at, created_at
                    FROM shared.file_leases
                    WHERE project_id = $1 AND file_path = $4
                )
                SELECT
                    (SELECT to_jsonb(attempted) FROM attempted) AS attempted,
                    (SELECT to_jsonb(current) FROM current) AS current;
            """, project_id, agent_name, agent_ip, file_path, duration_seconds)
            attempted = json.loads(result["attempted"]) if result["attempted"] else None
            if attempted:
                return True, FileLease(**attempted), None

            conflict_row = json.loads(result["current"]) if result["current"] else None
            if conflict_row:
                return False, FileLease(**conflict_row), conflict_row["agent_name"]
            return False, None, None

    async def release_file_lease(
        self,
        project_id: str,
        agent_name: str,
        file_path: str,
    ) -> bool:
        """释放代码文件租约。"""
        await self.ensure_messaging_schema()
        async with self._pool.acquire() as conn:
            res = await conn.execute("""
                DELETE FROM shared.file_leases
                WHERE project_id = $1 AND file_path = $2 AND agent_name = $3;
            """, project_id, file_path, agent_name)
            return res == "DELETE 1"

    async def query_file_leases(
        self,
        project_id: str,
    ) -> list[FileLease]:
        """查询项目内所有尚未过期的有效文件租约。"""
        await self.ensure_messaging_schema()
        async with self._pool.acquire() as conn:
            rows = await conn.fetch("""
                SELECT id, project_id, agent_name, agent_ip, file_path, lease_expires_at, created_at
                FROM shared.file_leases
                WHERE project_id = $1 AND lease_expires_at > CURRENT_TIMESTAMP
                ORDER BY lease_expires_at ASC;
            """, project_id)
            return [FileLease(**dict(r)) for r in rows]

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
                CREATE INDEX IF NOT EXISTS idx_records_vector_hnsw ON shared.records USING hnsw (embedding vector_cosine_ops)
                    WITH (m = 16, ef_construction = 64);

                ALTER TABLE shared.records ENABLE ROW LEVEL SECURITY;

                DO $auth$
                BEGIN
                    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'logbook_authenticated') THEN
                        GRANT SELECT, INSERT, UPDATE ON shared.datasets TO logbook_authenticated;
                        GRANT SELECT, INSERT, UPDATE, DELETE ON shared.records TO logbook_authenticated;
                        GRANT USAGE, SELECT ON SEQUENCE shared.records_id_seq TO logbook_authenticated;
                    END IF;
                END $auth$;
                """)
                # RLS 策略唯一来源是 sql/ 迁移 (13 + 19); 此处只做一致性断言, 绝不重建
                has_acl = await conn.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
                    "WHERE n.nspname = 'shared' AND p.proname = 'acl_project_visible');"
                )
                policy_count = await conn.fetchval(
                    "SELECT count(*) FROM pg_policies WHERE schemaname = 'shared' AND tablename = 'records';"
                )
                self._rls_verified = bool(has_acl) and int(policy_count or 0) >= 4
                if has_acl and not self._rls_verified:
                    raise RuntimeError(
                        "shared.records 的 RLS 策略不完整: 策略唯一来源是 sql/ 迁移, "
                        "请执行 `logbook migrate up` (期望 p_records_select/insert/update/delete 四条)"
                    )
            self._datasets_and_records_schema_ensured = True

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

            existing_id = record.id
            existing_row = None
            if existing_id is None:
                if record.doc_no and str(record.doc_no).strip():
                    existing_row = await conn.fetchrow(
                        """
                        SELECT id, doc_no, payload, entity_name, amount, currency, event_date, status, batch_id, parent_id
                        FROM shared.records 
                        WHERE project_id = $1 AND dataset_code = $2 AND doc_no = $3 
                          AND parent_id IS NOT DISTINCT FROM $4
                        LIMIT 1;
                        """,
                        record.project_id, record.dataset_code, record.doc_no.strip(), record.parent_id
                    )
                    if existing_row:
                        existing_id = existing_row["id"]
            else:
                existing_row = await conn.fetchrow(
                    """
                    SELECT id, doc_no, payload, entity_name, amount, currency, event_date, status, batch_id, parent_id
                    FROM shared.records
                    WHERE id = $1 AND project_id = $2
                    LIMIT 1;
                    """,
                    existing_id, record.project_id
                )
                if not existing_row:
                    raise ValueError(f"指定更新的事实记录 ID [{existing_id}] 在项目 [{record.project_id}] 中不存在！")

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
                    from logbook.engine import fact_engine
                    await fact_engine.validate_payload_schema(record.dataset_code, final_payload)
                else:
                    final_status = record.status
                    final_amount = record.amount
                    final_currency = record.currency
                    final_ev_date = ev_date
                    final_payload = record.payload or {}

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
                        embedding = COALESCE($12::vector, shared.records.embedding),
                        updated_at = NOW()
                    WHERE id = $1 AND project_id = $13
                    RETURNING id, project_id, dataset_code, parent_id, batch_id,
                              doc_no, entity_name, amount, currency, event_date,
                              status, payload, created_at, updated_at;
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
                )
                if res:
                    d = dict(res)
                    if isinstance(d.get("payload"), str):
                        d["payload"] = json.loads(d["payload"])
                    return d

            # 新增插入分支
            if not record.doc_no or not str(record.doc_no).strip():
                raise ValueError("新增事实单据必须提供有效 doc_no 单据号！")

            final_doc_no = record.doc_no.strip()
            final_status = record.status or "recorded"
            final_amount = record.amount if record.amount is not None else Decimal("0.0000")
            final_currency = record.currency or "CNY"
            final_ev_date = ev_date or date.today()
            final_entity_name = record.entity_name.strip() if record.entity_name else None
            final_batch_id = record.batch_id.strip() if record.batch_id else None
            final_parent_id = record.parent_id
            final_payload = record.payload or {}

            if is_patch:
                from logbook.engine import fact_engine
                await fact_engine.validate_payload_schema(record.dataset_code, final_payload)

            insert_sql = """
                INSERT INTO shared.records (
                    project_id, dataset_code, parent_id, batch_id,
                    doc_no, entity_name, amount, currency, event_date,
                    status, payload, embedding, created_at, updated_at
                ) VALUES (
                    $1, $2, $3, $4,
                    $5, $6, $7, $8, $9,
                    $10, $11::jsonb, $12::vector, $13, $14
                )
                RETURNING id, project_id, dataset_code, parent_id, batch_id,
                          doc_no, entity_name, amount, currency, event_date,
                          status, payload, created_at, updated_at;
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
                record.created_at,
                record.updated_at,
            )
            d = dict(res)
            if isinstance(d.get("payload"), str):
                d["payload"] = json.loads(d["payload"])
            return d

    async def bulk_import_records(self, records: list[DataRecord]) -> int:
        """批量导入通用事实数据行 (事务内批处理)。返回成功入库条数。"""
        await self.ensure_datasets_and_records_schema()
        if not records:
            return 0
        insert_sql = """
            INSERT INTO shared.records (
                project_id, dataset_code, parent_id, batch_id,
                doc_no, entity_name, amount, currency, event_date,
                status, payload, embedding, created_at, updated_at
            ) VALUES (
                $1, $2, $3, $4,
                $5, $6, $7, $8, $9,
                $10, $11::jsonb, $12::vector, $13, $14
            );
        """
        count = 0
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                for code in list({r.dataset_code for r in records}):
                    await conn.execute("""
                        INSERT INTO shared.datasets (code, name, category, field_schema)
                        VALUES ($1, $1, 'custom', '[]'::jsonb)
                        ON CONFLICT (code) DO NOTHING;
                    """, code)
                for r in records:
                    ev_date = r.event_date
                    if isinstance(ev_date, str):
                        cleaned = ev_date.strip().replace("/", "-")
                        if len(cleaned) == 8 and cleaned.isdigit():
                            ev_date = date(int(cleaned[:4]), int(cleaned[4:6]), int(cleaned[6:8]))
                        else:
                            ev_date = date.fromisoformat(cleaned[:10])
                    vec_literal = f"[{','.join(str(x) for x in r.embedding)}]" if r.embedding else None
                    await conn.execute(
                        insert_sql,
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
                        r.created_at,
                        r.updated_at,
                    )
                    count += 1
        return count

    async def bulk_upsert_records(
        self,
        records: list[DataRecord] | str,
        records_alt: list[DataRecord] | None = None,
    ) -> dict:
        """批量写入或更新通用事实单据 (单事务批处理，支持同单号幂等更新)。返回统计字典。"""
        # 兼容 (records) 与历史 (project, records) 双形态调用防呆
        actual_records: list[DataRecord] = records_alt if isinstance(records, str) and records_alt is not None else records  # type: ignore
        await self.ensure_datasets_and_records_schema()
        if not actual_records:
            return {"inserted": 0, "updated": 0, "total": 0}

        inserted_cnt = 0
        updated_cnt = 0

        async with self._pool.acquire() as conn:
            async with conn.transaction():
                for code in list({r.dataset_code for r in actual_records}):
                    await conn.execute("""
                        INSERT INTO shared.datasets (code, name, category, field_schema)
                        VALUES ($1, $1, 'custom', '[]'::jsonb)
                        ON CONFLICT (code) DO NOTHING;
                    """, code)

                proj = actual_records[0].project_id
                dataset_codes = list({r.dataset_code for r in actual_records})
                doc_nos = [r.doc_no for r in actual_records]

                # OPT-32: 采用 (dataset_code, doc_no) 复合键匹配，支持同批次多数据集与杜绝跨数据集覆盖
                existing_rows = await conn.fetch(
                    """
                    SELECT id, dataset_code, doc_no FROM shared.records
                    WHERE project_id = $1 AND dataset_code = ANY($2) AND doc_no = ANY($3);
                    """,
                    proj, dataset_codes, doc_nos
                )
                existing_map = {(row["dataset_code"], row["doc_no"]): row["id"] for row in existing_rows}

                insert_sql = """
                    INSERT INTO shared.records (
                        project_id, dataset_code, parent_id, batch_id,
                        doc_no, entity_name, amount, currency, event_date,
                        status, payload, embedding, created_at, updated_at
                    ) VALUES (
                        $1, $2, $3, $4,
                        $5, $6, $7, $8, $9,
                        $10, $11::jsonb, $12::vector, $13, $14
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
                        embedding = COALESCE(EXCLUDED.embedding, shared.records.embedding),
                        updated_at = NOW()
                    RETURNING (xmax = 0) AS inserted;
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
                        embedding = COALESCE($10::vector, shared.records.embedding),
                        updated_at = NOW()
                    WHERE id = $1 AND project_id = $11;
                """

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
                    target_id = existing_map.get((r.dataset_code, r.doc_no))
                    if target_id is not None:
                        await conn.execute(
                            update_sql,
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
                            timeout=BULK_STATEMENT_TIMEOUT,
                        )
                        updated_cnt += 1
                    else:
                        res = await conn.fetchrow(
                            insert_sql,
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
                            r.created_at,
                            r.updated_at,
                            timeout=BULK_STATEMENT_TIMEOUT,
                        )
                        if res and res["inserted"]:
                            inserted_cnt += 1
                        else:
                            updated_cnt += 1

        return {"inserted": inserted_cnt, "updated": updated_cnt, "total": len(actual_records)}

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
            }.get(channel, HYBRID_FULLTEXT_WEIGHT)
            entry["rrf"] += weight / (HYBRID_RRF_K + rank)

        async with self._pool.acquire() as conn:
            # 文号精确通道: 命中即给满权重, 保证"财税〔2019〕13号"这类结构化查询稳定排首位
            if docno_variants:
                params = list(base_params)
                conditions = list(base_conditions)
                params.append(docno_variants)
                vis_idx = len(params)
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
                        OR EXISTS (
                            SELECT 1 FROM unnest(${vis_idx}::text[]) AS v(prefix)
                            WHERE starts_with(doc_no, v.prefix || '#')
                        )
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

        validity_aware = bool(dataset_code and dataset_code.strip().lower() in VALIDITY_AWARE_DATASETS)
        results: list[dict[str, Any]] = []
        max_rrf = max((e["rrf"] for e in fused.values()), default=0.0) or 1.0
        # 空格分隔的多关键词查询: 在已召回候选内按"命中词占比"微调排序。
        # 中文 simple 分词不切词, 全库子串扫描在这台 NAS 上要 2-4 秒 (128MB 缓存装不下),
        # 故不做二次全表扫描, 只对候选池 (<=100 行) 做覆盖度打分, 额外 I/O 为零。
        kw_tokens = keyword_tokens(query_text) if (query_text and wants_text) else []
        for entry in fused.values():
            payload = entry.get("payload") or {}
            factor = self._validity_factor(payload) if validity_aware else 1.0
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
            if min_score is not None and not ({"fulltext", "exact"} & set(entry["channels"])):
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


