"""Logbook 向量嵌入接口与降级网关

设计准则:
- 维度: 768 维 (与 pgvector DDL 100% 对齐)
- 主通道: 可配置的 OpenAI-compatible embeddings API
- 安全降级: 调用失败默认返回 None，上层平滑降级至 PostgreSQL tsvector 全文检索；
  确定性哈希伪向量必须显式设置 LOGBOOK_ALLOW_PSEUDO_VECTOR=1 才启用（仅供离线测试），
  严禁在生产环境把伪向量写入索引或参与语义召回。
- 可观测: 结果携带 source / latency_ms / reason，调用方可区分真向量与降级。
"""

import asyncio
import email.utils
import hashlib
import logging
import os
import random
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import NamedTuple

import httpx

from .observability import log_event, stage_timer, structured_fields


logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 40.0
DEFAULT_CONNECT_TIMEOUT = 5.0
REAL_SOURCE = os.getenv("EMBEDDING_SOURCE_NAME", "spark_maas").strip() or "spark_maas"
FALLBACK_SOURCE = "deterministic_fallback"
NONE_SOURCE = "none"


class EmbeddingResult(NamedTuple):
    embedding: list[float] | None
    source: str  # "spark_maas", "deterministic_fallback", "none"
    latency_ms: int = 0
    reason: str | None = None
    http_status: int | None = None
    retryable: bool = False
    retry_after_s: float | None = None
    attempts: int = 1


def _env_int(name: str, default: int, minimum: int = 1, maximum: int = 128) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(maximum, value))


def _env_float(name: str, default: float, minimum: float = 0.0) -> float:
    try:
        value = float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        value = default
    return max(minimum, value)


def _http_timeout(read_timeout: float) -> httpx.Timeout:
    """将慢模型所需的读超时与快速失败的网络建连超时分开。"""
    connect_timeout = min(
        read_timeout,
        _env_float(
            "EMBEDDING_CONNECT_TIMEOUT",
            DEFAULT_CONNECT_TIMEOUT,
            minimum=0.01,
        ),
    )
    return httpx.Timeout(
        read_timeout,
        connect=connect_timeout,
        write=min(read_timeout, 15.0),
        pool=connect_timeout,
    )


class _EmbeddingCooldown:
    """同一批次共享的限流冷却截止时间。"""

    def __init__(self) -> None:
        self._until = 0.0

    def defer(self, seconds: float) -> float:
        target = time.monotonic() + max(0.0, seconds)
        if target > self._until:
            self._until = target
        return max(0.0, self._until - time.monotonic())

    async def wait(self) -> float:
        waited = 0.0
        while True:
            delay = self._until - time.monotonic()
            if delay <= 0:
                return waited
            await asyncio.sleep(delay)
            waited += delay


def _backoff_delay(attempt: int, base: float, cap: float = 30.0) -> float:
    delay = min(cap, base * (2 ** attempt))
    return delay + random.uniform(0, delay * 0.25)


def _retry_after_seconds(response: httpx.Response) -> float | None:
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    raw = headers.get("retry-after")
    if not raw:
        return None
    raw = raw.strip()
    try:
        return max(0.0, float(raw))
    except ValueError:
        try:
            when = email.utils.parsedate_to_datetime(raw)
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            return max(0.0, when.timestamp() - datetime.now(timezone.utc).timestamp())
        except (TypeError, ValueError, OverflowError):
            return None


