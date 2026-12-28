import asyncio
import time

import httpx
import pytest

import logbook.vector as vec


def _patch_async_client(monkeypatch, handler):
    created = {"count": 0}
    real_client = httpx.AsyncClient

    def factory(**kwargs):
        created["count"] += 1
        return real_client(transport=httpx.MockTransport(handler))

    monkeypatch.setattr(vec.httpx, "AsyncClient", factory)
    return created


@pytest.fixture(autouse=True)
def _embedding_env(monkeypatch):
    vec.clear_embedding_cache()
    monkeypatch.setenv("EMBEDDING_API_KEY", "test-key")
    monkeypatch.setenv("EMBEDDING_RETRY_ATTEMPTS", "1")
    monkeypatch.setenv("EMBEDDING_RETRY_BACKOFF", "0")
    monkeypatch.delenv("LOGBOOK_ALLOW_PSEUDO_VECTOR", raising=False)
    yield
    vec.clear_embedding_cache()


@pytest.mark.asyncio
async def test_batch_is_bounded_parallel_and_reuses_one_client(monkeypatch):
    active = peak = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.03)
        active -= 1
        return httpx.Response(200, json={"data": [{"embedding": [0.1] * 768}]})

    created = _patch_async_client(monkeypatch, handler)
    results = await vec.get_embeddings_batch(
        [f"unique-{idx}" for idx in range(6)],
        concurrency=3,
        use_cache=False,
    )

    assert created["count"] == 1
    assert 1 < peak <= 3
    assert all(vec.is_semantic_embedding(result) for result in results)


@pytest.mark.asyncio
async def test_retry_after_is_respected_and_reported(monkeypatch):
    monkeypatch.setenv("EMBEDDING_RETRY_ATTEMPTS", "2")
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "0.06"}, json={})
        return httpx.Response(200, json={"data": [{"embedding": [0.1] * 768}]})

    created = _patch_async_client(monkeypatch, handler)
    started = time.monotonic()
    result = await vec.get_embedding("rate-limit-case", use_cache=False)
    elapsed = time.monotonic() - started

    assert elapsed >= 0.05
    assert created["count"] == 1
    assert calls["n"] == 2
    assert result.attempts == 2
    assert result.http_status == 200
    assert vec.is_semantic_embedding(result)


@pytest.mark.asyncio
async def test_permanent_400_is_not_retried(monkeypatch):
    monkeypatch.setenv("EMBEDDING_RETRY_ATTEMPTS", "4")
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(400, json={})

    _patch_async_client(monkeypatch, handler)
    result = await vec.get_embedding("bad-request", use_cache=False)

    assert calls["n"] == 1
    assert result.attempts == 1
    assert result.http_status == 400
    assert result.retryable is False


@pytest.mark.asyncio
async def test_consecutive_failures_open_batch_circuit(monkeypatch):
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(503, json={})

    _patch_async_client(monkeypatch, handler)
    results = await vec.get_embeddings_batch(
        [f"failure-{idx}" for idx in range(5)],
        concurrency=1,
        max_consecutive_failures=2,
        use_cache=False,
    )

    assert calls["n"] == 2
    assert [result.reason for result in results[:2]] == ["http_503", "http_503"]
    assert all(result.reason == "batch_circuit_open" for result in results[2:])
    assert all(result.attempts == 0 for result in results[2:])


@pytest.mark.asyncio
async def test_batch_time_budget_stops_unsent_items(monkeypatch):
    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.12)
        return httpx.Response(200, json={"data": [{"embedding": [0.1] * 768}]})

    _patch_async_client(monkeypatch, handler)
    results = await vec.get_embeddings_batch(
        ["first", "second"],
        concurrency=1,
        max_seconds=0.05,
        use_cache=False,
    )

    assert all(result.reason == "batch_time_budget_exhausted" for result in results)
    assert results[0].attempts == 1
    assert results[1].attempts == 0
