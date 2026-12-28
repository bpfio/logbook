#!/usr/bin/env python3
"""隔离数据库批量写入基准，不调用向量 API。

示例:
  DATABASE_URL=postgresql://... python scripts/benchmark_bulk_write.py \
      --sizes 50,100,500 --vectors
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
import uuid

from logbook.db import db
from logbook.models import DataRecord


def _records(
    project: str,
    dataset: str,
    count: int,
    *,
    revision: int,
    vectors: bool,
    vector_value: float = 0.01,
) -> list[DataRecord]:
    vector = [vector_value] * 768 if vectors else None
    return [
        DataRecord(
            project_id=project,
            dataset_code=dataset,
            doc_no=f"BENCH-{index:05d}",
            payload={"text": f"benchmark record {index} revision {revision}"},
            embedding=vector,
        )
        for index in range(count)
    ]


async def _run_one(
    project: str,
    size: int,
    scenario: str,
    vectors: bool,
) -> dict:
    tag = uuid.uuid4().hex[:10]
    dataset = f"bulk_bench_{scenario}_{size}_{tag}"
    effective_vectors = vectors or scenario == "vector_only"

    if scenario == "insert":
        records = _records(
            project, dataset, size, revision=1, vectors=effective_vectors
        )
    else:
        await db.bulk_upsert_records(
            _records(
                project, dataset, size, revision=1, vectors=effective_vectors
            )
        )
        records = _records(
            project,
            dataset,
            size,
            revision=2 if scenario == "update" else 1,
            vectors=effective_vectors,
            vector_value=0.02 if scenario == "vector_only" else 0.01,
        )

    started = time.perf_counter()
    result = await db.bulk_upsert_records(records)
    duration_ms = round((time.perf_counter() - started) * 1000, 3)
    return {
        "scenario": scenario,
        "rows": size,
        "vectors": effective_vectors,
        "duration_ms": duration_ms,
        "rows_per_sec": round(size / (duration_ms / 1000), 2) if duration_ms else 0,
        "inserted": result.get("inserted", 0),
        "updated": result.get("updated", 0),
        "skipped": result.get("skipped", 0),
        "database_stage_timings": result.get("stage_timings", {}),
    }


async def main() -> int:
    parser = argparse.ArgumentParser(description="批量写入隔离数据库基准")
    parser.add_argument("--project", default="benchmark_bulk")
    parser.add_argument("--sizes", default="50,100,500")
    parser.add_argument("--scenarios", default="insert,update,skip,vector_only")
    parser.add_argument("--vectors", action="store_true")
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()

    sizes = [int(value) for value in args.sizes.split(",") if value.strip()]
    scenarios = [value.strip() for value in args.scenarios.split(",") if value.strip()]
    invalid = sorted(set(scenarios) - {"insert", "update", "skip", "vector_only"})
    if invalid:
        parser.error(f"未知场景: {', '.join(invalid)}")
    if not sizes or any(size < 1 for size in sizes):
        parser.error("--sizes 必须是正整数列表")
    if args.repeat < 1:
        parser.error("--repeat 必须大于 0")

    os.environ.setdefault("LOGBOOK_LOG_LEVEL", "WARNING")
    await db.connect()
    results: list[dict] = []
    try:
        for size in sizes:
            for scenario in scenarios:
                for repeat_index in range(args.repeat):
                    item = await _run_one(args.project, size, scenario, args.vectors)
                    item["repeat"] = repeat_index + 1
                    results.append(item)
    finally:
        await db.close()

    print(json.dumps({"results": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