def _percentile(values: list[int], percentile: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    index = round((len(ordered) - 1) * max(0.0, min(1.0, percentile)))
    return ordered[index]


def is_semantic_embedding(result: EmbeddingResult | None) -> bool:
    """仅真实 embedding API 结果可用于检索与入库，伪向量/空向量一律拒绝。"""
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
    *,
    client: httpx.AsyncClient | None = None,
    _cooldown: _EmbeddingCooldown | None = None,
) -> EmbeddingResult:
    """获取文本的 768 维向量。

    失败结果保留 HTTP 状态、是否可重试、服务端建议等待时间和实际尝试次数。
    同一次重试共享 HTTP 客户端。批量调用应使用 :func:`get_embeddings_batch`
    以获得连接复用、受限并发和共享冷却。
    """
    if not text or not str(text).strip():
        return EmbeddingResult(
            embedding=None,
            source=NONE_SOURCE,
            reason="empty_text",
            retryable=False,
            attempts=0,
        )

    text = str(text)
    eff_timeout = _env_float(
        "EMBEDDING_TIMEOUT",
        timeout if timeout is not None else DEFAULT_TIMEOUT,
        minimum=0.01,
    )
    target_dim = _env_int("EMBEDDING_DIM", 768, minimum=1, maximum=4096)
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
    started = stage_timer()
    cooldown = _cooldown or _EmbeddingCooldown()
    reason: str | None = None
    http_status: int | None = None
    retryable = False
    retry_after_s: float | None = None
    attempts_made = 0
    final_embedding: list[float] | None = None

    if not api_key:
        reason = "missing_api_key"
        latency_ms = started.ms()
    else:
        max_attempts = _env_int("EMBEDDING_RETRY_ATTEMPTS", 2, minimum=1, maximum=16)
        backoff = _env_float("EMBEDDING_RETRY_BACKOFF", 0.4)
        backoff_cap = _env_float("EMBEDDING_RETRY_BACKOFF_MAX", 30.0)
        payload = {"input": [text], "model": model}
        if os.getenv("EMBEDDING_SEND_DIMENSIONS", "0").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }:
            payload["dimensions"] = target_dim
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        async def _run(active_client: httpx.AsyncClient) -> EmbeddingResult:
            nonlocal reason, http_status, retryable, retry_after_s
            nonlocal attempts_made, final_embedding
            for attempt in range(max_attempts):
                await cooldown.wait()
                attempts_made = attempt + 1
                http_status = None
                retryable = False
                retry_after_s = None
                try:
                    response = await active_client.post(api_url, headers=headers, json=payload)
                    http_status = response.status_code
                    if response.status_code == 200:
                        items = response.json().get("data", [])
                        if items:
                            raw_vec = items[0]["embedding"]
                            vec = list(raw_vec[:target_dim])
                            if len(vec) < target_dim:
                                vec += [0.0] * (target_dim - len(vec))
                            norm = sum(x * x for x in vec) ** 0.5
                            if norm > 0:
                                vec = [round(x / norm, 6) for x in vec]
                                final_embedding = vec
                                reason = None
                                result = EmbeddingResult(
                                    vec,
                                    REAL_SOURCE,
                                    started.ms(),
                                    None,
                                    200,
                                    False,
                                    None,
                                    attempts_made,
                                )
                                _cache_put(cache_key, result)
                                log_event(
                                    logger,
                                    logging.DEBUG,
                                    "embedding.request_complete",
                                    attempts=attempts_made,
                                    latency_ms=result.latency_ms,
                                    status="success",
                                )
                                return result
                            reason = "zero_norm"
                            retryable = False
                        else:
                            reason = "empty_embedding"
                            retryable = False
                    else:
                        reason = f"http_{response.status_code}"
                        retryable = response.status_code in (429, 500, 502, 503, 504)
                        retry_after_s = _retry_after_seconds(response)
                except Exception as exc:  # 网络异常不能把异常文本写入日志，避免携带请求细节
                    reason = type(exc).__name__
                    retryable = isinstance(exc, (httpx.TimeoutException, httpx.TransportError))
                    http_status = None

                if not retryable:
                    break

                delay = (
                    retry_after_s
                    if retry_after_s is not None
                    else _backoff_delay(attempt, backoff, backoff_cap)
                )
                cooldown.defer(delay)
                if http_status == 429:
                    log_event(
                        logger,
                        logging.WARNING,
                        "embedding.rate_limited",
                        attempt=attempts_made,
                        http_status=http_status,
                        cooldown_s=round(delay, 3),
                    )
                if attempt < max_attempts - 1:
                    log_event(
                        logger,
                        logging.WARNING,
                        "embedding.retry",
                        attempt=attempts_made,
                        reason=reason,
                        http_status=http_status,
                        retry_after_s=retry_after_s,
                        backoff_s=round(delay, 3),
                    )

            return EmbeddingResult(
                embedding=None,
                source=NONE_SOURCE,
                latency_ms=started.ms(),
                reason=reason,
                http_status=http_status,
                retryable=retryable,
                retry_after_s=retry_after_s,
                attempts=attempts_made,
            )

        if client is not None:
            result = await _run(client)
        else:
            async with httpx.AsyncClient(timeout=_http_timeout(eff_timeout)) as active:
                result = await _run(active)
        if final_embedding is not None:
            return result
        latency_ms = result.latency_ms

    # 2. 默认拒绝伪向量；仅离线测试显式开启
    if _pseudo_allowed():
        return EmbeddingResult(
            embedding=_pseudo_vector(text, target_dim),
            source=FALLBACK_SOURCE,
            latency_ms=latency_ms,
            reason=reason,
            http_status=http_status,
            retryable=retryable,
            retry_after_s=retry_after_s,
            attempts=attempts_made,
        )

    result = EmbeddingResult(
        embedding=None,
        source=NONE_SOURCE,
        latency_ms=latency_ms,
        reason=reason,
        http_status=http_status,
        retryable=retryable,
        retry_after_s=retry_after_s,
        attempts=attempts_made,
    )
    log_event(
        logger,
        logging.WARNING,
        "embedding.request_failed",
        attempts=attempts_made,
        reason=reason,
        http_status=http_status,
        retryable=retryable,
        latency_ms=latency_ms,
    )
    return result


