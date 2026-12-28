import json
import logging

import pytest

from logbook.observability import (
    JsonFormatter,
    bind_request_id,
    current_request_id,
    log_event,
    request_scope,
)


def test_log_event_redacts_sensitive_fields_and_correlates_request(caplog):
    with caplog.at_level(logging.INFO, logger="logbook.test"):
        with bind_request_id("test-1234"):
            log_event(
                logging.getLogger("logbook.test"),
                logging.INFO,
                "demo.complete",
                count=2,
                api_key="secret-value",
                authorization="Bearer secret",
                payload={"text": "private content"},
                nested={"password": "secret", "safe": 1},
            )

    record = caplog.records[-1]
    fields = record.logbook_fields
    assert fields["event"] == "demo.complete"
    assert fields["request_id"] == "test-1234"
    assert fields["count"] == 2
    assert fields["api_key"] == "[REDACTED]"
    assert fields["authorization"] == "[REDACTED]"
    assert fields["payload"] == "[REDACTED]"
    assert fields["nested"]["password"] == "[REDACTED]"
    assert fields["nested"]["safe"] == 1
    assert "secret-value" not in record.getMessage()


def test_json_formatter_returns_single_structured_line():
    record = logging.LogRecord(
        name="logbook.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="demo.complete",
        args=(),
        exc_info=None,
    )
    record.logbook_fields = {
        "event": "demo.complete",
        "request_id": "req-1",
        "duration_ms": 12.5,
    }

    payload = json.loads(JsonFormatter().format(record))
    assert payload["message"] == "demo.complete"
    assert payload["event"] == "demo.complete"
    assert payload["request_id"] == "req-1"
    assert payload["duration_ms"] == 12.5
    assert "\n" not in JsonFormatter().format(record)


@pytest.mark.asyncio
async def test_request_scope_creates_and_restores_context():
    assert current_request_id() is None

    @request_scope("unit")
    async def inner():
        return current_request_id()

    first = await inner()
    second = await inner()
    assert first and first.startswith("unit-")
    assert second and second != first
    assert current_request_id() is None
