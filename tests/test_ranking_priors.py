"""排序先验纯函数测试: 时效降权 / 权威性折算 / 降权后重排 (不触库)。"""

import logbook.db as dbm
from logbook.db import Database


def test_validity_factor_baseline():
    assert Database._validity_factor(None) == 1.0
    assert Database._validity_factor({}) == 1.0
    assert Database._validity_factor({"validity": "in_force", "effect_level": "caishui_document"}) == 1.0


def test_validity_factor_repealed_and_expired():
    assert Database._validity_factor({"validity": "abolished"}) == dbm.VALIDITY_PENALTY
    assert Database._validity_factor({"validity": "失效"}) == dbm.VALIDITY_PENALTY


def test_validity_factor_abolish_date_only_when_past():
    assert Database._validity_factor({"abolish_date": "2020-01-01"}) == dbm.VALIDITY_PENALTY
    assert Database._validity_factor({"abolish_date": "2099-12-31"}) == 1.0
    # 非法日期不臆断
    assert Database._validity_factor({"abolish_date": "not-a-date"}) == 1.0


def test_authority_factor_for_guidance_documents():
    assert Database._authority_factor({"effect_level": "other"}) == dbm.AUTHORITY_PENALTY
    assert Database._authority_factor({"effect_level": "OTHER"}) == dbm.AUTHORITY_PENALTY
    assert Database._authority_factor({"effect_level": "caishui_document"}) == 1.0
    assert Database._authority_factor({}) == 1.0


def test_invalid_validity_takes_precedence_over_authority():
    payload = {"validity": "abolished", "effect_level": "other"}
    assert Database._validity_factor(payload) == dbm.VALIDITY_PENALTY


def test_apply_validity_boost_multiplies_and_resorts():
    rows = [
        {"doc_no": "A", "score": 0.70, "payload": {"effect_level": "other"}},
        {"doc_no": "B", "score": 0.69, "payload": {"validity": "in_force"}},
    ]
    out = db_instance()._apply_validity_boost(rows, "tax_regulation")
    assert out[0]["doc_no"] == "B"
    assert out[1]["score"] == round(0.70 * dbm.AUTHORITY_PENALTY, 4)


def test_apply_validity_boost_ignores_non_tax_datasets():
    rows = [
        {"doc_no": "A", "score": 0.70, "payload": {"validity": "abolished"}},
        {"doc_no": "B", "score": 0.69, "payload": {}},
    ]
    out = db_instance()._apply_validity_boost(rows, "sys_task")
    assert out[0]["doc_no"] == "A"
    assert out[0]["score"] == 0.70


def db_instance() -> Database:
    """只用于调用不触库的实例方法, 不建立任何连接。"""
    return Database(database_url=None)
