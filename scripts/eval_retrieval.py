"""法规检索金标评测 (兼容入口, 逻辑已收敛到 logbook.evaluation)。

推荐直接用 CLI:
    logbook eval --dataset tax_regulation
    logbook eval --dataset tax_regulation_article --aggregate-parent

保留本脚本是为了兼容既有调用方式 (python -m scripts.eval_retrieval)。
"""

from __future__ import annotations

import argparse
import asyncio
import json

from logbook.db import db
from logbook.evaluation import run_eval


async def main() -> int:
    parser = argparse.ArgumentParser(description="金标检索评测（只读）")
    parser.add_argument("--project", default="taxbase")
    parser.add_argument("--dataset", default="tax_regulation")
    parser.add_argument("--golden", default="docs/golden_queries_taxbase.json")
    parser.add_argument("--candidates", type=int, default=50, help="聚合前的候选池大小")
    parser.add_argument("--top", "--limit", dest="top", type=int, default=5, help="展示位与指标截断")
    parser.add_argument("--min-score", type=float, default=None, help="检索期相似度门限")
    parser.add_argument("--threshold", type=float, default=0.4)
    parser.add_argument("--aggregate-parent", action="store_true", help="切片模式按 parent_doc_no 聚合")
    parser.add_argument("--report", default=None)
    args = parser.parse_args()

    await db.connect()
    try:
        summary = await run_eval(
            project=args.project,
            dataset=args.dataset,
            golden_path=args.golden,
            candidates=args.candidates,
            top=args.top,
            aggregate_parent=args.aggregate_parent,
            min_score=args.min_score,
            threshold=args.threshold,
        )
    finally:
        await db.close()

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, ensure_ascii=False, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
