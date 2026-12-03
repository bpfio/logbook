"""法规切片纯函数单测 (不触库)。"""

import importlib.util
import sys
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "chunk_regulations.py"
_SPEC = importlib.util.spec_from_file_location("chunk_regulations", _SCRIPT)
_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules["chunk_regulations"] = _MOD
_SPEC.loader.exec_module(_MOD)

chunk_text = _MOD.chunk_text
_doc_no = _MOD._doc_no


def test_chunk_by_articles_and_merge_small():
    text = "第一条 " + "甲" * 90 + "。第二条 " + "乙" * 90 + "。第三条 " + "丙" * 90 + "。"
    pieces = chunk_text(text, max_piece=200, min_piece=50)
    assert len(pieces) >= 2
    assert all(len(p) <= 200 for p in pieces)
    assert any("第二条" in p for p in pieces)


def test_chunk_long_article_split_on_sentence():
    text = "第一条 " + "这是一个很长的句子。" * 200
    pieces = chunk_text(text, max_piece=400, min_piece=50)
    assert len(pieces) > 3
    assert all(len(p) <= 400 for p in pieces)


def test_chunk_enum_markers_when_no_articles():
    text = "一、" + "甲" * 200 + "。二、" + "乙" * 200 + "。"
    pieces = chunk_text(text, max_piece=260, min_piece=50)
    assert len(pieces) >= 2


def test_doc_no_length_guard():
    base = "长" * 120
    doc_no = _doc_no(base, 42, 3)
    assert len(doc_no) <= 128
    assert doc_no.startswith("R42#A003")
