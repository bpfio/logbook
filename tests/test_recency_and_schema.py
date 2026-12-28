"""F-GOLD-RECENCY (时效意图加权) 与 F-SCHEMA-GAP (写入全路径契约校验) 回归测试。"""

import json

import pytest

from logbook.db import doc_year, recency_factor


def test_doc_year_sources():
    assert doc_year({"doc_no": "财税〔2019〕13号"}) == 2019
    assert doc_year({"payload": {"formulated_year": "2026"}}) == 2026
    assert doc_year({"payload": {"title": "外国商务人士在华工作生活指引（2026年版）"}}) == 2026
    assert doc_year({"payload": {"parent_doc_no": "国家税务总局公告2026年第20号"}}) == 2026
    assert doc_year({"doc_no": "无年份文号"}) is None


def test_recency_factor_gated_by_intent():
    # 无时效意图: 不加权
    assert recency_factor(2026, "增值税税率是多少", current_year=2026) == 1.0
    # 时效意图 + 当年: 满额加成
    assert recency_factor(2026, "最新的增值税规定", current_year=2026) > 1.0
    # 窗口外或未识别年份: 不加权
    assert recency_factor(2015, "最新的增值税规定", current_year=2026) == 1.0
    assert recency_factor(None, "最新的增值税规定", current_year=2026) == 1.0


def test_recency_factor_monotonic_within_window():
    q = "现行出口退税政策"
    f2026 = recency_factor(2026, q, current_year=2026)
    f2025 = recency_factor(2025, q, current_year=2026)
    f2024 = recency_factor(2024, q, current_year=2026)
    assert f2026 > f2025 > f2024 > 1.0


class SchemaConnection:
    def __init__(self, values):
        self.values = list(values)
        self.calls = 0

    async def fetchval(self, sql, code):
        self.calls += 1
        return self.values.pop(0)


@pytest.mark.asyncio
async def test_schema_lookup_failure_is_fail_closed(monkeypatch):
    from logbook.engine import fact_engine

    fact_engine.invalidate_schema_cache("schema_failure_probe")

    async def fail_connect():
        raise RuntimeError("schema backend unavailable")

    monkeypatch.setattr(fact_engine.db, "connect", fail_connect)
    with pytest.raises(RuntimeError, match="schema backend unavailable"):
        await fact_engine.validate_payload_schema(
            "schema_failure_probe", {"ok": "value"}
        )


@pytest.mark.asyncio
async def test_schema_cache_expires_for_cross_process_updates(monkeypatch):
    from logbook.engine import fact_engine

    code = "schema_ttl_probe"
    monkeypatch.setenv("LOGBOOK_SCHEMA_CACHE_TTL", "0")
    fact_engine.invalidate_schema_cache(code)
    conn = SchemaConnection([
        json.dumps({
            "type": "object",
            "required": ["ok"],
            "properties": {"ok": {"type": "string"}},
        }),
        json.dumps({
            "type": "object",
            "required": ["next"],
            "properties": {"next": {"type": "string"}},
        }),
    ])

    await fact_engine.validate_payload_schema(code, {"ok": "value"}, conn=conn)
    with pytest.raises(ValueError, match="必填字段 'next' 缺失"):
        await fact_engine.validate_payload_schema(code, {"ok": "value"}, conn=conn)
    assert conn.calls == 2


@pytest.mark.asyncio
async def test_invalid_schema_json_is_fail_closed():
    from logbook.engine import fact_engine

    code = "schema_invalid_json_probe"
    fact_engine.invalidate_schema_cache(code)
    conn = SchemaConnection(["{not-json"])
    with pytest.raises(ValueError, match="不是合法 JSON"):
        await fact_engine.validate_payload_schema(code, {"ok": "value"}, conn=conn)


pytestmark_integration = pytest.mark.integration
PROJ = "l_a1_probe"
STRICT_DS = "l_a1_strict_schema"


