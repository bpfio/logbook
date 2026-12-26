"""Streamable HTTP 与旧版 SSE 并行入口测试。"""

import json

import pytest
from starlette.testclient import TestClient

from logbook.ssh_server import build_http_app, resolve_streamable_http_path


def _decode_jsonrpc(response):
    content_type = response.headers.get("content-type", "")
    if content_type.startswith("application/json"):
        return response.json()
    for line in response.text.splitlines():
        if line.startswith("data:"):
            return json.loads(line[5:].strip())
    raise AssertionError(f"无法从响应提取 JSON-RPC 消息: {response.text!r}")


def test_streamable_http_path_defaults_to_mcp(monkeypatch):
    monkeypatch.delenv("LOGBOOK_STREAMABLE_HTTP_PATH", raising=False)
    assert resolve_streamable_http_path() == "/mcp"

    monkeypatch.setenv("LOGBOOK_STREAMABLE_HTTP_PATH", "custom-mcp/")
    assert resolve_streamable_http_path() == "/custom-mcp"


def test_streamable_http_path_rejects_reserved_route(monkeypatch):
    monkeypatch.setenv("LOGBOOK_STREAMABLE_HTTP_PATH", "/health")
    with pytest.raises(ValueError, match="保留路径"):
        resolve_streamable_http_path()


def test_streamable_http_initialize_and_legacy_routes_coexist(monkeypatch):
    monkeypatch.delenv("LOGBOOK_STREAMABLE_HTTP_PATH", raising=False)
    app, scheme, streamable_path = build_http_app(host="127.0.0.1")

    route_paths = {getattr(route, "path", None) for route in app.routes}
    assert scheme == "http"
    assert streamable_path == "/mcp"
    assert {"/mcp", "/sse", "/health", "/rpc"} <= route_paths

    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "streamable-http-test", "version": "1.0"},
        },
    }
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        response = client.post(
            "/mcp",
            json=request,
            headers={"Accept": "application/json, text/event-stream"},
        )
        assert response.status_code == 200
        body = _decode_jsonrpc(response)
        assert body["id"] == 1
        assert body["result"]["serverInfo"]["name"] == "logbook-mcp-server"

        health = client.get("/health").json()
        assert health["mcp_endpoint"] == "/mcp"
        assert health["sse_endpoint"] == "/sse"
        assert health["transports"] == ["streamable-http", "sse"]
