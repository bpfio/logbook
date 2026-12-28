"""通用批量补向量任务 (默认 dry-run，显式 --apply 才调用 API 并写库)。

在线与离线入口共用文本提取、客户端复用、限流冷却、错误分类和熔断策略。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import tempfile
import time

from logbook.db import BULK_STATEMENT_TIMEOUT, db
from logbook.normalizer import embedding_text_hash, extract_record_embed_text
from logbook.observability import bind_request_id, configure_logging, log_event
from logbook.vector import get_embeddings_batch, is_semantic_embedding


logger = logging.getLogger(__name__)


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError:
        value = default
    return max(minimum, min(maximum, value))


def _resume_after_id(reembed: bool, saved_last_id: int) -> int:
    """非重算任务从空向量集合重新扫描，避免永久跳过失败记录。"""

    return saved_last_id if reembed else 0


def _has_batch_abort(results: list[object]) -> bool:
    return any(
        getattr(result, "attempts", 0) == 0
        and getattr(result, "reason", None)
        in {"batch_circuit_open", "batch_time_budget_exhausted"}
        for result in results
    )


async def _fetch(project: str, dataset: str, after_id: int, limit: int | None, reembed: bool):
    async with db._pool.acquire() as conn:
        sql = """
            SELECT id, doc_no, entity_name, payload
            FROM shared.records
            WHERE project_id = $1 AND dataset_code = $2 AND id > $3
        """
        params = [project, dataset, after_id]
        if not reembed:
            sql += " AND embedding IS NULL AND status <> 'cancelled'"
        sql += " ORDER BY id"
        if limit:
            sql += f" LIMIT {int(limit)}"
        return await conn.fetch(sql, *params)


async def _count_remaining(project: str, dataset: str, after_id: int, reembed: bool) -> int:
    async with db._pool.acquire() as conn:
        if reembed:
            return int(
                await conn.fetchval(
                    """
                    SELECT count(*)
                    FROM shared.records
                    WHERE project_id = $1 AND dataset_code = $2 AND id > $3
                      AND status <> 'cancelled';
                    """,
                    project,
                    dataset,
                    after_id,
                )
                or 0
            )
        return int(
            await conn.fetchval(
                """
                SELECT count(*)
                FROM shared.records
                WHERE project_id = $1 AND dataset_code = $2
                  AND embedding IS NULL AND status <> 'cancelled';
                """,
                project,
                dataset,
            )
            or 0
        )


async def _write(project: str, rows: list[dict]) -> int:
    if not rows:
        return 0
    async with db._pool.acquire() as conn:
        async with conn.transaction():
            params = [
                (
                    "[" + ",".join(str(x) for x in row["embedding"]) + "]",
                    row["id"],
                    project,
                    row.get("embedding_text_hash"),
                )
                for row in rows
            ]
            await conn.executemany(
                "UPDATE shared.records "
                "SET embedding = $1::vector, embedding_text_hash = $4, "
                "embedding_status = 'ready', updated_at = NOW() "
                "WHERE id = $2 AND project_id = $3;",
                params,
                timeout=BULK_STATEMENT_TIMEOUT,
            )
    return len(rows)


async def _mark_failed(project: str, ids: list[int]) -> None:
    if not ids:
        return
    async with db._pool.acquire() as conn:
        await conn.executemany(
            "UPDATE shared.records SET embedding_status = 'failed', updated_at = NOW() "
            "WHERE id = $1 AND project_id = $2 AND embedding IS NULL;",
            [(record_id, project) for record_id in ids],
            timeout=BULK_STATEMENT_TIMEOUT,
        )


def _write_checkpoint(path: str, last_id: int, done: int, failed: int) -> None:
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    temp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=directory,
            prefix=".logbook-embed-",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = handle.name
            json.dump(
                {"last_id": last_id, "done": done, "failed": failed},
                handle,
                ensure_ascii=False,
            )
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        temp_path = None
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)


async def main() -> int:
    parser = argparse.ArgumentParser(description="通用批量补向量任务（默认 dry-run）")
    parser.add_argument("--project", default="taxbase")
    parser.add_argument("--dataset", default="tax_regulation_article")
    parser.add_argument(
        "--concurrency",
        type=int,
        default=_env_int("EMBEDDING_BATCH_CONCURRENCY", 8, 1, 32),
    )
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--after-id", type=int, default=0)
    parser.add_argument("--reembed", action="store_true", help="已存在向量的记录也重算")
    parser.add_argument("--checkpoint", default="/tmp/logbook_embed_ckpt.json")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--max-failures", type=int, default=50)
    parser.add_argument("--max-consecutive-failures", type=int, default=None)
    parser.add_argument("--max-seconds", type=float, default=0.0)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    configure_logging()
    if args.dry_run:
        args.apply = False
    if args.concurrency < 1:
        parser.error("--concurrency 必须大于 0")
    if args.batch_size < 1:
        parser.error("--batch-size 必须大于 0")

    after_id = args.after_id
    done = failed = 0
    latencies: list[int] = []
    failure_reasons: dict[str, int] = {}
    failures: list[int] = []
    started = time.perf_counter()
    stop_reason = "complete"
    remaining_estimated: int | None = None
    max_batch_size = _env_int("LOGBOOK_EMBED_SCRIPT_MAX_BATCH_SIZE", 500, 1, 5000)
    effective_batch_size = min(args.batch_size, max_batch_size)

    if args.resume and os.path.exists(args.checkpoint):
        with open(args.checkpoint, encoding="utf-8") as fh:
            ckpt = json.load(fh)
        after_id = int(ckpt.get("last_id", after_id))
        done = int(ckpt.get("done", 0))
        failed = int(ckpt.get("failed", 0))
        # 失败记录不会推进 embedding, 若只按 last_id 续跑会永久跳过它们。
        # 非重算模式依赖 "embedding IS NULL" 过滤, 因此从 0 重新扫描即可自然补跑失败项。
        after_id = _resume_after_id(args.reembed, after_id)
        log_event(
            logger,
            logging.INFO,
            "embedding_task.resume",
            project=args.project,
            dataset=args.dataset,
            after_id=after_id,
            done=done,
            failed=failed,
        )

    await db.connect()
    remaining = args.limit
    while True:
        elapsed = time.perf_counter() - started
        remaining_budget: float | None = None
        if args.max_seconds > 0 and elapsed >= args.max_seconds:
            stop_reason = "time_budget"
            break
        if args.max_seconds > 0:
            remaining_budget = max(0.1, args.max_seconds - elapsed)
        take = effective_batch_size if remaining is None else min(effective_batch_size, remaining)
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

        batch_started = time.perf_counter()
        texts = [extract_record_embed_text(dict(row)) for row in rows]
        with bind_request_id(prefix="embed") as batch_request_id:
            results = await get_embeddings_batch(
                texts,
                concurrency=args.concurrency,
                max_consecutive_failures=args.max_consecutive_failures,
                max_seconds=remaining_budget,
                use_cache=False,
            )
        ok_rows: list[dict] = []
        failed_ids: list[int] = []
        batch_failed = 0
        batch_aborted = False
        for row, text, result in zip(rows, texts, results, strict=True):
            latencies.append(result.latency_ms)
            if is_semantic_embedding(result):
                ok_rows.append(
                    {
                        "id": row["id"],
                        "embedding": result.embedding,
                        "embedding_text_hash": embedding_text_hash(text),
                        "latency_ms": result.latency_ms,
                    }
                )
            else:
                batch_failed += 1
                failures.append(row["id"])
                if result.attempts > 0:
                    failed_ids.append(row["id"])
                reason = result.reason or "unknown"
                failure_reasons[reason] = failure_reasons.get(reason, 0) + 1
                if _has_batch_abort([result]):
                    batch_aborted = True
        done += await _write(args.project, ok_rows)
        await _mark_failed(args.project, failed_ids)
        failed += batch_failed
        after_id = rows[-1]["id"]
        remaining = None if remaining is None else remaining - len(rows)
        remaining_estimated = await _count_remaining(
            args.project,
            args.dataset,
            after_id,
            args.reembed,
        )

        _write_checkpoint(args.checkpoint, after_id, done, failed)

        elapsed = time.perf_counter() - started
        rate = done / elapsed if elapsed > 0 else 0
        batch_ms = round((time.perf_counter() - batch_started) * 1000, 3)
        log_event(
            logger,
            logging.INFO,
            "embedding_task.batch_complete",
            project=args.project,
            dataset=args.dataset,
            request_id=batch_request_id,
            batch=len(rows),
            first_id=rows[0]["id"],
            last_id=rows[-1]["id"],
            success=len(ok_rows),
            failed=batch_failed,
            done_total=done,
            failed_total=failed,
            concurrency=min(args.concurrency, len(rows)),
            rate_per_sec=round(rate, 3),
            duration_ms=batch_ms,
            checkpoint=args.checkpoint,
            remaining_estimated=remaining_estimated,
            failure_reasons=failure_reasons,
        )
        print(
            json.dumps(
                {
                    "batch": len(rows),
                    "done": done,
                    "failed": failed,
                    "rate_per_sec": round(rate, 2),
                    "last_id": after_id,
                    "fail_reasons": failure_reasons,
                    "duration_ms": batch_ms,
                    "checkpoint": args.checkpoint,
                    "remaining_estimated": remaining_estimated,
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        if batch_aborted:
            stop_reason = "embedding_aborted"
            log_event(
                logger,
                logging.WARNING,
                "embedding_task.abort",
                reason=stop_reason,
                failed=failed,
            )
            break
        if failed >= args.max_failures:
            stop_reason = "max_failures"
            log_event(
                logger,
                logging.WARNING,
                "embedding_task.abort",
                reason=stop_reason,
                failed=failed,
                max_failures=args.max_failures,
            )
            break

    summary = {
        "mode": "apply" if args.apply else "dry-run",
        "project": args.project,
        "dataset": args.dataset,
        "status": "complete" if stop_reason == "complete" and failed == 0 else "partial",
        "stop_reason": stop_reason,
        "done": done,
        "failed": failed,
        "failure_ids_sample": failures[:20],
        "failure_reasons": failure_reasons,
        "avg_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else 0,
        "elapsed_sec": round(time.perf_counter() - started, 1),
        "checkpoint": args.checkpoint if args.apply else None,
        "remaining_estimated": remaining_estimated,
    }
    log_event(
        logger,
        logging.INFO,
        "embedding_task.complete",
        project=args.project,
        dataset=args.dataset,
        status=summary["status"],
        stop_reason=stop_reason,
        done=done,
        failed=failed,
        elapsed_s=summary["elapsed_sec"],
        checkpoint=summary["checkpoint"],
        failure_reasons=failure_reasons,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    await db.close()
    return 0 if summary["status"] == "complete" else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
