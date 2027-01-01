#!/usr/bin/env python3
"""通过 OpenAI-compatible Batch File API 重嵌入 logbook 记录。

选择范围：已有旧向量的记录，以及 novel_craft/gushiwen_corpus 的全部记录。
输入 JSONL 每行对应一个 logbook 记录 ID，结果按 custom_id 写回向量列。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import time
from pathlib import Path
from typing import Any

import asyncpg
import httpx

from logbook.normalizer import embedding_text_hash, extract_record_embed_text


TARGET_PROJECT = "novel_craft"
TARGET_DATASET = "gushiwen_corpus"


def api_base() -> str:
    return os.environ["EMBEDDING_API_URL"].rstrip("/").removesuffix("/embeddings")


def auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {os.environ['EMBEDDING_API_KEY']}"}


async def prepare_files(
    output_dir: Path,
    database_url: str,
    chunk_size: int,
    limit: int | None,
) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    files: list[Path] = []
    connection = await asyncpg.connect(database_url)
    count = 0
    file_no = 0
    try:
        cursor_id = 0
        current: list[str] = []
        row_hashes: dict[int, str] = {}
        while limit is None or count < limit:
            take = min(2000, (limit - count) if limit is not None else 2000)
            rows = await connection.fetch(
                """
                SELECT id, doc_no, entity_name, payload
                       , embedding_text_hash, embedding IS NOT NULL AS has_embedding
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
                cursor_id,
                TARGET_PROJECT,
                TARGET_DATASET,
                take,
            )
            if not rows:
                break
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
                if (
                    row["has_embedding"]
                    and row["embedding_text_hash"] == expected_hash
                ):
                    continue
                row_hashes[row["id"]] = expected_hash
                current.append(
                    json.dumps(
                        {
                            "custom_id": f"r{row['id']}",
                            "method": "POST",
                            "url": "/v1/embeddings",
                            "body": {
                                "model": os.environ["EMBEDDING_MODEL_NAME"],
                                "input": text,
                                "dimensions": int(os.environ.get("EMBEDDING_DIM", "768")),
                            },
                        },
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                    + "\n"
                )
                count += 1
                if len(current) >= chunk_size:
                    path = output_dir / f"input_{file_no:04d}.jsonl"
                    path.write_text("".join(current), encoding="utf-8")
                    (output_dir / f"hashes_{file_no:04d}.json").write_text(
                        json.dumps(row_hashes, ensure_ascii=False),
                        encoding="utf-8",
                    )
                    files.append(path)
                    file_no += 1
                    current.clear()
                    row_hashes.clear()
            cursor_id = rows[-1]["id"]
        if current:
            path = output_dir / f"input_{file_no:04d}.jsonl"
            path.write_text("".join(current), encoding="utf-8")
            (output_dir / f"hashes_{file_no:04d}.json").write_text(
                json.dumps(row_hashes, ensure_ascii=False),
                encoding="utf-8",
            )
            files.append(path)
    finally:
        await connection.close()
    print(
        json.dumps(
            {"prepared_requests": count, "files": [p.name for p in files]},
            ensure_ascii=False,
        ),
        flush=True,
    )
    return files


def load_state(path: Path) -> dict[str, Any]:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"batches": {}, "usage": {"input_tokens": 0, "total_tokens": 0}}