@pytestmark_integration
@pytest.mark.asyncio
async def test_upsert_new_and_full_update_validate_schema():
    """F-SCHEMA-GAP: 新增与全量覆盖都必须执行 json_schema 校验。"""
    from logbook.db import db
    from logbook.engine import fact_engine
    from logbook.models import DataRecord

    schema = {
        "type": "object",
        "required": ["ok"],
        "properties": {"ok": {"type": "string", "minLength": 1}},
        "additionalProperties": False,
    }

    await db.connect()
    await db.ensure_project(PROJ)
    async with db._pool.acquire() as conn:
        await conn.execute("DELETE FROM shared.records WHERE project_id = $1", PROJ)
        await conn.execute(
            "INSERT INTO shared.datasets (code, name, category, field_schema, json_schema) "
            "VALUES ($1, $1, 'custom', '[]'::jsonb, $2::jsonb) "
            "ON CONFLICT (code) DO UPDATE SET json_schema = EXCLUDED.json_schema;",
            STRICT_DS,
            json.dumps(schema),
        )
    fact_engine.invalidate_schema_cache(STRICT_DS)

    try:
        with pytest.raises(ValueError, match="非法多余字段"):
            await db.upsert_record(
                DataRecord(
                    project_id=PROJ, dataset_code=STRICT_DS, doc_no="STRICT-1",
                    payload={"ok": "v1", "extra": "x"},
                )
            )

        rec = await db.upsert_record(
            DataRecord(project_id=PROJ, dataset_code=STRICT_DS, doc_no="STRICT-1", payload={"ok": "v1"})
        )
        assert rec["id"]

        with pytest.raises(ValueError, match="非法多余字段"):
            await db.upsert_record(
                DataRecord(
                    project_id=PROJ, dataset_code=STRICT_DS, doc_no="STRICT-1",
                    payload={"ok": "v1", "extra": "x"},
                )
            )
    finally:
        async with db._pool.acquire() as conn:
            await conn.execute("DELETE FROM shared.records WHERE project_id = $1", PROJ)
            await conn.execute("DELETE FROM shared.datasets WHERE code = $1", STRICT_DS)
        fact_engine.invalidate_schema_cache(STRICT_DS)


@pytestmark_integration
@pytest.mark.asyncio
async def test_bulk_upsert_enforces_schema_at_db_layer():
    """数据库批量入口也必须执行 Schema 校验，不能依赖 MCP 上层预检。"""
    from logbook.db import db
    from logbook.engine import fact_engine
    from logbook.models import DataRecord

    schema = {
        "type": "object",
        "required": ["ok"],
        "properties": {"ok": {"type": "string", "minLength": 1}},
        "additionalProperties": False,
    }
    await db.connect()
    await db.ensure_project(PROJ)
    async with db._pool.acquire() as conn:
        await conn.execute("DELETE FROM shared.records WHERE project_id = $1", PROJ)
        await conn.execute(
            "INSERT INTO shared.datasets (code, name, category, field_schema, json_schema) "
            "VALUES ($1, $1, 'custom', '[]'::jsonb, $2::jsonb) "
            "ON CONFLICT (code) DO UPDATE SET json_schema = EXCLUDED.json_schema;",
            STRICT_DS,
            json.dumps(schema),
        )
    fact_engine.invalidate_schema_cache(STRICT_DS)

    try:
        with pytest.raises(ValueError, match="非法多余字段"):
            await db.bulk_upsert_records([
                DataRecord(
                    project_id=PROJ,
                    dataset_code=STRICT_DS,
                    doc_no="BULK-STRICT-VALID",
                    payload={"ok": "valid"},
                ),
                DataRecord(
                    project_id=PROJ,
                    dataset_code=STRICT_DS,
                    doc_no="BULK-STRICT-1",
                    payload={"ok": "v1", "extra": "x"},
                )
            ])
        rows = await db.query_records(
            PROJ, dataset_code=STRICT_DS, doc_no="BULK-STRICT-1"
        )
        assert rows == []
        valid_rows = await db.query_records(
            PROJ, dataset_code=STRICT_DS, doc_no="BULK-STRICT-VALID"
        )
        assert valid_rows == []
    finally:
        async with db._pool.acquire() as conn:
            await conn.execute("DELETE FROM shared.records WHERE project_id = $1", PROJ)
            await conn.execute("DELETE FROM shared.datasets WHERE code = $1", STRICT_DS)
        fact_engine.invalidate_schema_cache(STRICT_DS)
