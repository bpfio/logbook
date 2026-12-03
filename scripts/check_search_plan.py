#!/usr/bin/env python3
"""检索计划基线检查 (0.8.9)。

断言三件事:
1. 可见性模式与数据库真实状态一致 (无挂组 = open);
2. 开放态下数据面不降权 (不 SET ROLE 到 lb_u_*, 否则 RLS 会挤掉 GIN 索引);
3. 数据量足够 (>= 5000 行) 时, 全文检索必须命中 idx_records_tsv。

用法: DATABASE_URL=... python scripts/check_search_plan.py [--min-rows 5000]
退出码: 0 通过, 1 违反基线。
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

from logbook.db import db

EXPLAIN_SQL = """
EXPLAIN (COSTS OFF)
SELECT id FROM shared.records
WHERE tsv_content @@ plainto_tsquery('simple', $1)
LIMIT 20
"""


async def _run(min_rows: int) -> int:
    mode = await db.refresh_acl_mode()
    spool = await db._acquire_system()
    async with spool.acquire() as conn:
        grouped = await conn.fetchval("SELECT count(*) FROM shared.project_groups;")
        rows = await conn.fetchval("SELECT count(*) FROM shared.records;")
        sample = await conn.fetchval("SELECT doc_no FROM shared.records LIMIT 1;")

    expected = "restricted" if grouped else "open"
    print(f"acl_mode={mode} expected={expected} project_groups={grouped} records={rows}")
    failures: list[str] = []
    if mode != expected:
        failures.append(f"可见性模式与库状态不一致: {mode} != {expected}")

    if not sample:
        print("SKIP: shared.records 无数据, 跳过执行计划断言")
        return 1 if failures else 0

    await db.connect()
    async with db._pool.acquire() as conn:
        current_user = await conn.fetchval("SELECT current_user;")
        plan = "\n".join(row[0] for row in await conn.fetch(EXPLAIN_SQL, sample))
    uses_gin = "idx_records_tsv" in plan
    print(f"current_user={current_user} gin_index={'yes' if uses_gin else 'no'}")

    if mode == "open":
        data_role = db.data_role_name
        if data_role and current_user == data_role:
            failures.append(f"开放态仍降权到 {data_role}: RLS 会把全文检索挤离 GIN 索引")
        if rows >= min_rows and not uses_gin:
            failures.append(f"数据量 {rows} >= {min_rows} 但未命中 idx_records_tsv")
    else:
        print("INFO: 受限态 (存在项目挂组), 索引断言不适用")

    for f in failures:
        print(f"FAIL: {f}")
    print("PASS: 检索计划基线满足" if not failures else "FAILED")
    return 0 if not failures else 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-rows", type=int, default=5000)
    args = parser.parse_args()
    if not os.getenv("DATABASE_URL"):
        print("ERROR: DATABASE_URL 未设置", file=sys.stderr)
        return 2
    try:
        return asyncio.run(_run(args.min_rows))
    finally:
        try:
            asyncio.run(db.close())
        except Exception:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