async def get_embeddings_batch(
    texts: list[str],
    *,
    concurrency: int | None = None,
    max_consecutive_failures: int | None = None,
    max_seconds: float | None = None,
    use_cache: bool = True,
) -> list[EmbeddingResult]:
    """受限并发获取多条向量，并共享客户端、限流冷却和失败熔断。

    返回列表与输入严格等长且顺序一致。熔断后尚未发送的项目返回
    ``reason=batch_circuit_open``，不会伪装成上游请求失败。
    """
    if not texts:
        return []

    worker_count = concurrency or _env_int(
        "EMBEDDING_BATCH_CONCURRENCY", 4, minimum=1, maximum=32
    )
    worker_count = max(1, min(32, int(worker_count), len(texts)))
    failure_limit = max_consecutive_failures or _env_int(
        "EMBEDDING_MAX_CONSECUTIVE_FAILURES", 8, minimum=1, maximum=1000
    )
    batch_budget = (
        max(0.1, float(max_seconds))
        if max_seconds is not None
        else _env_float("EMBEDDING_BATCH_MAX_SECONDS", 300.0, minimum=0.1)
    )
    results: list[EmbeddingResult | None] = [None] * len(texts)
    pending: asyncio.Queue[int] = asyncio.Queue()
    for index, text in enumerate(texts):
        if not str(text).strip():
            results[index] = EmbeddingResult(
                embedding=None,
                source=NONE_SOURCE,
                reason="empty_text",
                retryable=False,
                attempts=0,
            )
        else:
            pending.put_nowait(index)

    if pending.empty():
        return [item for item in results if item is not None]

    started = stage_timer()
    cooldown = _EmbeddingCooldown()
    circuit_open = asyncio.Event()
    consecutive_failures = 0
    abort_reason = "batch_circuit_open"
    deadline = time.monotonic() + batch_budget
    timeout = _env_float("EMBEDDING_TIMEOUT", DEFAULT_TIMEOUT, minimum=0.01)

    async with httpx.AsyncClient(timeout=_http_timeout(timeout)) as client:
        async def worker() -> None:
            nonlocal consecutive_failures, abort_reason
            while True:
                try:
                    index = pending.get_nowait()
                except asyncio.QueueEmpty:
                    return
                try:
                    if circuit_open.is_set():
                        results[index] = EmbeddingResult(
                            embedding=None,
                            source=NONE_SOURCE,
                            reason=abort_reason,
                            retryable=False,
                            attempts=0,
                        )
                        continue
                    if time.monotonic() >= deadline:
                        abort_reason = "batch_time_budget_exhausted"
                        circuit_open.set()
                        results[index] = EmbeddingResult(
                            embedding=None,
                            source=NONE_SOURCE,
                            reason=abort_reason,
                            retryable=True,
                            attempts=0,
                        )
                        continue
                    remaining_budget = max(0.001, deadline - time.monotonic())
                    try:
                        async with asyncio.timeout(remaining_budget):
                            result = await get_embedding(
                                texts[index],
                                use_cache=use_cache,
                                client=client,
                                _cooldown=cooldown,
                            )
                    except TimeoutError:
                        abort_reason = "batch_time_budget_exhausted"
                        circuit_open.set()
                        results[index] = EmbeddingResult(
                            embedding=None,
                            source=NONE_SOURCE,
                            reason=abort_reason,
                            retryable=True,
                            attempts=1,
                        )
                        continue
                    results[index] = result
                    if is_semantic_embedding(result):
                        consecutive_failures = 0
                    elif result.reason != "empty_text":
                        consecutive_failures += 1
                        if consecutive_failures >= failure_limit:
                            abort_reason = "batch_circuit_open"
                            circuit_open.set()
                            log_event(
                                logger,
                                logging.WARNING,
                                "embedding.circuit_open",
                                consecutive_failures=consecutive_failures,
                                failure_limit=failure_limit,
                            )
                finally:
                    pending.task_done()

        await asyncio.gather(*(worker() for _ in range(worker_count)))

    completed = [item for item in results if item is not None]
    counts: dict[str, int] = {}
    latencies = [item.latency_ms for item in completed]
    for item in completed:
        label = "success" if is_semantic_embedding(item) else (item.reason or "unknown")
        counts[label] = counts.get(label, 0) + 1
    log_event(
        logger,
        logging.INFO,
        "embedding.batch_complete",
        requested=len(texts),
        concurrency=worker_count,
        success=counts.get("success", 0),
        skipped=counts.get("empty_text", 0),
        failed=len(completed) - counts.get("success", 0) - counts.get("empty_text", 0),
        failure_reasons=structured_fields(**counts),
        attempts=sum(item.attempts for item in completed),
        latency_ms_min=min(latencies, default=0),
        latency_ms_p50=_percentile(latencies, 0.50),
        latency_ms_p95=_percentile(latencies, 0.95),
        latency_ms_max=max(latencies, default=0),
        duration_ms=started.ms(),
    )
    return completed
