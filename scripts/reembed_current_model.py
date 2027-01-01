#!/usr/bin/env python3
"""按当前 embedding 配置重算已有向量，并补齐指定数据集。

本脚本在同一请求里提交多条文本，适合全库模型切换后的批量重嵌。它仍使用
logbook 的环境变量、文本提取与向量哈希规则；只有成功收到真实 embedding 响应
才更新数据库。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import random
import time
from pathlib import Path
from typing import Any

import asyncpg
import httpx

from logbook.normalizer import embedding_text_hash, extract_record_embed_text


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        return max(minimum, min(maximum, int(os.getenv(name, str(default)))))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


async def request_batch(
    client: httpx.AsyncClient,
    url: str,
    key: str,
    model: str,
    dimension: int,
    texts: list[str],
) -> list[list[float]]:
    payload = {"model": model, "input": texts, "dimensions": dimension}
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    attempts = _env_int("EMBEDDING_RETRY_ATTEMPTS", 5, 1, 20)
    last_error = ""
    for attempt in range(attempts):
        try:
            response = await client.post(url, headers=headers, json=payload)
            if response.status_code == 200:
                items = response.json().get("data", [])
                items = sorted(items, key=lambda item: item.get("index", 0))
                if len(items) != len(texts):
                    raise RuntimeError(
                        f"embedding count mismatch: requested={len(texts)} "
                        f"received={len(items)}"
                    )
                vectors: list[list[float]] = []
                for item in items:
                    vector = [float(x) for x in item.get("embedding", [])[:dimension]]
                    if len(vector) != dimension:
                        raise RuntimeError(
                            f"embedding dimension mismatch: requested={dimension} "
                            f"received={len(vector)}"
                        )
                    norm = math.sqrt(sum(x * x for x in vector))
                    if norm <= 0:
                        raise RuntimeError("embedding returned a zero vector")
                    vectors.append([round(x / norm, 6) for x in vector])
                return vectors
            last_error = f"http_{response.status_code}"
            if response.status_code == 400 and len(texts) > 1:
                midpoint = len(texts) // 2
                left = await request_batch(
                    client, url, key, model, dimension, texts[:midpoint]
                )
                right = await request_batch(
                    client, url, key, model, dimension, texts[midpoint:]
                )
                return left + right
            if response.status_code not in {429, 500, 502, 503, 504}:
                break
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_error = type(exc).__name__
        if attempt + 1 < attempts:
            retry_after = 0.0
            if "response" in locals():
                try:
                    retry_after = float(response.headers.get("retry-after", "0"))
                except ValueError:
                    retry_after = 0.0
            delay = retry_after or min(20.0, 0.8 * (2**attempt))
            await asyncio.sleep(delay + random.random() * 0.2)
    raise RuntimeError(
        f"embedding batch failed after {attempts} attempts ({last_error})"
    )


def make_groups(
    pending: list[tuple[int, str, str]],
    max_items: int,
    max_chars: int,
) -> list[list[tuple[int, str, str]]]:
    groups: list[list[tuple[int, str, str]]] = []
    current: list[tuple[int, str, str]] = []
    chars = 0
    for item in pending:
        size = len(item[2])
        if current and (len(current) >= max_items or chars + size > max_chars):
            groups.append(current)
            current, chars = [], 0
        current.append(item)
        chars += size
    if current:
        groups.append(current)
    return groups


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default="novel_craft")
    parser.add_argument("--dataset", default="gushiwen_corpus")
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL", ""))
    parser.add_argument("--checkpoint", default="/app/data/reembed_current_model_ckpt.json")
    parser.add_argument("--page-size", type=int, default=1000)
    parser.add_argument("--http-batch-size", type=int, default=10)
    parser.add_argument("--http-batch-max-chars", type=int, default=6000)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()

    url = os.getenv("EMBEDDING_API_URL", "").strip()
    key = os.getenv("EMBEDDING_API_KEY", "").strip()
    model = os.getenv("EMBEDDING_MODEL_NAME", "").strip()
    dimension = _env_int("EMBEDDING_DIM", 768, 1, 4096)
    if not (url and key and model and args.database_url):
        raise SystemExit("DATABASE_URL, EMBEDDING_API_URL, EMBEDDING_API_KEY and EMBEDDING_MODEL_NAME are required")

    checkpoint_path = Path(args.checkpoint)
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    last_id = 0
    done = 0
    failed = 0
    if checkpoint_path.exists():
        state = json.loads(checkpoint_path.read_text(encoding="utf-8"))
        last_id = int(state.get("last_id", 0))
        done = int(state.get("done", 0))
        failed = int(state.get("failed", 0))

    connection = await asyncpg.connect(args.database_url)
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(
                _env_float("EMBEDDING_TIMEOUT", 60),
                connect=_env_float("EMBEDDING_CONNECT_TIMEOUT", 10),
            )
        ) as client:
            while args.limit is None or done < args.limit:
                remaining = args.limit - done if args.limit is not None else args.page_size
                take = min(args.page_size, remaining)
                rows = await connection.fetch(
                    """
                    SELECT id, doc_no, entity_name, payload, embedding_text_hash,
                           embedding IS NOT NULL AS has_embedding
                    FROM shared.records
                    WHERE id > $1
                      AND status <> 'cancelled'
                      AND (
                        embedding IS NOT NULL
                        OR (project_id = $2 AND dataset_code = $3)
                      )
                    ORDER BY id
                    LIMIT $4
                    """,
                    last_id,
                    args.project,
                    args.dataset,
                    take,
                )
                if not rows:
                    break

                pending: list[tuple[int, str, str]] = []
                row_hashes: dict[int, str] = {}
                for row in rows:
                    payload = row["payload"]
                    if isinstance(payload, str):
                        payload = json.loads(payload)
                    text = extract_record_embed_text(
                        {
                            "doc_no": row["doc_no"],
                            "entity_name": row["entity_name"],
                            "payload": payload,
                        }
                    )
                    if not text:
                        continue
                    expected_hash = embedding_text_hash(text)
                    if expected_hash is None:
                        continue
                    if row["has_embedding"] and row["embedding_text_hash"] == expected_hash:
                        continue
                    pending.append((row["id"], expected_hash, text))
                    row_hashes[row["id"]] = expected_hash

                groups = make_groups(
                    pending, args.http_batch_size, args.http_batch_max_chars
                )
                semaphore = asyncio.Semaphore(args.concurrency)

                async def run_group(
                    group: list[tuple[int, str, str]],
                ) -> tuple[list[tuple[int, str, str]], list[list[float]]]:
                    async with semaphore:
                        vectors = await request_batch(
                            client,
                            url,
                            key,
                            model,
                            dimension,
                            [item[2] for item in group],
                        )
                    return group, vectors

                updates: list[tuple[str, str, int]] = []
                for group, vectors in await asyncio.gather(
                    *(run_group(group) for group in groups)
                ):
                    for (record_id, expected_hash, _), vector in zip(
                        group, vectors, strict=True
                    ):
                        updates.append(
                            (
                                "[" + ",".join(str(x) for x in vector) + "]",
                                expected_hash,
                                record_id,
                            )
                        )

                if updates:
                    async with connection.transaction():
                        await connection.executemany(
                            """
                            UPDATE shared.records
                            SET embedding = $1::vector,
                                embedding_text_hash = $2,
                                embedding_status = 'ready',
                                updated_at = NOW()
                            WHERE id = $3
                            """,
                            updates,
                        )

                done += len(rows)
                last_id = rows[-1]["id"]
                checkpoint_path.write_text(
                    json.dumps(
                        {
                            "last_id": last_id,
                            "done": done,
                            "failed": failed,
                            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                elapsed = time.perf_counter() - started
                print(
                    json.dumps(
                        {
                            "last_id": last_id,
                            "records_scanned": done,
                            "vectors_written": len(updates),
                            "rate_records_per_sec": round(done / max(0.001, elapsed), 2),
                            "elapsed_sec": round(elapsed, 1),
                        },
                        ensure_ascii=False,
                    ),
                    flush=True,
                )
    finally:
        await connection.close()


if __name__ == "__main__":
    asyncio.run(main())
