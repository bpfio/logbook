"""默认检索面解析单测 (不触库)。"""

from logbook.mcp_server import resolve_search_target


def test_explicit_dataset_is_respected():
    assert resolve_search_target("taxbase", "tax_regulation", False) == ("tax_regulation", False)
    assert resolve_search_target("taxbase", "tax_regulation_article", False) == ("tax_regulation_article", False)


def test_taxbase_defaults_to_article_with_parent_aggregation():
    dataset, aggregate = resolve_search_target("taxbase", None, False)
    assert dataset == "tax_regulation_article"
    assert aggregate is True


def test_explicit_aggregate_flag_is_preserved_when_dataset_given():
    dataset, aggregate = resolve_search_target("taxbase", "tax_regulation_article", False)
    assert dataset == "tax_regulation_article"
    assert aggregate is False


def test_other_projects_have_no_default_dataset():
    assert resolve_search_target("bpfio/logbook", None, False) == (None, False)
