#!/usr/bin/env python3
"""检索计划基线检查 (0.9.0 单用户模式)。

断言六件事:
1. shared.records 的行级安全已关闭 (单用户前提);
2. 数据面不降权 (current_user 是登录属主, 不是 lb_u_*);
3. 数据量足够 (>= min_rows)——不足直接失败, 不允许用 SKIP 伪装通过;
4. 与 db.search_records 全文通道同形的查询必须命中 idx_records_tsv 且确有命中;
5. 文号前缀查询 (doc_no LIKE '父单号#%') 必须命中 idx_records_doc_pattern;
6. 中文多关键词查询 (pg_trgm 表达式 ILIKE) 必须命中 idx_records_text_trgm——
   simple 分词不切中文, 这条索引是多关键词检索唯一的字面通道。

历史坑位 (DEV-2026-12-04-04): 旧探针用 `doc_no` 当查询词, simple 分词把
PLANPROBE-1 拆成 'planprobe' & '-1', 规划器改走 Seq Scan; 同时空库直接 SKIP,
于是正常门禁里这条断言从未真正执行。

--seed 仅供隔离测试库: 表内已有 >= 1000 行时拒绝播种, 防止在生产库写入探针数据。
播种数据在检查结束后清理。不加 --seed 时为只读模式: 从真实记录里挑一个短词元
(命中数 1..200), 用真实检索同形的 SQL 看计划, 因此生产库也能直接跑。

用法:
  DATABASE_URL=... python scripts/check_search_plan.py [--min-rows 5000] [--seed]
退出码: 0 通过, 1 违反基线, 2 参数/环境错误。
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from typing import Any

from logbook.db import db

PROBE_PROJECT = "search_plan_probe"
PROBE_DATASET = "tax_regulation_article"
PROBE_TERM = "契税"
# 按生产量级播种: 生产 shared.records 约 16,330 行; 小于约 1 万行时规划器会认为
# 顺序扫描更便宜, 门禁就测不到生产形态下的选择, 变成另一种"虚绿"。
SEED_ROWS = 20000
SEED_SAFE_MAX_EXISTING = 1000

# 与 db._search_fused 的全文通道同形: 同样的过滤、同样的排序、同样的 LIMIT 量级。
FULLTEXT_PLAN_SQL = """
EXPLAIN (ANALYZE, COSTS OFF)
SELECT id, project_id, dataset_code, doc_no, entity_name, event_date, status, payload,
       ts_rank_cd(tsv_content, plainto_tsquery('simple', $1)) AS score
FROM shared.records
WHERE project_id = $2
  AND dataset_code = $3
  AND status <> 'cancelled'
  AND tsv_content @@ plainto_tsquery('simple', $1)
ORDER BY score DESC, event_date DESC, id DESC
LIMIT 50
"""

COUNT_MATCHED_SQL = """
SELECT count(*) FROM shared.records
WHERE project_id = $1
  AND dataset_code = $2
  AND status <> 'cancelled'
  AND tsv_content @@ plainto_tsquery('simple', $3)
"""

# 文号前缀: 与 db._search_fused 的精确通道同形 (常量 LIKE 模式)。
DOCNO_PLAN_SQL = """
EXPLAIN (ANALYZE, COSTS OFF)
SELECT id, doc_no FROM shared.records
WHERE project_id = $1
  AND status <> 'cancelled'
  AND doc_no LIKE $2
ORDER BY length(doc_no) ASC, id ASC
LIMIT 50
"""

# 只读模式的候选词元: 按主键取少量真实记录 (确定性且不排序全表), 展开其 tsv 词元。
PROBE_TARGET_SQL = """
SELECT project_id, dataset_code, tsvector_to_array(tsv_content) AS lexemes
FROM shared.records
WHERE tsv_content IS NOT NULL
  AND status <> 'cancelled'
