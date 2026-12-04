"""检索计划门禁判定逻辑回归 (DEV-2026-12-04-05)。

背景: 旧探针空库走 SKIP、并拿 doc_no 当查询词被 simple 分词拆成多词 AND,
导致"门禁全绿"并不代表索引命中。这里锁住判定契约:
数据不足、零命中都必须失败, 不能静默通过。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "check_search_plan", REPO_ROOT / "scripts" / "check_search_plan.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


script = _load_script()

GIN_PLAN = """Limit
  ->  Sort
        ->  Bitmap Heap Scan on records
              ->  Bitmap Index Scan on idx_records_tsv"""

SEQ_PLAN = """Limit
  ->  Seq Scan on records"""

DOCNO_PLAN = """Limit
  ->  Index Scan using idx_records_doc_pattern on records"""

TRGM_PLAN = """Limit
  ->  Bitmap Heap Scan on records
        ->  Bitmap Index Scan on idx_records_text_trgm"""


def _evaluate(**overrides):
    base = dict(
        plan=GIN_PLAN,
        docno_plan=DOCNO_PLAN,
        trgm_plan=TRGM_PLAN,
        total_rows=6000,
        min_rows=5000,
        rls_on=False,
        current_user="logbook",
        matched=3,
    )
    base.update(overrides)
    return script.evaluate(**base)


def test_gin_plan_passes():
    assert _evaluate() == []


def test_seq_scan_fails():
    failures = _evaluate(plan=SEQ_PLAN)
    assert any("idx_records_tsv" in f for f in failures)


def test_insufficient_rows_fails_instead_of_skip():
    failures = _evaluate(total_rows=10)
    assert any("SKIP" in f for f in failures)


def test_zero_match_fails():
    failures = _evaluate(matched=0)
    assert any("零命中" in f for f in failures)


def test_rls_enabled_fails():
    assert any("RLS" in f for f in _evaluate(rls_on=True))


def test_role_downgrade_fails():
    assert any("lb_u_" in f for f in _evaluate(current_user="lb_u_agy"))


def test_docno_prefix_without_index_fails():
    failures = _evaluate(docno_plan=SEQ_PLAN)
    assert any("idx_records_doc_pattern" in f for f in failures)


def test_trgm_without_index_fails():
    """中文多关键词退化为全表子串扫描必须判失败 (生产实测 5.8s)。"""
    failures = _evaluate(trgm_plan=SEQ_PLAN)
    assert any("idx_records_text_trgm" in f for f in failures)


def test_trgm_missing_plan_fails():
    failures = _evaluate(trgm_plan="")
    assert any("idx_records_text_trgm" in f for f in failures)
