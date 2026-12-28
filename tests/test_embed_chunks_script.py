import json
from unittest.mock import AsyncMock, patch

import pytest

from logbook.normalizer import extract_record_embed_text
from logbook.vector import EmbeddingResult
from scripts.embed_chunks import _has_batch_abort, _resume_after_id, _write_checkpoint


def test_checkpoint_is_written_atomically(tmp_path):
    target = tmp_path / "checkpoint.json"
    _write_checkpoint(str(target), 42, 40, 2)

    assert json.loads(target.read_text(encoding="utf-8")) == {
        "last_id": 42,
        "done": 40,
        "failed": 2,
    }
    assert list(tmp_path.iterdir()) == [target]


def test_checkpoint_replaces_previous_value(tmp_path):
    target = tmp_path / "checkpoint.json"
    target.write_text('{"last_id": 1, "done": 1, "failed": 0}', encoding="utf-8")
    _write_checkpoint(str(target), 9, 8, 1)

    assert json.loads(target.read_text(encoding="utf-8"))["last_id"] == 9
    assert list(tmp_path.iterdir()) == [target]


def test_normal_resume_rescans_null_embeddings_for_failed_records():
    assert _resume_after_id(reembed=False, saved_last_id=999) == 0
    assert _resume_after_id(reembed=True, saved_last_id=999) == 999


def test_batch_abort_is_detected_for_unsent_items():
    aborted = EmbeddingResult(
        None, "none", 0, "batch_circuit_open", None, False, None, 0
    )
    failed = EmbeddingResult(None, "none", 5, "http_503", 503, True, None, 1)
    assert _has_batch_abort([aborted]) is True
    assert _has_batch_abort([failed]) is False


@pytest.mark.asyncio
async def test_script_uses_generic_extractor_for_generic_dataset(tmp_path, monkeypatch):
    from scripts import embed_chunks

    row = {
        "id": 7,
        "doc_no": "D-7",
        "entity_name": "通用实体",
        "payload": {"title": "通用标题", "description": "任意数据集描述"},
    }
    expected_text = extract_record_embed_text(row)
    batch = AsyncMock(
        return_value=[
            EmbeddingResult([0.1] * 768, "spark_maas", 1, None, 200, False, None, 1)
        ]
    )
    fetch = AsyncMock(side_effect=[[row], []])
    monkeypatch.setattr(
        "sys.argv",
        [
            "embed_chunks",
            "--project",
            "generic",
            "--dataset",
            "generic_data",
            "--apply",
            "--checkpoint",
            str(tmp_path / "ckpt.json"),
        ],
    )

    with patch.object(embed_chunks.db, "connect", AsyncMock()), \
         patch.object(embed_chunks.db, "close", AsyncMock()), \
         patch.object(embed_chunks, "_fetch", fetch), \
         patch.object(embed_chunks, "_count_remaining", AsyncMock(return_value=0)), \
         patch.object(embed_chunks, "_write", AsyncMock(return_value=1)), \
         patch.object(embed_chunks, "_mark_failed", AsyncMock()), \
         patch.object(embed_chunks, "get_embeddings_batch", batch):
        rc = await embed_chunks.main()

    assert rc == 0
    assert batch.await_args.args[0] == [expected_text]