ORDER BY id
LIMIT 40
"""

# 只读模式的文号前缀来源: 优先带 '#' 的切片号, 否则取任意单号的前 8 位。
DOCNO_TARGET_SQL = """
SELECT project_id, doc_no FROM shared.records
WHERE status <> 'cancelled' AND doc_no LIKE '%#%'
ORDER BY id LIMIT 1
"""
DOCNO_FALLBACK_SQL = """
SELECT project_id, doc_no FROM shared.records
WHERE status <> 'cancelled' AND doc_no IS NOT NULL
ORDER BY id LIMIT 1
"""
DOCNO_SEED_PREFIX = "PLANDOC#"

# 中文多关键词: 与 db._search_fused 的 trgm 通道同形 (同一表达式, 同一 AND 形态)。
# 表达式必须与 sql/24_trgm_keyword_index.sql 逐字一致, 否则规划器认不出索引。
TRGM_PLAN_SQL = """
EXPLAIN (ANALYZE, COSTS OFF)
SELECT id FROM shared.records
WHERE project_id = $1
  AND status <> 'cancelled'
  AND (coalesce(payload->>'text', '') || ' ' || coalesce(payload->>'body', '')) ILIKE $2
  AND (coalesce(payload->>'text', '') || ' ' || coalesce(payload->>'body', '')) ILIKE $3
ORDER BY event_date DESC, id DESC
LIMIT 50
"""

# 只读模式的 trgm 探针来源: 取正文足够长的真实记录, 从中切两个中文词当探针
TRGM_TARGET_SQL = """
SELECT project_id, payload->>'text' AS body, payload->>'body' AS body2
FROM shared.records
WHERE status <> 'cancelled'
  AND length(coalesce(payload->>'text', '') || coalesce(payload->>'body', '')) >= 60
