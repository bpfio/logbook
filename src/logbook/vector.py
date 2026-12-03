"""Logbook 向量嵌入接口与双引擎降级网关

设计准则:
- 维度: 768 维 (与 pgvector DDL 100% 对齐)
- 主通道: 讯飞星火 MaaS API
- 安全降级: 调用失败默认返回 None，上层平滑降级至 PostgreSQL tsvector 全文检索；
  确定性哈希伪向量必须显式设置 LOGBOOK_ALLOW_PSEUDO_VECTOR=1 才启用（仅供离线测试），
  严禁在生产环境把伪向量写入索引或参与语义召回。
- 可观测: 结果携带 source / latency_ms / reason，调用方可区分真向量与降级。
"""

import asyncio
import hashlib
import os
import time
from collections import OrderedDict
from typing import NamedTuple

import httpx

DEFAULT_TIMEOUT = 12.0
REAL_SOURCE = "spark_maas"
FALLBACK_SOURCE = "deterministic_fallback"
NONE_SOURCE = "none"


class EmbeddingResult(NamedTuple):
    embedding: list[float] | None
    source: str  # "spark_maas", "deterministic_fallback", "none"
    latency_ms: int = 0
    reason: str | None = None


def is_semantic_embedding(result: EmbeddingResult | None) -> bool:
    """仅 spark_maas 结果可用于语义检索与向量入库，伪向量/空向量一律拒绝。"""
    return bool(result and result.source == REAL_SOURCE and result.embedding)


_CACHE_MAX = max(0, int(os.getenv("EMBEDDING_CACHE_SIZE", "256")))
_CACHE: "OrderedDict[str, EmbeddingResult]" = OrderedDict()


def _cache_key(text: str) -> str:
    model = os.getenv("EMBEDDING_MODEL_NAME", "xop3qwen8bembedding")
    dim = os.getenv("EMBEDDING_DIM", "768")
    return f"{model}:{dim}:{text}"


def _cache_get(key: str) -> EmbeddingResult | None:
    hit = _CACHE.get(key)
    if hit is None:
        return None
    _CACHE.move_to_end(key)
    return hit


def _cache_put(key: str, value: EmbeddingResult) -> None:
    if _CACHE_MAX <= 0:
        return
    _CACHE[key] = value
    _CACHE.move_to_end(key)
    while len(_CACHE) > _CACHE_MAX:
        _CACHE.popitem(last=False)


def clear_embedding_cache() -> None:
    """清空查询向量缓存（测试与模型切换时使用）。"""
    _CACHE.clear()


def _pseudo_allowed() -> bool:
    return os.getenv("LOGBOOK_ALLOW_PSEUDO_VECTOR", "0").strip().lower() in {"1", "true", "yes", "on"}


def _pseudo_vector(text: str, dim: int) -> list[float]:
    """确定性 SHA256 伪向量，仅用于离线测试链路。"""
    vec = [0.0] * dim
    for word in text.split():
        h = int(hashlib.sha256(word.encode("utf-8")).hexdigest(), 16)
        for i in range(dim):
            bit = (h >> (i % 256)) & 1
            vec[i] += 1.0 if bit else -1.0
    norm = sum(x * x for x in vec) ** 0.5
    if norm > 0:
        return [round(x / norm, 6) for x in vec]
    return vec


async def get_embedding(
    text: str,
    timeout: float | None = None,
    use_cache: bool = True,
) -> EmbeddingResult:
    """获取文本的 768 维向量；失败时返回 None 并附带 reason。"""
    if not text or not str(text).strip():
        return EmbeddingResult(embedding=None, source=NONE_SOURCE, reason="empty_text")

    text = str(text)
    eff_timeout = float(
        os.getenv("EMBEDDING_TIMEOUT", str(timeout if timeout is not None else DEFAULT_TIMEOUT))
    )
    target_dim = int(os.getenv("EMBEDDING_DIM", "768"))
    cache_key = _cache_key(text)
    if use_cache:
        hit = _cache_get(cache_key)
        if hit is not None:
            return hit

    api_key = os.getenv("EMBEDDING_API_KEY", os.getenv("SPARK_API_KEY"))
    api_url = os.getenv(
        "EMBEDDING_API_URL",
        os.getenv("SPARK_EMBED_URL", "https://maas-api.cn-huabei-1.xf-yun.com/v2/embeddings")
    )
    model = os.getenv("EMBEDDING_MODEL_NAME", "xop3qwen8bembedding")
    started = time.perf_counter()
    reason: str | None = None

    # 1. 尝试调用生产级星火 MaaS / OpenAI 兼容向量接口
    if not api_key:
        reason = "missing_api_key"
    else:
        attempts = max(1, int(os.getenv("EMBEDDING_RETRY_ATTEMPTS", "2")))
        try:
            backoff = float(os.getenv("EMBEDDING_RETRY_BACKOFF", "0.4"))
        except ValueError:
            backoff = 0.4
        payload = {"input": [text], "model": model}
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        for attempt in range(attempts):
            try:
                async with httpx.AsyncClient(timeout=eff_timeout) as client:
                    resp = await client.post(api_url, headers=headers, json=payload)
                if resp.status_code == 200:
                    items = resp.json().get("data", [])
                    if items:
                        raw_vec = items[0]["embedding"]
                        vec = list(raw_vec[:target_dim])
                        if len(vec) < target_dim:
                            vec += [0.0] * (target_dim - len(vec))
                        norm = sum(x * x for x in vec) ** 0.5
                        if norm > 0:
                            vec = [round(x / norm, 6) for x in vec]
                            latency_ms = int((time.perf_counter() - started) * 1000)
                            result = EmbeddingResult(vec, REAL_SOURCE, latency_ms, None)
                            _cache_put(cache_key, result)
                            return result
                        reason = "zero_norm"
                    else:
                        reason = "empty_embedding"
                else:
                    reason = f"http_{resp.status_code}"
                    # 仅对上游 5xx/429 这类"瞬时抖动"重试; 4xx 参数类错误重试无意义
                    if resp.status_code not in (429, 500, 502, 503, 504):
                        break
            except Exception as exc:  # 网络抖动/超时/解析失败
                reason = f"{type(exc).__name__}"
                # 超时重试会把最坏延迟翻倍, 只对连接类快速失败重试
                if not isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
                    break
            if attempt < attempts - 1:
                await asyncio.sleep(backoff * (2 ** attempt))

    latency_ms = int((time.perf_counter() - started) * 1000)

    # 2. 默认拒绝伪向量；仅离线测试显式开启
    if _pseudo_allowed():
        return EmbeddingResult(
            embedding=_pseudo_vector(text, target_dim),
            source=FALLBACK_SOURCE,
            latency_ms=latency_ms,
            reason=reason,
        )

    return EmbeddingResult(embedding=None, source=NONE_SOURCE, latency_ms=latency_ms, reason=reason)
