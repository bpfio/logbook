"""默认启用的精排 (rerank) 通道。

设计原则:
- 纯可选: 未配置密钥、超时、返回异常时一律返回 None, 调用方保留原顺序继续,
  绝不因精排失败而丢结果。
- 密钥只从环境变量读取 (NAS .env 注入), 不落日志、不回显、不入库。
- 协议按 OpenAI 风格 /v2/rerank: {"model", "query", "documents", "top_n"}
  -> {"results": [{"index": i, "relevance_score": s}]}
"""

from __future__ import annotations

import json
import os
from typing import Any

import httpx

DEFAULT_ENDPOINT = "https://maas-api.cn-huabei-1.xf-yun.com/v2/rerank"
DEFAULT_MODEL = "xop3qwen8breranker"
DEFAULT_TIMEOUT = 8.0
MAX_DOC_CHARS = 1200


def rerank_available() -> bool:
    return bool(os.getenv("RERANK_API_KEY", "").strip())


async def rerank_texts(
    query: str,
    documents: list[str],
    top_n: int | None = None,
    *,
    client: httpx.AsyncClient | None = None,
) -> list[tuple[int, float]] | None:
    """返回 [(原索引, 精排分数)] 按分数降序; 任何异常均返回 None。"""
    api_key = os.getenv("RERANK_API_KEY", "").strip()
    if not api_key or not query or not documents:
        return None

    endpoint = os.getenv("RERANK_ENDPOINT", DEFAULT_ENDPOINT).strip() or DEFAULT_ENDPOINT
    model = os.getenv("RERANK_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    try:
        timeout = float(os.getenv("RERANK_TIMEOUT", str(DEFAULT_TIMEOUT)))
    except ValueError:
        timeout = DEFAULT_TIMEOUT

    payload: dict[str, Any] = {
        "model": model,
        "query": query,
        "documents": [d[:MAX_DOC_CHARS] for d in documents],
    }
    if top_n:
        payload["top_n"] = int(top_n)

    owns_client = client is None
    if client is None:
        client = httpx.AsyncClient(timeout=timeout)
    try:
        resp = await client.post(
            endpoint,
            json=payload,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception:
        return None
    finally:
        if owns_client:
            await client.aclose()

    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        return None

    scored: list[tuple[int, float]] = []
    for item in results:
        if not isinstance(item, dict):
            continue
        idx = item.get("index")
        score = item.get("relevance_score")
        if isinstance(idx, bool) or not isinstance(idx, int):
            continue
        if idx < 0 or idx >= len(documents):
            continue
        try:
            scored.append((idx, float(score)))
        except (TypeError, ValueError):
            continue
    if not scored:
        return None
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored


async def apply_rerank(
    items: list[dict],
    query: str,
    vector_weight: float | None = None,
) -> tuple[list[dict], bool]:
    """对候选做精排并按 `vector_weight*原分 + (1-vector_weight)*精排分` 重排。

    未配置密钥或精排失败时原样返回 (applied=False), 不丢结果。
    """
    if not items:
        return items, False
    if vector_weight is None:
        try:
            vector_weight = float(os.getenv("RERANK_VECTOR_WEIGHT", "0.4"))
        except ValueError:
            vector_weight = 0.4
    documents = []
    for d in items:
        payload = d.get("payload") or {}
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except json.JSONDecodeError:
                payload = {}
        text = (
            payload.get("text")
            or payload.get("body")
            or payload.get("title")
            or d.get("doc_no")
            or ""
        )
        documents.append(str(text))

    ranked = await rerank_texts(query, documents, top_n=len(documents))
    if not ranked:
        return items, False

    blended: list[dict] = []
    for idx, relevance in ranked:
        item = dict(items[idx])
        base = float(item.get("score") or 0.0)
        item["vector_score"] = round(base, 4)
        item["rerank_score"] = round(relevance, 4)
        item["score"] = round(vector_weight * base + (1 - vector_weight) * relevance, 4)
        blended.append(item)
    blended.sort(key=lambda x: x.get("score") or 0.0, reverse=True)
    return blended, True
