"""嵌入查询侧重试策略单测 (MockTransport, 不触网)。"""

import httpx
import pytest

import logbook.vector as vec


def test_http_timeout_separates_connect_and_read_limits(monkeypatch):
    monkeypatch.setenv("EMBEDDING_CONNECT_TIMEOUT", "5")

    timeout = vec._http_timeout(40)

    assert timeout.connect == 5
    assert timeout.read == 40
    assert timeout.write == 15
    assert timeout.pool == 5


def _patch_client(monkeypatch, handler):
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        vec.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler)),
    )


@pytest.mark.asyncio
async def test_sends_requested_dimension_when_enabled(monkeypatch):
    monkeypatch.setenv("EMBEDDING_API_KEY", "dummy")
    monkeypatch.setenv("EMBEDDING_DIM", "768")
    monkeypatch.setenv("EMBEDDING_SEND_DIMENSIONS", "1")

    def handler(request: httpx.Request) -> httpx.Response:
        payload = __import__("json").loads(request.content)
        assert payload["dimensions"] == 768
        return httpx.Response(200, json={"data": [{"embedding": [0.1] * 768}]})

    _patch_client(monkeypatch, handler)
    result = await vec.get_embedding("维度约束测试", use_cache=False)
    assert vec.is_semantic_embedding(result)


@pytest.mark.asyncio
async def test_retries_on_502_then_succeeds(monkeypatch):
    monkeypatch.setenv("EMBEDDING_API_KEY", "dummy")
    monkeypatch.setenv("EMBEDDING_RETRY_ATTEMPTS", "2")
    monkeypatch.setenv("EMBEDDING_RETRY_BACKOFF", "0")
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(502, json={"error": "bad gateway"})
        return httpx.Response(200, json={"data": [{"embedding": [0.1] * 768}]})

    _patch_client(monkeypatch, handler)
    res = await vec.get_embedding("增值税进项税额", use_cache=False)
    assert res.source == vec.REAL_SOURCE
    assert calls["n"] == 2


@pytest.mark.asyncio
async def test_does_not_retry_on_400(monkeypatch):
    monkeypatch.setenv("EMBEDDING_API_KEY", "dummy")
    monkeypatch.setenv("EMBEDDING_RETRY_ATTEMPTS", "3")
    monkeypatch.setenv("EMBEDDING_RETRY_BACKOFF", "0")
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(400, json={"error": "bad request"})

    _patch_client(monkeypatch, handler)
    res = await vec.get_embedding("增值税进项税额", use_cache=False)
    assert res.source == vec.NONE_SOURCE
    assert res.reason == "http_400"
    assert calls["n"] == 1


@pytest.mark.asyncio
async def test_gives_up_after_attempts(monkeypatch):
    monkeypatch.setenv("EMBEDDING_API_KEY", "dummy")
    monkeypatch.setenv("EMBEDDING_RETRY_ATTEMPTS", "2")
    monkeypatch.setenv("EMBEDDING_RETRY_BACKOFF", "0")
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503, json={"error": "unavailable"})

    _patch_client(monkeypatch, handler)
    res = await vec.get_embedding("增值税进项税额", use_cache=False)
    assert res.source == vec.NONE_SOURCE
    assert res.reason == "http_503"
    assert calls["n"] == 2


@pytest.mark.asyncio
async def test_retries_after_read_timeout(monkeypatch):
    monkeypatch.setenv("EMBEDDING_API_KEY", "dummy")
    monkeypatch.setenv("EMBEDDING_RETRY_ATTEMPTS", "2")
    monkeypatch.setenv("EMBEDDING_RETRY_BACKOFF", "0")
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ReadTimeout("slow upstream", request=request)
        return httpx.Response(200, json={"data": [{"embedding": [0.1] * 768}]})

    _patch_client(monkeypatch, handler)
    res = await vec.get_embedding("慢模型响应", use_cache=False)

    assert calls["n"] == 2
    assert res.attempts == 2
    assert vec.is_semantic_embedding(res)


@pytest.mark.asyncio
async def test_retries_connect_timeout_before_request_is_sent(monkeypatch):
    monkeypatch.setenv("EMBEDDING_API_KEY", "dummy")
    monkeypatch.setenv("EMBEDDING_RETRY_ATTEMPTS", "2")
    monkeypatch.setenv("EMBEDDING_RETRY_BACKOFF", "0")
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ConnectTimeout("connect timeout", request=request)
        return httpx.Response(200, json={"data": [{"embedding": [0.1] * 768}]})

    _patch_client(monkeypatch, handler)
    res = await vec.get_embedding("连接超时重试", use_cache=False)

    assert calls["n"] == 2
    assert res.attempts == 2
    assert vec.is_semantic_embedding(res)
