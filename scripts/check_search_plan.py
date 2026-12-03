#!/usr/bin/env python3
"""检索计划基线检查 (0.9.0 单用户模式)。

断言三件事:
1. shared.records 的行级安全已关闭 (单用户前提);
2. 数据面不降权 (current_user 是登录属主, 不是 lb_u_*);
3. 数据量足够 (>= min_rows) 时, 全文检索必须命中 idx_records_tsv。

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
    failures: list[str] = []
    await db.connect()
    async with db._pool.acquire() as conn:
        rls_on = await conn.fetchval(
            "SELECT relrowsecurity FROM pg_class WHERE oid = 'shared.records'::regclass;"
        )
        rows = await conn.fetchval("SELECT count(*) FROM shared.records;")
        sample = await conn.fetchval("SELECT doc_no FROM shared.records LIMIT 1;")
        current_user = await conn.fetchval("SELECT current_user;")
        plan = ""
        if sample:
            plan = "\n".join(row[0] for row in await conn.fetch(EXPLAIN_SQL, sample))

    uses_gin = "idx_records_tsv" in plan
    print(
        f"rls={rls_on} current_user={current_user} records={rows} "
        f"gin_index={'yes' if uses_gin else 'no'}"
    )

    if rls_on:
        failures.append("shared.records 仍启用 RLS: 逐行可见性判定会挤掉 GIN 索引")
    data_role = db.data_role_name
    if data_role and current_user == data_role:
        failures.append(f"数据面仍降权到 {data_role}: 单用户模式不应 SET ROLE")

    if not sample:
        print("SKIP: shared.records 无数据, 跳过执行计划断言")
    elif rows >= min_rows and not uses_gin:
        failures.append(f"数据量 {rows} >= {min_rows} 但未命中 idx_records_tsv")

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