ORDER BY id
LIMIT 20
"""
TRGM_SEED_TERMS = ("计税依据", "成交价格")

MAX_PROBE_MATCH = 200  # 探针词元命中行数上限: 太多会让规划器认为索引不划算
MAX_PROBE_CANDIDATES = 20


def evaluate(
    *,
    plan: str,
    docno_plan: str,
    trgm_plan: str = "",
    total_rows: int,
    min_rows: int,
    rls_on: bool,
    current_user: str,
    matched: int,
) -> list[str]:
    """判定检索计划基线, 返回失败原因列表 (空列表 = 通过)。

    纯函数: 不连接数据库, 便于单测锁定"数据不足/零命中不得静默通过"的契约。
    """
    failures: list[str] = []
    if rls_on:
        failures.append("shared.records 仍启用 RLS: 逐行可见性判定会挤掉 GIN 索引")
    if str(current_user).startswith("lb_u_"):
        failures.append(f"数据面仍降权到 {current_user}: 单用户模式不应 SET ROLE")
    if total_rows < min_rows:
        failures.append(
            f"数据量 {total_rows} < {min_rows}: 无法验证索引基线 (不再以 SKIP 通过, "
            f"隔离库请加 --seed)"
        )
    if matched <= 0:
        failures.append("探针查询零命中: 无法验证索引 (检查探针数据与查询词)")
    elif "idx_records_tsv" not in plan:
        failures.append(f"数据量 {total_rows} >= {min_rows} 但未命中 idx_records_tsv")
    if "idx_records_doc_pattern" not in docno_plan:
        failures.append("文号前缀查询未命中 idx_records_doc_pattern (前缀会退化为全表扫描)")
    if "idx_records_text_trgm" not in trgm_plan:
        failures.append(
            "中文多关键词查询未命中 idx_records_text_trgm"
            " (simple 分词不切中文, 退回全表子串扫描在生产实测 5.8s)"
        )
    return failures


async def _seed(conn: Any, rows: int) -> None:
    await conn.execute(
        "INSERT INTO shared.datasets(code, name, category) VALUES ($1, '条款级', 'legal') "
        "ON CONFLICT DO NOTHING",
        PROBE_DATASET,
    )
    await conn.execute(
        "INSERT INTO shared.projects(slug, title, schema_name) VALUES ($1, '计划探针', $1) "
        "ON CONFLICT DO NOTHING",
        PROBE_PROJECT,
    )
    await conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{PROBE_PROJECT}"')
    await conn.execute(
        """
        INSERT INTO shared.records
            (project_id, dataset_code, doc_no, entity_name, event_date, payload)
        SELECT $1, $2, 'PLANPROBE-' || g, '计划探针',
               DATE '2018-01-01' + (g % 900),
               jsonb_build_object(
                   'text',
                   (CASE WHEN g % 2000 = 0 THEN '契税 计税依据 成交价格'
                         ELSE '增值税 企业所得税 征管口径' END)
                   || ' ' || g || repeat(' 征管口径说明文字', 12)
               )
        FROM generate_series(1, $3::int) AS g
        """,
        PROBE_PROJECT,
        PROBE_DATASET,
        rows,
    )
    # 切片号形态 (父单号#A001): 用于验证文号前缀索引
    await conn.execute(
        """
        INSERT INTO shared.records
            (project_id, dataset_code, doc_no, entity_name, event_date, payload)
        SELECT $1, $2, 'PLANDOC#A' || lpad(g::text, 3, '0'), '计划探针',
               DATE '2018-01-01', jsonb_build_object('text', '文号前缀探针')
        FROM generate_series(1, 5) AS g
        """,
        PROBE_PROJECT,
        PROBE_DATASET,
    )
    await conn.execute("ANALYZE shared.records")


async def _cleanup(conn: Any) -> None:
    await conn.execute("DELETE FROM shared.records WHERE project_id = $1", PROBE_PROJECT)
    await conn.execute("DELETE FROM shared.projects WHERE slug = $1", PROBE_PROJECT)
    await conn.execute(f'DROP SCHEMA IF EXISTS "{PROBE_PROJECT}" CASCADE')
    await conn.execute("ANALYZE shared.records")


def _is_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def _cjk_windows(text: str, size: int = 4, limit: int = 2) -> list[str]:
    """从正文里切若干"纯中文定长片段", 保证探针词一定存在于库内。"""
    windows: list[str] = []
    for start in range(max(0, len(text) - size + 1)):
        window = text[start : start + size]
        if len(window) < size:
            break
        if not all("\u4e00" <= ch <= "\u9fff" for ch in window):
            continue
        if window in windows:
            continue
        windows.append(window)
        if len(windows) >= limit:
            break
    return windows


async def _trgm_target(conn: Any) -> tuple[str, tuple[str, str]] | None:
    """只读模式的 trgm 探针: 从真实正文切两个中文词, 命中数必然 >= 1。"""
    rows = await conn.fetch(TRGM_TARGET_SQL)
    for row in rows:
        body = (row["body"] or "") + (row["body2"] or "")
        windows = _cjk_windows(body)
        if len(windows) == 2:
            return row["project_id"], (windows[0], windows[1])
    return None


async def _readonly_target(conn: Any) -> tuple[str, str, str, int] | None:
    """挑一个短词元作探针: 优先中文、长度 2..12、命中行数 1..200。

    不能拿整行 tsv 当查询词: 上千字符的多词 AND 会让规划器改走 Seq Scan,
    在生产上会误报"索引未命中"(实测 1,961 字符探针即如此)。
    """
    rows = await conn.fetch(PROBE_TARGET_SQL)
    candidates: list[tuple[str, str, str]] = []
    seen: set[str] = set()
    for row in rows:
        for lexeme in row["lexemes"] or []:
            # 只要纯词元 (CJK/字母/数字): 形如 "-1" 的符号词元会被 plainto_tsquery
            # 当成独立 lexeme, 规划器在 2 万行实测选 Seq Scan, 属于无效探针。
            if not (2 <= len(lexeme) <= 12) or not lexeme.isalnum() or lexeme in seen:
                continue
            seen.add(lexeme)
            candidates.append((row["project_id"], row["dataset_code"], lexeme))
    if not candidates:
        return None
    candidates.sort(key=lambda c: (0 if _is_cjk(c[2]) else 1, len(c[2])))
    fallback: tuple[str, str, str, int] | None = None
    for project_id, dataset_code, term in candidates[:MAX_PROBE_CANDIDATES]:
        matched = int(await conn.fetchval(COUNT_MATCHED_SQL, project_id, dataset_code, term) or 0)
        if 1 <= matched <= MAX_PROBE_MATCH:
            return project_id, dataset_code, term, matched
        if matched > 0 and fallback is None:
            fallback = (project_id, dataset_code, term, matched)
    return fallback


async def _docno_target(conn: Any) -> tuple[str, str] | None:
    """只读模式的文号前缀探针: 优先真实切片号, 否则取单号前 8 位。"""
    row = await conn.fetchrow(DOCNO_TARGET_SQL)
    if row:
        return row["project_id"], row["doc_no"].split("#", 1)[0] + "#%"
    row = await conn.fetchrow(DOCNO_FALLBACK_SQL)
    if not row:
        return None
    prefix = (row["doc_no"] or "")[:8]
    if len(prefix) < 2:
        return None
    return row["project_id"], prefix + "%"


async def _run(min_rows: int, seed: bool) -> int:
    seed_rows = SEED_ROWS
    seeded = False
    await db.connect()
    try:
        async with db._pool.acquire() as conn:
            rls_on = await conn.fetchval(
                "SELECT relrowsecurity FROM pg_class WHERE oid = 'shared.records'::regclass;"
            )
            current_user = await conn.fetchval("SELECT current_user;")
            existing = int(await conn.fetchval("SELECT count(*) FROM shared.records;") or 0)

            if seed:
                if existing >= SEED_SAFE_MAX_EXISTING:
                    print(
                        f"ERROR: 表内已有 {existing} 行, 拒绝播种探针数据 "
                        f"(阈值 {SEED_SAFE_MAX_EXISTING}); --seed 仅用于隔离测试库",
                        file=sys.stderr,
                    )
                    return 2
                await _seed(conn, seed_rows)
                seeded = True

            total_rows = int(await conn.fetchval("SELECT count(*) FROM shared.records;") or 0)
            if seeded:
                probe_project, probe_dataset, probe_term = PROBE_PROJECT, PROBE_DATASET, PROBE_TERM
                docno_target: tuple[str, str] | None = (PROBE_PROJECT, DOCNO_SEED_PREFIX + "%")
            else:
                target = await _readonly_target(conn)
                if target is None:
                    print(
                        f"FAIL: shared.records 无可用探针记录 (总行数 {total_rows}, "
                        f"要求 >= {min_rows}, 且 tsv 非空); 隔离库请加 --seed",
                        file=sys.stderr,
                    )
                    return 1
                probe_project, probe_dataset, probe_term, matched = target
                docno_target = await _docno_target(conn)
            if seeded:
                matched = int(
                    await conn.fetchval(
                        COUNT_MATCHED_SQL, probe_project, probe_dataset, probe_term
                    )
                    or 0
                )
            plan = "\n".join(
                row[0]
                for row in await conn.fetch(
                    FULLTEXT_PLAN_SQL, probe_term, probe_project, probe_dataset
                )
            )
            docno_plan = ""
            if docno_target:
                docno_plan = "\n".join(
                    row[0]
                    for row in await conn.fetch(DOCNO_PLAN_SQL, docno_target[0], docno_target[1])
                )
            trgm_plan = ""
            trgm_project = PROBE_PROJECT if seeded else ""
            trgm_terms: tuple[str, str] | None = TRGM_SEED_TERMS if seeded else None
            if not seeded:
                trgm_probe = await _trgm_target(conn)
                if trgm_probe:
                    trgm_project, trgm_terms = trgm_probe
            if trgm_terms:
                trgm_plan = "\n".join(
                    row[0]
                    for row in await conn.fetch(
                        TRGM_PLAN_SQL,
                        trgm_project,
                        f"%{trgm_terms[0]}%",
                        f"%{trgm_terms[1]}%",
                    )
                )
    finally:
        if seeded:
            try:
                async with db._pool.acquire() as conn:
                    await _cleanup(conn)
            except Exception as exc:  # noqa: BLE001 - 清理失败必须显式暴露
                print(f"WARN: 探针数据清理失败: {exc}", file=sys.stderr)
        await db.close()

    uses_gin = "idx_records_tsv" in plan
    uses_docno_index = "idx_records_doc_pattern" in docno_plan
    uses_trgm = "idx_records_text_trgm" in trgm_plan
    print(
        f"rls={rls_on} current_user={current_user} records={total_rows} "
        f"seeded={seed_rows if seeded else 0} probe={probe_project} "
        f"term_len={len(probe_term)} matched={matched} "
        f"gin_index={'yes' if uses_gin else 'no'} "
        f"docno_index={'yes' if uses_docno_index else 'no'} "
        f"trgm_index={'yes' if uses_trgm else 'no'}"
    )

    failures = evaluate(
        plan=plan,
        docno_plan=docno_plan,
        trgm_plan=trgm_plan,
        total_rows=total_rows,
        min_rows=min_rows,
        rls_on=bool(rls_on),
        current_user=str(current_user),
        matched=matched,
    )
    for f in failures:
        print(f"FAIL: {f}")
    print("PASS: 检索计划基线满足" if not failures else "FAILED")
    return 0 if not failures else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-rows", type=int, default=5000)
    parser.add_argument(
        "--seed",
        action="store_true",
        help="在隔离测试库播种确定性探针数据 (表内 >= 1000 行时拒绝执行)",
    )
    args = parser.parse_args()
    if not os.getenv("DATABASE_URL"):
        print("ERROR: DATABASE_URL 未设置", file=sys.stderr)
        return 2
    try:
        return asyncio.run(_run(args.min_rows, args.seed))
    finally:
        try:
            asyncio.run(db.close())
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
