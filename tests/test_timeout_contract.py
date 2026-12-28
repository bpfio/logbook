from unittest.mock import AsyncMock, patch

import pytest

from logbook import mcp_server


@pytest.mark.asyncio
async def test_database_timeout_returns_stage_specific_error():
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
        "bulk_upsert_records",
        AsyncMock(side_effect=TimeoutError("数据库连接池等待超过 30.0s。")),
    ):
        response = await mcp_server.records_bulk_upsert(
            "demo",
            [{"doc_no": "TIMEOUT-1", "payload": {"text": "timeout case"}}],
            dataset_code="demo_data",
        )

    assert response["isError"] is True
    assert response["error_type"] == "TIMEOUT"
    assert "连接池等待" in response["detail"]
