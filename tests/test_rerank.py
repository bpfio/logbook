"""精排通道单元测试 (不触网, 不读密钥)。"""

import inspect

import httpx
import pytest

from logbook.evaluation import run_eval
from logbook.mcp_server import record_search
from logbook.rerank import rerank_texts


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_rerank_is_disabled_by_default_in_search_and_eval():
    assert inspect.signature(record_search).parameters["rerank"].default is False
    assert inspect.signature(run_eval).parameters["rerank"].default is False


@pytest.mark.asyncio
async def test_rerank_orders_by_relevance(monkeypatch):
    monkeypatch.setenv("RERANK_API_KEY", "dummy")

    def handler(request: httpx.Request) -> httpx.Response:
        body = request.read().decode()
        assert "documents" in body
        return httpx.Response(
            200,
            json={"results": [{"index": 1, "relevance_score": 0.9}, {"index": 0, "relevance_score": 0.2}]},
        )

    async with _client(handler) as client:
        out = await rerank_texts("问句", ["甲", "乙"], client=client)
    assert out == [(1, 0.9), (0, 0.2)]


@pytest.mark.asyncio
async def test_rerank_without_key_is_noop(monkeypatch):
    monkeypatch.delenv("RERANK_API_KEY", raising=False)
    out = await rerank_texts("问句", ["甲"])
    assert out is None


@pytest.mark.asyncio
async def test_rerank_http_error_degrades(monkeypatch):
    monkeypatch.setenv("RERANK_API_KEY", "dummy")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    async with _client(handler) as client:
        out = await rerank_texts("问句", ["甲"], client=client)
    assert out is None


@pytest.mark.asyncio
async def test_rerank_rejects_out_of_range_index(monkeypatch):
    monkeypatch.setenv("RERANK_API_KEY", "dummy")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"results": [{"index": 5, "relevance_score": 0.9}]})

    async with _client(handler) as client:
        out = await rerank_texts("问句", ["甲"], client=client)
    assert out is None
