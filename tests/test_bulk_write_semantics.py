import asyncio
import json
import uuid

import pytest

from logbook.db import db
from logbook.models import DataRecord


@pytest.mark.integration
@pytest.mark.asyncio
async def test_bulk_write_skips_unchanged_and_invalidates_changed_vector():
    await db.connect()
    project = "test_bulk_hash"
    dataset = f"bulk_hash_{uuid.uuid4().hex[:8]}"
    doc_no = f"DOC-{uuid.uuid4().hex[:8]}"
    vector = [0.1] * 768

    first = DataRecord(
        project_id=project,
        dataset_code=dataset,
        doc_no=doc_no,
        payload={"text": "原始正文"},
        embedding=vector,
    )
    created = await db.bulk_upsert_records([first])
    assert created["inserted"] == 1

    same = DataRecord(
        project_id=project,
        dataset_code=dataset,
        doc_no=doc_no,
        payload={"text": "原始正文"},
    )
    skipped = await db.bulk_upsert_records([same])
    assert skipped["inserted"] == 0
    assert skipped["updated"] == 0
    assert skipped["skipped"] == 1

    changed = DataRecord(
        project_id=project,
        dataset_code=dataset,
        doc_no=doc_no,
        payload={"text": "更新后的正文"},
    )
    updated = await db.bulk_upsert_records([changed])
    assert updated["updated"] == 1
    async with db._pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT embedding IS NULL AS no_vector, embedding_status
            FROM shared.records
            WHERE project_id = $1 AND dataset_code = $2 AND doc_no = $3;
            """,
            project,
            dataset,
            doc_no,
        )
    assert row["no_vector"] is True
    assert row["embedding_status"] == "pending"

    reembedded = DataRecord(
        project_id=project,
        dataset_code=dataset,
        doc_no=doc_no,
        payload={"text": "更新后的正文"},
        embedding=vector,
    )
    updated_vector = await db.bulk_upsert_records([reembedded])
    assert updated_vector["updated"] == 1
    async with db._pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT embedding IS NOT NULL AS has_vector, embedding_status
            FROM shared.records
            WHERE project_id = $1 AND dataset_code = $2 AND doc_no = $3;
            """,
            project,
            dataset,
            doc_no,
        )
    assert row["has_vector"] is True
    assert row["embedding_status"] == "ready"

    non_text_change = DataRecord(
        project_id=project,
        dataset_code=dataset,
        doc_no=doc_no,
        amount=5,
        payload={"text": "更新后的正文"},
    )
    updated_amount = await db.bulk_upsert_records([non_text_change])
    assert updated_amount["updated"] == 1
    async with db._pool.acquire() as conn:
        row = await conn.fetchrow(
            """
            SELECT amount, embedding IS NOT NULL AS has_vector, embedding_status
            FROM shared.records
            WHERE project_id = $1 AND dataset_code = $2 AND doc_no = $3;
            """,
            project,
            dataset,
            doc_no,
        )
    assert row["amount"] == 5
    assert row["has_vector"] is True
    assert row["embedding_status"] == "ready"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_single_and_patch_updates_do_not_keep_stale_embeddings():
    await db.connect()
    project = "test_single_hash"
    dataset = f"single_hash_{uuid.uuid4().hex[:8]}"
    doc_no = f"SINGLE-{uuid.uuid4().hex[:8]}"
    vector = [0.1] * 768

    await db.upsert_record(
        DataRecord(
            project_id=project,
            dataset_code=dataset,
            doc_no=doc_no,
            payload={"text": "第一版正文", "note": "keep"},
            embedding=vector,
        )
    )
    changed = DataRecord(
        project_id=project,
        dataset_code=dataset,
        doc_no=doc_no,
        payload={"text": "第二版正文", "note": "keep"},
    )
    await db.upsert_record(changed)
    async with db._pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT id, embedding IS NULL AS no_vector, embedding_status "
            "FROM shared.records WHERE project_id=$1 AND dataset_code=$2 AND doc_no=$3",
            project,
            dataset,
            doc_no,
        )
    assert row["no_vector"] is True
    assert row["embedding_status"] == "pending"

    patch_record = DataRecord(
        id=row["id"],
        project_id=project,
        dataset_code=dataset,
        payload={"note": "patched"},
    )
    await db.upsert_record(patch_record, patch=True)
    async with db._pool.acquire() as conn:
        after_patch = await conn.fetchrow(
            "SELECT payload, embedding IS NULL AS no_vector, embedding_status "
            "FROM shared.records WHERE id=$1",
            row["id"],
        )
    payload = after_patch["payload"]
    if isinstance(payload, str):
        payload = json.loads(payload)
    assert payload["text"] == "第二版正文"
    assert payload["note"] == "patched"
    assert after_patch["no_vector"] is True
    assert after_patch["embedding_status"] == "pending"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_concurrent_bulk_imports_are_serialized_by_fact_key():
    await db.connect()
    project = "test_bulk_concurrent"
    dataset = f"bulk_concurrent_{uuid.uuid4().hex[:8]}"
    records = [
        DataRecord(
            project_id=project,
            dataset_code=dataset,
            doc_no=f"CONCURRENT-{index}",
            payload={"text": f"concurrent {index}"},
        )
        for index in range(12)
    ]

    first, second = await asyncio.gather(
        db.bulk_upsert_records(list(reversed(records))),
        db.bulk_upsert_records(records),
    )
    assert first["total"] == 12
    assert second["total"] == 12
    async with db._pool.acquire() as conn:
        count = await conn.fetchval(
            "SELECT count(*) FROM shared.records "
            "WHERE project_id=$1 AND dataset_code=$2",
            project,
            dataset,
        )
    assert count == 12
