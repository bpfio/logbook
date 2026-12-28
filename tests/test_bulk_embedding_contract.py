import logging
from unittest.mock import AsyncMock, patch

import pytest

from logbook import mcp_server
from logbook.models import DataRecord
from logbook.normalizer import (
    embedding_text_hash,
    extract_record_embed_text,
    record_content_hash,
)
from logbook.vector import EmbeddingResult


def _record(doc_no: str) -> dict:
    return {"doc_no": doc_no, "payload": {"text": f"content {doc_no}"}}


@pytest.mark.asyncio
async def test_bulk_reports_partial_embedding_and_stage_timings(caplog):
    results = [
        EmbeddingResult([0.1] * 768, "spark_maas", 10, None, 200, False, None, 1),
        EmbeddingResult(None, "none", 20, "http_503", 503, True, None, 2),
        EmbeddingResult(None, "none", 0, "empty_text", None, False, None, 0),
    ]
    db_result = {
        "inserted": 3,
        "updated": 0,
        "skipped": 0,
        "duration_ms": 4.0,
    }
    with patch.object(
        mcp_server,
        "validate_and_negotiate_project",
        AsyncMock(return_value="demo"),
    ), patch.object(
        mcp_server.fact_engine,
        "validate_payload_schema",
        AsyncMock(),
    ), patch.object(
        mcp_server,
        "get_embeddings_batch",
        AsyncMock(return_value=results),
    ) as batch, patch.object(
        mcp_server.db,
        "get_bulk_write_states",
        AsyncMock(return_value={}),
    ), patch.object(
        mcp_server.db,
        "bulk_upsert_records",
        AsyncMock(return_value=db_result),
    ):
        with caplog.at_level(logging.INFO, logger="logbook.mcp_server"):
            response = await mcp_server.records_bulk_upsert(
                "demo",
                [_record("A"), _record("B"), _record("C")],
                dataset_code="demo_data",
                with_embedding=True,
            )

    assert batch.await_count == 1
    assert response["success"] is True
    assert response["embedded"] == 1
    assert response["embedding_reused"] == 0
    assert response["embedding_failed"] == 1
    assert response["skipped_empty"] == 1
    assert response["embedding_status"] == "partial"
    assert response["failure_reasons"] == {"http_503": 1}
    assert response["request_id"].startswith("bulk-")
    assert set(response["stage_timings"]) == {
        "validation_ms",
        "text_extraction_ms",
        "embedding_precheck_ms",
        "embedding_ms",
        "database_ms",
        "total_ms",
    }
    assert any(
        getattr(record, "logbook_fields", {}).get("event") == "bulk_upsert.complete"
        for record in caplog.records
    )
    events = [getattr(record, "logbook_fields", {}) for record in caplog.records]
    assert any(
        event.get("event") == "bulk_upsert.start"
        and event.get("datasets") == ["demo_data"]
        for event in events
    )
    completed_stages = {
        event.get("stage")
        for event in events
        if event.get("event") == "bulk_upsert.stage"
        and event.get("status") == "completed"
    }
    assert {"validation", "text_extraction", "embedding", "database"} <= completed_stages


@pytest.mark.asyncio
async def test_strict_embedding_rejects_before_database_write():
    results = [EmbeddingResult(None, "none", 5, "http_503", 503, True, None, 2)]
    with patch.object(
        mcp_server,
        "validate_and_negotiate_project",
        AsyncMock(return_value="demo"),
    ), patch.object(
        mcp_server.fact_engine,
        "validate_payload_schema",
        AsyncMock(),
    ), patch.object(
        mcp_server,
        "get_embeddings_batch",
        AsyncMock(return_value=results),
    ), patch.object(
        mcp_server.db,
        "get_bulk_write_states",
        AsyncMock(return_value={}),
    ), patch.object(
        mcp_server.db,
        "bulk_upsert_records",
        AsyncMock(),
    ) as database:
        response = await mcp_server.records_bulk_upsert(
            "demo",
            [_record("FAIL")],
            dataset_code="demo_data",
            with_embedding=True,
            strict_embedding=True,
        )

    assert response["isError"] is True
    assert response["error_type"] == "EMBEDDING_INCOMPLETE"
    database.assert_not_awaited()


@pytest.mark.asyncio
async def test_unchanged_record_reuses_current_vector_without_api_call():
    record = DataRecord(
        project_id="demo",
        dataset_code="demo_data",
        doc_no="UNCHANGED",
        payload={"text": "content UNCHANGED"},
    )
    text = extract_record_embed_text(record)
    state = {
        ("demo_data", "UNCHANGED"): {
            "record_hash": record_content_hash(record),
            "embedding_text_hash": embedding_text_hash(text),
            "has_embedding": True,
        }
    }
    db_result = {
        "inserted": 0,
        "updated": 0,
        "skipped": 1,
        "duration_ms": 2.0,
    }

    with patch.object(
        mcp_server,
        "validate_and_negotiate_project",
        AsyncMock(return_value="demo"),
    ), patch.object(
        mcp_server.fact_engine,
        "validate_payload_schema",
        AsyncMock(),
    ), patch.object(
        mcp_server.db,
        "get_bulk_write_states",
        AsyncMock(return_value=state),
    ), patch.object(
        mcp_server,
        "get_embeddings_batch",
        AsyncMock(),
    ) as batch, patch.object(
        mcp_server.db,
        "bulk_upsert_records",
        AsyncMock(return_value=db_result),
    ):
        response = await mcp_server.records_bulk_upsert(
            "demo",
            [_record("UNCHANGED")],
            dataset_code="demo_data",
            with_embedding=True,
        )

    batch.assert_not_awaited()
    assert response["embedding_reused"] == 1
    assert response["embedded"] == 0
    assert response["total_skipped"] == 1
    assert response["embedding_status"] == "complete"


@pytest.mark.asyncio
async def test_empty_embedding_is_reported_as_skipped_not_upstream_failure():
    results = [
        EmbeddingResult(None, "none", 0, "empty_text", None, False, None, 0)
    ]
    with patch.object(
        mcp_server,
        "validate_and_negotiate_project",
        AsyncMock(return_value="demo"),
    ), patch.object(
        mcp_server.fact_engine,
        "validate_payload_schema",
        AsyncMock(),
    ), patch.object(
        mcp_server.db,
        "get_bulk_write_states",
        AsyncMock(return_value={}),
    ), patch.object(
        mcp_server,
        "get_embeddings_batch",
        AsyncMock(return_value=results),
    ), patch.object(
        mcp_server.db,
        "bulk_upsert_records",
        AsyncMock(return_value={"inserted": 1, "updated": 0, "skipped": 0}),
    ):
        response = await mcp_server.records_bulk_upsert(
            "demo",
            [_record("EMPTY")],
            dataset_code="demo_data",
            with_embedding=True,
        )

    assert response["embedding_status"] == "skipped"
    assert response["skipped_empty"] == 1
    assert response["embedding_failed"] == 0
