"""切片批量向量化 (默认 dry-run，显式 --apply 才调用 API 并写库)

特性:
- 并发受控 (--concurrency)，单条失败重试 2 次；
- 断点续跑 (--checkpoint，默认记录 last_id/计数)；
- 只写 embedding 列，不触碰 payload / 父记录；
- 仅接受 spark_maas 真向量，降级结果一律丢弃并计入 failed。

用法:
    python -m scripts.embed_chunks --dry-run
    python -m scripts.embed_chunks --apply --concurrency 8 --limit 200
    python -m scripts.embed_chunks --apply --resume
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import time

# 批处理自带失败重试与 max-failures 熔断; 关闭 vector 层内部重试,
# 避免嵌套放大 (最坏 4×2 次 × 12s) 拖慢熔断响应
os.environ.setdefault("EMBEDDING_RETRY_ATTEMPTS", "1")

from logbook.db import db
from logbook.vector import get_embedding

try:  # 兼容 P1 部署前的旧镜像
    from logbook.vector import is_semantic_embedding
except ImportError:  # pragma: no cover
    def is_semantic_embedding(res):
        return bool(res and getattr(res, "source", "") == "spark_maas" and res.embedding)


def _embed_text(payload: dict) -> str:
    if isinstance(payload, str):
        payload = json.loads(payload)
    parts = [
        str(payload.get("law_title") or ""),
        str(payload.get("article_no") or ""),
        str(payload.get("text") or ""),
    ]
    return " ".join(p for p in parts if p).strip()[:2048]


def _backoff_delay(attempt: int, base: float = 1.0, cap: float = 30.0) -> float:
    """指数退避 + 抖动, 避免上游限流时同步重试形成尖峰。"""
    delay = min(cap, base * (2 ** attempt))
    return delay + random.uniform(0, delay * 0.3)


async def _embed_one(rec: dict, retries: int = 3) -> dict:
    text = _embed_text(rec["payload"])
    t0 = time.perf_counter()
    for attempt in range(retries + 1):
        res = await get_embedding(text, use_cache=False)
        if is_semantic_embedding(res):
            return {
                "id": rec["id"],
                "ok": True,
                "embedding": res.embedding,
                "latency_ms": int((time.perf_counter() - t0) * 1000),
            }
        if attempt < retries:
            await asyncio.sleep(_backoff_delay(attempt))
    return {
        "id": rec["id"],
        "ok": False,
        "reason": getattr(res, "reason", "unknown"),
        "latency_ms": int((time.perf_counter() - t0) * 1000),
    }


async def _fetch(project: str, dataset: str, after_id: int, limit: int | None, reembed: bool):
    async with db._pool.acquire() as conn:
        sql = """
            SELECT id, doc_no, payload
            FROM shared.records
            WHERE project_id = $1 AND dataset_code = $2 AND id > $3
        """
        params = [project, dataset, after_id]
        if not reembed:
            sql += " AND embedding IS NULL"
        sql += " ORDER BY id"
        if limit:
            sql += f" LIMIT {int(limit)}"
        return await conn.fetch(sql, *params)


async def _write(project: str, rows: list[dict]) -> int:
    if not rows:
        return 0
    async with db._pool.acquire() as conn:
        async with conn.transaction():
            for row in rows:
                vec = "[" + ",".join(str(x) for x in row["embedding"]) + "]"
                await conn.execute(
                    "UPDATE shared.records SET embedding = $1::vector, updated_at = NOW() "
                    "WHERE id = $2 AND project_id = $3;",
                    vec, row["id"], project,
                )
    return len(rows)


async def main() -> int:
    parser = argparse.ArgumentParser(description="切片批量向量化（默认 dry-run）")
    parser.add_argument("--project", default="taxbase")
    parser.add_argument("--dataset", default="tax_regulation_article")
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--after-id", type=int, default=0)
    parser.add_argument("--reembed", action="store_true", help="已存在向量的记录也重算")
    parser.add_argument("--checkpoint", default="/tmp/logbook_embed_ckpt.json")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--max-failures", type=int, default=50)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.dry_run:
        args.apply = False

    after_id = args.after_id
    done = failed = 0
    latencies: list[int] = []
    failure_reasons: dict[str, int] = {}
    failures: list[int] = []
    started = time.perf_counter()

    if args.resume and os.path.exists(args.checkpoint):
        with open(args.checkpoint, encoding="utf-8") as fh:
            ckpt = json.load(fh)
        after_id = int(ckpt.get("last_id", after_id))
        done = int(ckpt.get("done", 0))
        failed = int(ckpt.get("failed", 0))
        # 失败记录不会推进 embedding, 若只按 last_id 续跑会永久跳过它们。
        # 非重算模式依赖 "embedding IS NULL" 过滤, 因此从 0 重新扫描即可自然补跑失败项。
        if not args.reembed:
            after_id = 0
        print(
            f"[resume] after_id={after_id} done={done} failed={failed} "
            f"(失败项将从 NULL 向量记录中补跑)",
            flush=True,
        )

    await db.connect()
    remaining = args.limit
    while True:
        take = args.batch_size if remaining is None else min(args.batch_size, remaining)
        if take <= 0:
            break
        rows = await _fetch(args.project, args.dataset, after_id, take, args.reembed)
        if not rows:
            break
        if not args.apply:
            print(
                json.dumps(
                    {
                        "mode": "dry-run",
                        "batch": len(rows),
                        "first_id": rows[0]["id"],
                        "last_id": rows[-1]["id"],
                        "est_seconds_at_concurrency": round(len(rows) * 5 / max(1, args.concurrency), 1),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
            break

        sem = asyncio.Semaphore(args.concurrency)

        async def run(rec):
            async with sem:
                return await _embed_one(rec)

        results = await asyncio.gather(*(run(r) for r in rows))
        ok_rows = [r for r in results if r["ok"]]
        for r in results:
            latencies.append(r["latency_ms"])
            if not r["ok"]:
                failures.append(r["id"])
                failure_reasons[r["reason"]] = failure_reasons.get(r["reason"], 0) + 1
        done += await _write(args.project, ok_rows)
        failed += len(results) - len(ok_rows)
        after_id = rows[-1]["id"]
        remaining = None if remaining is None else remaining - len(rows)

        with open(args.checkpoint, "w", encoding="utf-8") as fh:
            json.dump({"last_id": after_id, "done": done, "failed": failed}, fh)

        elapsed = time.perf_counter() - started
        rate = done / elapsed if elapsed > 0 else 0
        print(
            json.dumps(
                {
                    "batch": len(rows),
                    "done": done,
                    "failed": failed,
                    "rate_per_sec": round(rate, 2),
                    "last_id": after_id,
                    "fail_reasons": failure_reasons,
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        if failed >= args.max_failures:
            print(f"[abort] failed={failed} >= max_failures={args.max_failures}", flush=True)
            break

    summary = {
        "mode": "apply" if args.apply else "dry-run",
        "dataset": args.dataset,
        "done": done,
        "failed": failed,
        "failure_ids_sample": failures[:20],
        "failure_reasons": failure_reasons,
        "avg_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else 0,
        "elapsed_sec": round(time.perf_counter() - started, 1),
        "checkpoint": args.checkpoint if args.apply else None,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    await db.close()
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
