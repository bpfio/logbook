"""金标检索评测核心 (可复现、可注入)。

设计要点:
- 候选池与展示位分离: 先取 `candidates` 条命中, 再聚合/排序, 最后截 `top` 条;
  旧脚本在聚合前就用 5 条截断, 同父多片会挤占名额, 使 recall@5 失真。
- 条款模式按 payload.parent_doc_no 聚合, 同一父单只保留最高分片段, 并记录命中片数。
- 失败可归因: 嵌入降级 / 候选池空 / 文档未进候选池 / 排名靠后, 便于定位是数据、
  是检索、还是阈值问题。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Awaitable, Callable

DEFAULT_GOLDEN_RELATIVE = Path("docs") / "golden_queries_taxbase.json"

EmbedFn = Callable[[str], Awaitable[Any]]


def resolve_golden(path: str | Path | None = None) -> Path:
    """解析金标文件路径: 显式路径优先, 否则在当前目录与仓库根目录探测。"""
    if path:
        p = Path(path).expanduser()
        if not p.is_absolute():
            p = Path.cwd() / p
        if not p.exists():
            raise FileNotFoundError(f"金标文件不存在: {p}")
        return p

    for candidate in (
        Path.cwd() / DEFAULT_GOLDEN_RELATIVE,
        Path(__file__).resolve().parents[2] / DEFAULT_GOLDEN_RELATIVE,
    ):
        if candidate.exists():
            return candidate
    raise FileNotFoundError(
        "未找到金标文件, 请用 --golden 指定 (例如 docs/golden_queries_taxbase.json)"
    )


def load_golden(path: str | Path) -> list[dict[str, Any]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError("金标文件必须是非空 JSON 数组")
    for idx, item in enumerate(data, start=1):
        if not isinstance(item, dict) or not item.get("query") or not item.get("expect_doc_no"):
            raise ValueError(f"金标第 {idx} 条缺少 query / expect_doc_no")
    return data


def _payload_of(row: dict[str, Any]) -> dict[str, Any]:
    payload = row.get("payload") or {}
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except (json.JSONDecodeError, TypeError):
            payload = {}
    return payload if isinstance(payload, dict) else {}


def aggregate_candidates(
    rows: list[dict[str, Any]], aggregate_parent: bool = False
) -> list[dict[str, Any]]:
    """把命中整理成候选序列, 按得分降序。

    aggregate_parent=True 时以 parent_doc_no 为键 (向上聚合到父法规),
    同一父单的多个片段只保留最高分, 并累计命中片数。
    """
    candidates: list[dict[str, Any]] = []
    index: dict[str, int] = {}
    for row in rows:
        d = dict(row)
        doc_no = d.get("doc_no")
        payload = _payload_of(d)
        key = (payload.get("parent_doc_no") or doc_no) if aggregate_parent else doc_no
        if not key:
            continue
        raw_score = d.get("score")
        score = round(float(raw_score), 4) if raw_score is not None else None
        raw_rank = d.get("rank_score")
        rank_score = float(raw_rank) if raw_rank is not None else None

        pos = index.get(key)
        if pos is None:
            index[key] = len(candidates)
            candidates.append(
                {
                    "key": key,
                    "chunk_doc_no": doc_no if aggregate_parent else None,
                    "score": score,
                    "payload": payload,
                    "rank_score": rank_score,
                    "hits": 1,
                }
            )
            continue

        cand = candidates[pos]
        cand["hits"] += 1
        if score is not None and (cand["score"] is None or score > cand["score"]):
            cand["score"] = score
            cand["chunk_doc_no"] = doc_no if aggregate_parent else None
        if rank_score is not None and (cand["rank_score"] is None or rank_score > cand["rank_score"]):
            cand["rank_score"] = rank_score

    # 融合通道自带 rank_score (RRF) 时以其排序, 否则按可解释分数排序
    candidates.sort(key=lambda c: (c["rank_score"] if c["rank_score"] is not None else (c["score"] or 0.0)), reverse=True)
    return candidates


def _rank_of(candidates: list[dict[str, Any]], expected: str) -> int | None:
    for pos, cand in enumerate(candidates, start=1):
        if cand["key"] == expected:
            return pos
    return None


def compute_metrics(details: list[dict[str, Any]], top: int) -> dict[str, Any]:
    if not details:
        return {"golden_size": 0, f"recall_at_{top}": 0.0, f"mrr_at_{top}": 0.0}
    hits = 0
    reciprocal = 0.0
    for d in details:
        rank = d.get("rank")
        if rank is not None and rank <= top:
            hits += 1
            reciprocal += 1.0 / rank
    return {
        "golden_size": len(details),
        f"recall_at_{top}": round(hits / len(details), 4),
        f"mrr_at_{top}": round(reciprocal / len(details), 4),
    }


def acceptance_verdict(summary: dict[str, Any], min_recall: float | None, min_mrr: float | None) -> tuple[bool, list[str]]:
    """按验收阈值判定: 返回 (是否通过, 未达标说明列表)。"""
    top = summary.get("top", 5)
    problems: list[str] = []
    recall = summary.get(f"recall_at_{top}")
    mrr = summary.get(f"mrr_at_{top}")
    if min_recall is not None and (recall is None or recall < min_recall):
        problems.append(f"recall@{top}={recall} < {min_recall}")
    if min_mrr is not None and (mrr is None or mrr < min_mrr):
        problems.append(f"MRR@{top}={mrr} < {min_mrr}")
    return (not problems, problems)


def classify_failure(detail: dict[str, Any], top: int) -> str | None:
    rank = detail.get("rank")
    if rank is not None and rank <= top:
        return None
    # 先看期望文档自身状态: 缺向量/不存在/已取消 都不是"排序问题"
    state = detail.get("expect_state")
    if state == "missing":
        return "expect_missing"
    if state == "no_vector":
        return "expect_no_vector"
    if state == "cancelled":
        return "expect_cancelled"
    if detail.get("embedding_source") not in (None, "spark_maas"):
        return "embedding_degraded"
    if not detail.get("pool_size"):
        return "no_candidates"
    if rank is None:
        return "miss_out_of_pool"
    return "ranked_low"


async def fetch_expect_states(project: str, dataset: str, doc_nos: list[str]) -> dict[str, str]:
    """批量查询期望文档的可用状态: ok / missing / no_vector / cancelled。"""
    from .db import db as _db

    if not doc_nos:
        return {}
    async with _db._pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT doc_no, status, (embedding IS NULL) AS no_vec FROM shared.records "
            "WHERE project_id = $1 AND dataset_code = $2 AND doc_no = ANY($3::text[]);",
            project,
            dataset,
            list(set(doc_nos)),
        )
    states: dict[str, str] = {}
    for r in rows:
        if r["status"] == "cancelled":
            states[r["doc_no"]] = "cancelled"
        elif r["no_vec"]:
            states[r["doc_no"]] = "no_vector"
        else:
            states[r["doc_no"]] = "ok"
    for doc_no in doc_nos:
        states.setdefault(doc_no, "missing")
    return states


async def run_eval(
    project: str,
    dataset: str,
    golden_path: str | Path | None = None,
    candidates: int = 50,
    top: int = 5,
    aggregate_parent: bool = False,
    min_score: float | None = None,
    threshold: float = 0.4,
    search_mode: str | None = None,
    rerank: bool = False,
    embed: EmbedFn | None = None,
) -> dict[str, Any]:
    """执行金标评测。embed 可注入 (测试用), 默认走真实嵌入网关。"""
    from .db import db as _db

    if embed is None:
        from .vector import get_embedding as embed  # type: ignore[assignment]

    golden = load_golden(resolve_golden(golden_path))
    details: list[dict[str, Any]] = []
    embedding_sources: dict[str, int] = {}
    # 期望文档自身状态 (缺向量/不存在/已取消) 只在整篇评测时可用;
    # 条款模式期望的是父单号, 不在切片数据集内, 跳过。
    expect_states: dict[str, str] = {}
    if not aggregate_parent:
        try:
            expect_states = await fetch_expect_states(project, dataset, [g["expect_doc_no"] for g in golden])
        except Exception:
            expect_states = {}

    for item in golden:
        started = time.perf_counter()
        result = await embed(item["query"])
        source = getattr(result, "source", None)
        embedding_sources[source] = embedding_sources.get(source, 0) + 1
        # 伪向量一律不参与语义召回, 只保留全文通道
        query_vector = (
            result.embedding
            if (getattr(result, "embedding", None) and source == "spark_maas")
            else None
        )

        rows, mode = await _db.search_records(
            project_id=project,
            query_vector=query_vector,
            query_text=item["query"],
            dataset_code=dataset,
            limit=candidates,
            offset=0,
            min_score=min_score,
            return_mode=True,
            search_mode=search_mode,
        )

        pool = aggregate_candidates(rows, aggregate_parent=aggregate_parent)
        reranked = False
        if rerank and pool:
            from .rerank import apply_rerank

            items = [
                {"doc_no": c["key"], "payload": c.get("payload") or {}, "score": c["score"]}
                for c in pool
            ]
            items, reranked = await apply_rerank(items, item["query"])
            if reranked:
                order = {it["doc_no"]: i for i, it in enumerate(items)}
                pool.sort(key=lambda c: order.get(c["key"], 10**6))
        rank = _rank_of(pool, item["expect_doc_no"])
        detail: dict[str, Any] = {
            "id": item.get("id"),
            "query": item["query"],
            "expect": item["expect_doc_no"],
            "rank": rank,
            "pool_size": len(pool),
            "top": [
                {"doc_no": c["key"], "score": c["score"], "hits": c["hits"]}
                for c in pool[:top]
            ],
            "mode": mode,
            "reranked": reranked,
            "embedding_source": source,
            "expect_state": expect_states.get(item["expect_doc_no"]),
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }
        if rank is not None and rank <= top:
            detail["score"] = pool[rank - 1]["score"]
        else:
            detail["score"] = None
        above = [c for c in pool if (c["score"] or 0.0) >= threshold]
        detail["rank_above_threshold"] = _rank_of(above, item["expect_doc_no"])
        detail["failure"] = classify_failure(detail, top)
        details.append(detail)

    metrics = compute_metrics(details, top)
    return {
        "project": project,
        "dataset": dataset,
        "aggregate_parent": aggregate_parent,
        "candidates": candidates,
        "top": top,
        "min_score": min_score,
        "threshold": threshold,
        "search_mode": search_mode,
        "rerank": rerank,
        "embedding_sources": embedding_sources,
        **metrics,
        "failures": {
            key: sum(1 for d in details if d.get("failure") == key)
            for key in (
                "expect_missing",
                "expect_no_vector",
                "expect_cancelled",
                "embedding_degraded",
                "no_candidates",
                "miss_out_of_pool",
                "ranked_low",
            )
        },
        "details": details,
    }