def save_state(path: Path, state: dict[str, Any]) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def submit_files(
    files: list[Path],
    state: dict[str, Any],
    output_dir: Path,
) -> None:
    base = api_base()
    with httpx.Client(timeout=180, headers=auth_headers()) as client:
        for path in files:
            entry = state["batches"].get(path.name)
            if entry and entry.get("batch_id"):
                continue
            with path.open("rb") as handle:
                response = client.post(
                    base + "/files",
                    files={"file": (path.name, handle, "application/jsonl")},
                    data={"purpose": "batch"},
                )
            response.raise_for_status()
            file_id = response.json()["id"]
            response = client.post(
                base + "/batches",
                json={
                    "input_file_id": file_id,
                    "endpoint": "/v1/embeddings",
                    "completion_window": "24h",
                },
            )
            response.raise_for_status()
            batch = response.json()
            state["batches"][path.name] = {
                "input_file_id": file_id,
                "batch_id": batch["id"],
                "submitted_at": time.time(),
                "applied": False,
            }
            save_state(output_dir / "state.json", state)
            print(
                json.dumps(
                    {
                        "file": path.name,
                        "input_file_id": file_id,
                        "batch_id": batch["id"],
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )


def normalized_embedding(raw: list[float], dimension: int) -> list[float]:
    vector = [float(value) for value in raw[:dimension]]
    if len(vector) != dimension:
        raise RuntimeError(f"embedding dimension mismatch: {len(vector)} != {dimension}")
    norm = math.sqrt(sum(value * value for value in vector))
    if norm <= 0:
        raise RuntimeError("embedding returned a zero vector")
    return [round(value / norm, 6) for value in vector]


async def apply_output(
    output_path: Path,
    hash_path: Path,
    database_url: str,
    dimension: int,
) -> tuple[int, int]:
    connection = await asyncpg.connect(database_url)
    expected_hashes = {
        int(key): value
        for key, value in json.loads(hash_path.read_text(encoding="utf-8")).items()
    }
    records: list[tuple[str, str, int]] = []
    applied = 0
    failures = 0
    try:
        with output_path.open(encoding="utf-8") as handle:
            lines = handle
            for line in lines:
                if not line.strip():
                    continue
                item = json.loads(line)
                if item.get("response", {}).get("status_code") != 200:
                    failures += 1
                    continue
                custom_id = item.get("custom_id", "")
                if not custom_id.startswith("r"):
                    failures += 1
                    continue
                record_id = int(custom_id[1:])
                expected_hash = expected_hashes.get(record_id)
                response_body = item["response"].get("body", {})
                response_data = response_body.get("data", [])
                if len(response_data) != 1 or expected_hash is None:
                    failures += 1
                    continue
                vector = normalized_embedding(
                    response_data[0].get("embedding", []), dimension
                )
                records.append(
                    (
                        "[" + ",".join(str(value) for value in vector) + "]",
                        expected_hash,
                        record_id,
                    )
                )
                applied += 1
                if len(records) >= 1000:
                    await _write_updates(connection, records)
                    records.clear()
        await _write_updates(connection, records)
        return applied, failures
    finally:
        await connection.close()


async def _write_updates(
    connection: asyncpg.Connection,
    records: list[tuple[str, str, int]],
) -> None:
    if not records:
        return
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
            records,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", default="/app/data/reembed_batches")
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL", ""))
    parser.add_argument("--chunk-size", type=int, default=10000)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args()
    if not args.database_url:
        raise SystemExit("DATABASE_URL is required")

    output_dir = Path(args.output_dir)
    files = asyncio.run(
        prepare_files(
            output_dir,
            args.database_url,
            args.chunk_size,
            args.limit,
        )
    )
    if args.prepare_only:
        return 0

    state_path = output_dir / "state.json"
    state = load_state(state_path)
    submit_files(files, state, output_dir)
    base = api_base()
    dimension = int(os.environ.get("EMBEDDING_DIM", "768"))
    while any(not entry.get("applied") for entry in state["batches"].values()):
        with httpx.Client(timeout=120, headers=auth_headers()) as client:
            for filename, entry in state["batches"].items():
                if entry.get("applied"):
                    continue
                response = client.get(base + "/batches/" + entry["batch_id"])
                response.raise_for_status()
                batch = response.json()
                status = batch.get("status")
                if status in {"failed", "expired", "cancelled"}:
                    entry["status"] = status
                    save_state(state_path, state)
                    raise RuntimeError(f"batch {entry['batch_id']} ended as {status}: {batch}")
                if status != "completed":
                    continue
                output_file_id = batch.get("output_file_id")
                if not output_file_id:
                    raise RuntimeError(f"completed batch has no output file: {batch}")
                output_path = output_dir / f"output_{filename}.jsonl"
                with client.stream(
                    "GET", base + "/files/" + output_file_id + "/content"
                ) as response:
                    response.raise_for_status()
                    with output_path.open("wb") as handle:
                        for chunk in response.iter_bytes():
                            handle.write(chunk)
                applied, failures = asyncio.run(
                    apply_output(
                        output_path,
                        output_dir
                        / f"hashes_{Path(filename).stem.replace('input_', '')}.json",
                        args.database_url,
                        dimension,
                    )
                )
                usage = batch.get("usage") or {}
                state["usage"]["input_tokens"] += int(usage.get("input_tokens", 0) or 0)
                state["usage"]["total_tokens"] += int(usage.get("total_tokens", 0) or 0)
                entry.update(
                    {
                        "status": "completed",
                        "output_file_id": output_file_id,
                        "applied": failures == 0,
                        "applied_rows": applied,
                        "failed_rows": failures,
                        "usage": usage,
                    }
                )
                save_state(state_path, state)
                print(
                    json.dumps(
                        {
                            "file": filename,
                            "applied_rows": applied,
                            "failed_rows": failures,
                            "usage": usage,
                            "total_usage": state["usage"],
                        },
                        ensure_ascii=False,
                    ),
                    flush=True,
                )
                if failures:
                    raise RuntimeError(
                        f"{failures} batch rows failed for {filename}; inspect {output_path}"
                    )
        pending = sum(1 for entry in state["batches"].values() if not entry.get("applied"))
        if pending:
            print(json.dumps({"pending_batches": pending}, ensure_ascii=False), flush=True)
            time.sleep(30)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
