"""金标评测核心纯函数与口径回归测试 (不触库)。"""

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from logbook.evaluation import (
    aggregate_candidates,
    acceptance_verdict,
    classify_failure,
    compute_metrics,
    load_golden,
    run_eval,
)


def test_acceptance_verdict_thresholds():
    summary = {"top": 5, "recall_at_5": 0.75, "mrr_at_5": 0.56}
    ok, problems = acceptance_verdict(summary, 0.8, 0.6)
    assert ok is False
    assert any("recall@5" in p for p in problems) and any("MRR@5" in p for p in problems)
    ok, problems = acceptance_verdict(summary, None, None)
    assert ok is True and problems == []
    ok, problems = acceptance_verdict({"top": 5, "recall_at_5": 0.85, "mrr_at_5": 0.65}, 0.8, 0.6)
    assert ok is True and problems == []


def _row(doc_no, score, parent=None):
    payload = {"parent_doc_no": parent} if parent else {}
    return {"doc_no": doc_no, "score": score, "payload": payload}


def test_aggregate_parent_keeps_best_score_and_hits():
    rows = [
        _row("A#A001", 0.81, "A"),
        _row("A#A002", 0.93, "A"),
        _row("B#A001", 0.75, "B"),
    ]
    pool = aggregate_candidates(rows, aggregate_parent=True)
    assert [c["key"] for c in pool] == ["A", "B"]
    assert pool[0]["score"] == 0.93
    assert pool[0]["hits"] == 2
    assert pool[0]["chunk_doc_no"] == "A#A002"


def test_aggregate_without_parent_keeps_each_record():
    rows = [_row("A", 0.9), _row("B", 0.8), _row("C", 0.7)]
    pool = aggregate_candidates(rows, aggregate_parent=False)
    assert [c["key"] for c in pool] == ["A", "B", "C"]
    assert all(c["hits"] == 1 for c in pool)


def test_aggregate_sorts_by_score_desc_and_none_last():
    rows = [_row("A", None), _row("B", 0.5), _row("C", 0.9)]
    pool = aggregate_candidates(rows)
    assert [c["key"] for c in pool] == ["C", "B", "A"]


def test_aggregate_handles_string_payload():
    rows = [{"doc_no": "A#A001", "score": 0.6, "payload": json.dumps({"parent_doc_no": "A"})}]
    pool = aggregate_candidates(rows, aggregate_parent=True)
    assert pool[0]["key"] == "A"


def test_metrics_recall_and_mrr():
    details = [
        {"rank": 1},
        {"rank": 3},
        {"rank": 7},
        {"rank": None},
    ]
    metrics = compute_metrics(details, top=5)
    assert metrics["recall_at_5"] == 0.5
    assert metrics["mrr_at_5"] == round((1 + 1 / 3) / 4, 4)


def test_classify_failure_branches():
    assert classify_failure({"rank": 2, "pool_size": 10, "embedding_source": "spark_maas"}, 5) is None
    assert classify_failure({"rank": None, "pool_size": 10, "embedding_source": "none"}, 5) == "embedding_degraded"
    assert classify_failure({"rank": None, "pool_size": 0, "embedding_source": "spark_maas"}, 5) == "no_candidates"
    assert classify_failure({"rank": None, "pool_size": 10, "embedding_source": "spark_maas"}, 5) == "miss_out_of_pool"
    assert classify_failure({"rank": 9, "pool_size": 10, "embedding_source": "spark_maas"}, 5) == "ranked_low"


def test_classify_failure_prioritises_expect_doc_state():
    base = {"rank": None, "pool_size": 10, "embedding_source": "spark_maas"}
    assert classify_failure({**base, "expect_state": "missing"}, 5) == "expect_missing"
    assert classify_failure({**base, "expect_state": "no_vector"}, 5) == "expect_no_vector"
    assert classify_failure({**base, "expect_state": "cancelled"}, 5) == "expect_cancelled"
    assert classify_failure({**base, "expect_state": "ok"}, 5) == "miss_out_of_pool"


def test_load_golden_rejects_incomplete_items(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([{"query": "缺期望文号"}]), encoding="utf-8")
    with pytest.raises(ValueError):
        load_golden(bad)


@pytest.mark.asyncio
async def test_run_eval_aggregates_before_truncating_top(tmp_path):
    """回归: 同父多片不得挤占候选名额, 期望父单应进入前 5。"""
    golden = tmp_path / "golden.json"
    golden.write_text(
        json.dumps(
            [
                {"id": 1, "query": "测试问句", "expect_doc_no": "TAX-2"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    rows = [_row(f"TAX-1#A00{i}", 0.99 - i * 0.01, "TAX-1") for i in range(1, 7)]
    rows.append(_row("TAX-2#A001", 0.70, "TAX-2"))
    captured = {}

    async def fake_search(**kwargs):
        captured.update(kwargs)
        return rows, "semantic_vector"

    async def fake_embed(_text):
        return SimpleNamespace(embedding=[0.1] * 8, source="spark_maas")

    with patch("logbook.db.db.search_records", fake_search):
        summary = await run_eval(
            project="taxbase",
            dataset="tax_regulation_article",
            golden_path=golden,
            candidates=50,
            top=5,
            aggregate_parent=True,
            embed=fake_embed,
        )

    assert captured["limit"] == 50
    detail = summary["details"][0]
    assert detail["rank"] == 2
    assert summary["recall_at_5"] == 1.0
    assert detail["top"][0]["hits"] == 6
