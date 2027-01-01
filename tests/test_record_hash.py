from logbook.models import DataRecord
from logbook.normalizer import embedding_text_hash, record_content_hash


def _record(**updates):
    values = {
        "project_id": "demo",
        "dataset_code": "demo_data",
        "doc_no": "D-1",
        "payload": {"b": 2, "a": 1},
    }
    values.update(updates)
    return DataRecord(**values)


def test_record_hash_is_stable_for_equivalent_payload_order():
    first = _record(payload={"a": 1, "b": 2})
    second = _record(payload={"b": 2, "a": 1})
    assert record_content_hash(first) == record_content_hash(second)


def test_record_hash_changes_with_business_content():
    first = _record()
    second = _record(payload={"a": 1, "b": 3})
    assert record_content_hash(first) != record_content_hash(second)


def test_embedding_text_hash_normalizes_surrounding_whitespace():
    first = embedding_text_hash("  增值税\t优惠政策  ")
    second = embedding_text_hash("增值税 优惠政策")
    third = embedding_text_hash("增值税 优惠政策 最新")
    assert first == second
    assert first != third
    assert embedding_text_hash("   ") is None


def test_embedding_text_hash_changes_when_model_changes(monkeypatch):
    monkeypatch.setenv("EMBEDDING_MODEL_NAME", "model-a")
    monkeypatch.setenv("EMBEDDING_DIM", "768")
    first = embedding_text_hash("同一段正文")
    monkeypatch.setenv("EMBEDDING_MODEL_NAME", "model-b")
    second = embedding_text_hash("同一段正文")
    assert first != second


def test_embedding_text_hash_changes_when_dimension_changes(monkeypatch):
    monkeypatch.setenv("EMBEDDING_MODEL_NAME", "model-a")
    monkeypatch.setenv("EMBEDDING_DIM", "768")
    first = embedding_text_hash("同一段正文")
    monkeypatch.setenv("EMBEDDING_DIM", "1024")
    second = embedding_text_hash("同一段正文")
    assert first != second
