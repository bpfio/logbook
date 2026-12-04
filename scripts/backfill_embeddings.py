#!/usr/bin/env python3
"""补齐缺失的语义向量 (F-DATA-NOVEC)。

只处理 status <> 'cancelled' 且 embedding IS NULL 的记录:
逐条重建嵌入文本 -> 调用真实嵌入网关 -> UPDATE 时带 `embedding IS NULL` 守卫。
因此重复执行、并发执行都不会覆盖已有向量。

只写入 embedding 列, 不动 payload/正文与父法规数据, 不删除任何记录。

用法:
  DATABASE_URL=... python scripts/backfill_embeddings.py \
      --project taxbase --dataset tax_regulation [--dataset tax_regulation_article] \
      [--limit 50] [--dry-run]
退出码: 0 全部补齐 (或 dry-run 完成); 1 存在失败条目; 2 参数/环境错误。
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from logbook.db import db
from logbook.normalizer import extract_record_embed_text
from logbook.vector import get_embedding, is_semantic_embedding


async def _backfill(project: str, dataset: str, limit: int, dry_run: bool) -> tuple[int, int]:
    sql = """
        SELECT id, doc_no, entity_name, payload
        FROM shared.records
        WHERE project_id = $1
          AND dataset_code = $2
          AND status <> 'cancelled'
          AND embedding IS NULL
        ORDER BY id ASC
    """
    params: list[object] = [project, dataset]
    if limit > 0:
        sql += " LIMIT $3"
        params.append(limit)

    async with db._pool.acquire() as conn:
        rows = await conn.fetch(sql, *params)
        if not rows:
            print(f"[{dataset}] 无缺失向量")
            return 0, 0

        fixed = failed = 0
        for row in rows:
            text = extract_record_embed_text(dict(row))
            emb = await get_embedding(text)
            if not is_semantic_embedding(emb):
                failed += 1
                print(
                    f"[{dataset}] id={row['id']} doc_no={row['doc_no']} 嵌入失败:"
                    f" source={emb.source} reason={emb.reason}"
                )
                continue
            if dry_run:
                fixed += 1
                print(f"[{dataset}] id={row['id']} doc_no={row['doc_no']} 可补齐 (dry-run)")
                continue
            vec_literal = f"[{','.join(str(x) for x in emb.embedding)}]"
            updated = await conn.fetchval(
                "UPDATE shared.records SET embedding = $2::vector, updated_at = NOW() "
                "WHERE id = $1 AND embedding IS NULL RETURNING id;",
                row["id"],
                vec_literal,
            )
            if updated:
                fixed += 1
                print(
                    f"[{dataset}] id={row['id']} doc_no={row['doc_no']} 已写入"
                    f" {len(emb.embedding)} 维 ({emb.latency_ms}ms)"
                )
            else:
                print(f"[{dataset}] id={row['id']} 已被其他进程补齐, 跳过")
        return fixed, failed


async def main() -> int:
    parser = argparse.ArgumentParser(description="补齐缺失的语义向量")
    parser.add_argument("--project", required=True)
    parser.add_argument("--dataset", action="append", required=True)
    parser.add_argument("--limit", type=int, default=0, help="每个数据集最多处理条数 (0=不限)")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    await db.connect()
    total_fixed = total_failed = 0
    for dataset in args.dataset:
        fixed, failed = await _backfill(args.project, dataset, args.limit, args.dry_run)
        total_fixed += fixed
        total_failed += failed
    print(f"汇总: 补齐 {total_fixed} 条, 失败 {total_failed} 条")
    return 1 if total_failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
