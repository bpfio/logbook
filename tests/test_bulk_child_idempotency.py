"""子记录批量 upsert 幂等回归 (P1: 切片重跑不重复、不撞唯一索引)。"""

import uuid

import pytest

from logbook.db import db
from logbook.models import DataRecord


@pytest.mark.integration
@pytest.mark.asyncio
async def test_bulk_upsert_child_is_idempotent():
    await db.connect()
    tag = uuid.uuid4().hex[:8]
    parent_doc = f"T-PARENT-{tag}"
    child_doc = f"{parent_doc}#A001"

    await db.bulk_upsert_records(
        [
            DataRecord(
                project_id="test_proj",
                dataset_code="sys_task",
                doc_no=parent_doc,
                payload={"task_id": parent_doc, "title": "parent"},
            )
        ]
    )
    parents = await db.query_records(
        project_id="test_proj", dataset_code="sys_task", doc_no=parent_doc, limit=1
    )
    assert len(parents) == 1
    parent = parents[0]
    parent_id = parent["id"] if isinstance(parent, dict) else parent.id

    first = await db.bulk_upsert_records(
        [
            DataRecord(
                project_id="test_proj",
                dataset_code="tax_regulation_article",
                parent_id=parent_id,
                doc_no=child_doc,
                payload={"law_title": "T", "article_no": "第一条", "text": "v1", "parent_doc_no": parent_doc},
            )
        ]
    )
    assert first["inserted"] == 1
    assert first["updated"] == 0

    second = await db.bulk_upsert_records(
        [
            DataRecord(
                project_id="test_proj",
                dataset_code="tax_regulation_article",
                parent_id=parent_id,
                doc_no=child_doc,
                payload={"law_title": "T", "article_no": "第一条", "text": "v2", "parent_doc_no": parent_doc},
            )
        ]
    )
    assert second["inserted"] == 0
    assert second["updated"] == 1

    rows = await db.query_records(
        project_id="test_proj",
        dataset_code="tax_regulation_article",
        doc_no=child_doc,
        limit=1,
    )
    assert len(rows) == 1
    row = rows[0]
    payload = row["payload"] if isinstance(row, dict) else row.payload
    assert payload["text"] == "v2"
