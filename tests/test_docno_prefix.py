"""文号前缀 LIKE 模式的转义契约 (DEV-2026-12-04-08)。"""

from logbook.db import _like_prefix_pattern, doc_number_variants


def test_prefix_appends_slice_pattern():
    assert _like_prefix_pattern("财税〔2019〕13号") == "财税〔2019〕13号#%"


def test_prefix_escapes_like_metacharacters():
    assert _like_prefix_pattern(r"a_b%c\d") == r"a\_b\%c\\d#%"


def test_variants_fold_brackets():
    assert doc_number_variants("财税〔2019〕13号") == ["财税〔2019〕13号"]
    assert doc_number_variants("财税[2019]13号") == ["财税[2019]13号", "财税〔2019〕13号"]
