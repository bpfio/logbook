"""向量网关防伪、降级与缓存单测 (P1 代码止血)。"""

import pytest

from logbook import vector
from logbook.vector import (
    EmbeddingResult,
    clear_embedding_cache,
    get_embedding,
    is_semantic_embedding,
)


@pytest.fixture(autouse=True)
def _reset_env(monkeypatch):
    clear_embedding_cache()
    for name in ("EMBEDDING_API_KEY", "SPARK_API_KEY", "LOGBOOK_ALLOW_PSEUDO_VECTOR"):
        monkeypatch.delenv(name, raising=False)
    yield
    clear_embedding_cache()


@pytest.mark.asyncio
async def test_missing_key_returns_none_by_default():
    res = await get_embedding("增值税进项税额抵扣")
    assert res.embedding is None
    assert res.source == "none"
    assert res.reason == "missing_api_key"
    assert not is_semantic_embedding(res)


@pytest.mark.asyncio
async def test_pseudo_vector_requires_explicit_opt_in(monkeypatch):
    monkeypatch.setenv("LOGBOOK_ALLOW_PSEUDO_VECTOR", "1")
    res = await get_embedding("增值税进项税额抵扣")
    assert res.source == "deterministic_fallback"
    assert len(res.embedding or []) == 768
    # 伪向量永远不能被当成语义向量入库或参与召回
    assert not is_semantic_embedding(res)


@pytest.mark.asyncio
async def test_query_embedding_cache_hits(monkeypatch):
    monkeypatch.setenv("EMBEDDING_API_KEY", "test-key")
    calls = {"n": 0}

    class _Resp:
        status_code = 200

        def json(self):
            return {"data": [{"embedding": [0.1] * 768}]}

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            calls["n"] += 1
            return _Resp()

    monkeypatch.setattr(vector.httpx, "AsyncClient", _Client)
    first = await get_embedding("同一个问题")
    second = await get_embedding("同一个问题")
    assert calls["n"] == 1
    assert first == second
    assert is_semantic_embedding(first)


@pytest.mark.asyncio
async def test_http_failure_not_cached_not_pseudo(monkeypatch):
    monkeypatch.setenv("EMBEDDING_API_KEY", "test-key")

    class _Resp:
        status_code = 503

        def json(self):
            return {}

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            return _Resp()

    monkeypatch.setattr(vector.httpx, "AsyncClient", _Client)
    res = await get_embedding("故障问题")
    assert res.embedding is None
    assert res.source == "none"
    assert res.reason == "http_503"


def test_is_semantic_embedding_rejects_fallback_and_empty():
    assert not is_semantic_embedding(None)
    assert not is_semantic_embedding(EmbeddingResult(None, "none"))
    assert not is_semantic_embedding(EmbeddingResult([0.1], "deterministic_fallback"))
    assert is_semantic_embedding(EmbeddingResult([0.1], "spark_maas"))
