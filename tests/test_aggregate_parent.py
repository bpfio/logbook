"""record_search 父单聚合纯函数单测 (不触库)。"""

from logbook.mcp_server import aggregate_parent_hits


def _row(doc_no, score, parent=None):
    payload = {"parent_doc_no": parent} if parent else {}
    return {"id": doc_no, "doc_no": doc_no, "score": score, "payload": payload}


def test_groups_by_parent_preserves_input_order():
    """上游已按融合分排序: 保留首个片段位次, 只累计命中片数。"""
    rows = [
        _row("A#A001", 0.72, "A"),
        _row("B#A001", 0.80, "B"),
        _row("A#A002", 0.90, "A"),
        _row("A#A003", 0.65, "A"),
    ]
    out = aggregate_parent_hits(rows, limit=10)
    # 对外以父法规号呈现
    assert [r["doc_no"] for r in out] == ["A", "B"]
    assert out[0]["matched_chunks"] == 3
    assert out[0]["chunk_doc_nos"][:3] == ["A#A001", "A#A002", "A#A003"]
    assert out[1]["matched_chunks"] == 1


def test_truncates_after_aggregation():
    rows = [_row(f"A{i}#A001", 0.9 - i * 0.01, f"A{i}") for i in range(5)]
    assert len(aggregate_parent_hits(rows, limit=2)) == 2


def test_chunk_doc_nos_capped_at_ten():
    rows = [_row(f"A#A{i:03d}", 0.9 - i * 0.001, "A") for i in range(15)]
    out = aggregate_parent_hits(rows, limit=5)
    assert out[0]["matched_chunks"] == 15
    assert len(out[0]["chunk_doc_nos"]) == 10


def test_rows_without_parent_fall_back_to_doc_no():
    rows = [_row("X", 0.5), _row("Y", 0.4)]
    out = aggregate_parent_hits(rows, limit=5)
    assert [r["doc_no"] for r in out] == ["X", "Y"]
