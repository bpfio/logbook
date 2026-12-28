#!/usr/bin/env python3
"""768 维向量回填与重算脚本 (Backfill Re-embedding Script)

用途:
  在数据库完成 12_upgrade_768_and_enrich_research.sql 迁移后，
  批量为 shared.devlogs 与 shared.researches 中 embedding IS NULL 的存量数据
  重新生成高质量的 768 维向量并落库。

用法:
  .venv/bin/python scripts/reembed_768.py            # 执行真实重算回填
  .venv/bin/python scripts/reembed_768.py --dry-run  # 仅统计待重算行数
"""

import os
import sys
import asyncio
import argparse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import asyncpg
from logbook.vector import get_embeddings_batch, is_semantic_embedding
from logbook.observability import bind_request_id, configure_logging

DSN = os.getenv("DATABASE_URL")
if not DSN:
    DSN = (
        f"postgresql://{os.getenv('LOGBOOK_PG_USER', os.getenv('POSTGRES_USER', 'logbook'))}"
        f":{os.getenv('LOGBOOK_PG_PASSWORD', os.getenv('POSTGRES_PASSWORD', 'logbook_dev_secret'))}"
        f"@{os.getenv('LOGBOOK_PG_HOST', '127.0.0.1')}:{os.getenv('LOGBOOK_PG_PORT', '5432')}"
        f"/{os.getenv('LOGBOOK_PG_DB', os.getenv('POSTGRES_DB', 'logbook'))}"
    )


async def main() -> int:
    configure_logging()
    parser = argparse.ArgumentParser(description="768 维向量批量重算回填脚本")
    parser.add_argument("--dry-run", action="store_true", help="只读统计，不执行写入")
    parser.add_argument(
        "--concurrency",
        type=int,
        default=int(os.getenv("EMBEDDING_BATCH_CONCURRENCY", "4")),
    )
    args = parser.parse_args()

    conn = await asyncpg.connect(DSN, timeout=10)
    try:
        # 1. 扫描 shared.devlogs
        devlog_rows = await conn.fetch("""
            SELECT id, title, problem, root_cause, solution
            FROM shared.devlogs
            WHERE embedding IS NULL
            ORDER BY id ASC;
        """)

        # 2. 扫描 shared.researches
        research_rows = await conn.fetch("""
            SELECT id, title, doc_no, authority, objective, market_landscape, decision
            FROM shared.researches
            WHERE embedding IS NULL
            ORDER BY id ASC;
        """)

        print(f"[768 Backfill] 发现待重算 DevLogs: {len(devlog_rows)} 条, Researches: {len(research_rows)} 条")

        if args.dry_run:
            print("[768 Backfill] --dry-run 模式，未执行真实更新。")
            return 0

        # 执行 devlogs 回填
        dev_texts = [
            f"{r['title']} {r['problem']} {r['root_cause']} {r['solution']}"
            for r in devlog_rows
        ]
        with bind_request_id(prefix="reembed-devlog"):
            dev_results = await get_embeddings_batch(
                dev_texts,
                concurrency=max(1, args.concurrency),
                use_cache=False,
            )
        dev_params = [
            ("[" + ",".join(str(x) for x in result.embedding) + "]", row["id"])
            for row, result in zip(devlog_rows, dev_results, strict=True)
            if is_semantic_embedding(result)
        ]
        if dev_params:
            await conn.executemany(
                "UPDATE shared.devlogs SET embedding = $1::vector WHERE id = $2;",
                dev_params,
            )
        dev_success = len(dev_params)

        # 执行 researches 回填
        research_texts = [
            (
                f"{r['title']} {r['doc_no'] or ''} {r['authority'] or ''} "
                f"{r['objective']} {r['market_landscape']} {r['decision']}"
            )
            for r in research_rows
        ]
        with bind_request_id(prefix="reembed-research"):
            research_results = await get_embeddings_batch(
                research_texts,
                concurrency=max(1, args.concurrency),
                use_cache=False,
            )
        research_params = [
            ("[" + ",".join(str(x) for x in result.embedding) + "]", row["id"])
            for row, result in zip(research_rows, research_results, strict=True)
            if is_semantic_embedding(result)
        ]
        if research_params:
            await conn.executemany(
                "UPDATE shared.researches SET embedding = $1::vector WHERE id = $2;",
                research_params,
            )
        res_success = len(research_params)

        print(f"[768 Backfill] 完成: DevLogs 成功 {dev_success}/{len(devlog_rows)}, Researches 成功 {res_success}/{len(research_rows)}")
        return 0
    finally:
        await conn.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
