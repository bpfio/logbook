"""法规检索金标评测 (只读)

用法:
    python -m scripts.eval_retrieval --dataset tax_regulation
    python -m scripts.eval_retrieval --dataset tax_regulation_article --aggregate-parent
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time

from logbook.db import db
from logbook.vector import get_embedding


def _as_dict(row) -> dict:
    return row.model_dump() if hasattr(row, "model_dump") else dict(row)


async def main() -> int:
    parser = argparse.ArgumentParser(description="金标检索评测（只读）")
    parser.add_argument("--project", default="taxbase")
    parser.add_argument("--dataset", default="tax_regulation")
    parser.add_argument("--golden", default="docs/golden_queries_taxbase.json")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--threshold", type=float, default=0.4)
    parser.add_argument("--aggregate-parent", action="store_true", help="切片模式按 parent_doc_no 聚合")
    parser.add_argument("--report", default=None)
    args = parser.parse_args()

    with open(args.golden, encoding="utf-8") as fh:
        golden = json.load(fh)

    await db.connect()
    details = []
    hits = 0
    mrr = 0.0
    sources: dict[str, int] = {}

    for item in golden:
        t0 = time.perf_counter()
        emb = await get_embedding(item["query"])
        sources[emb.source] = sources.get(emb.source, 0) + 1
        # 兼容旧版镜像：只用真实 spark_maas 向量，伪向量不参与语义召回
        qv = emb.embedding if (emb.embedding and getattr(emb, "source", "") == "spark_maas") else None
        rows, mode = await db.search_records(
            project_id=args.project,
            query_vector=qv,
            query_text=item["query"],
            dataset_code=args.dataset,
            limit=args.limit,
            offset=0,
            min_score=0.0,
            return_mode=True,
        )

        candidates: list[tuple[str, float | None]] = []
        for row in rows:
            d = _as_dict(row)
            payload = d.get("payload") or {}
            if isinstance(payload, str):
                payload = json.loads(payload)
            key = payload.get("parent_doc_no") if args.aggregate_parent else d.get("doc_no")
            key = key or d.get("doc_no")
            score = d.get("score")
            if args.aggregate_parent and any(k == key for k, _ in candidates):
                continue
            candidates.append((key, score))

        expected = item["expect_doc_no"]
        rank = next((i for i, (k, _) in enumerate(candidates) if k == expected), None)
        if rank is not None:
            hits += 1
            mrr += 1.0 / (rank + 1)

        above = [c for c in candidates if (c[1] or 0) >= args.threshold]
        rank_above = next((i for i, (k, _) in enumerate(above) if k == expected), None)

        details.append(
            {
                "id": item["id"],
                "query": item["query"],
                "expect": expected,
                "rank": None if rank is None else rank + 1,
                "rank_above_threshold": None if rank_above is None else rank_above + 1,
                "top": [{"doc_no": k, "score": s} for k, s in candidates[: args.limit]],
                "mode": mode,
                "embedding_source": emb.source,
                "latency_ms": int((time.perf_counter() - t0) * 1000),
            }
        )

    summary = {
        "dataset": args.dataset,
        "golden_size": len(golden),
        "recall_at_5": round(hits / len(golden), 4),
        "mrr_at_5": round(mrr / len(golden), 4),
        "embedding_sources": sources,
        "details": details,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, ensure_ascii=False, indent=2)
    await db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
