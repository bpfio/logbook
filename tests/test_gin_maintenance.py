import pytest

import logbook.db as db_module
from logbook.db import Database


class _FakeConn:
    def __init__(self, pages=123, missing=()):
        self.calls = []
        self.pages = pages
        self.missing = set(missing)

    async def fetchval(self, sql, *args):
        self.calls.append((sql, args))
        if "to_regclass" in sql:
            return args[0] not in self.missing
        return self.pages


class _FakeDataConnection:
    def __init__(self, conn):
        self.conn = conn

    async def __aenter__(self):
        return self.conn, 0.0

    async def __aexit__(self, *exc):
        return False


def _patch_data_connection(monkeypatch, database, conn):
    async def fake_connect(*args, **kwargs):
        return None

    monkeypatch.setattr(database, "connect", fake_connect)
    monkeypatch.setattr(database, "_data_connection", lambda: _FakeDataConnection(conn))


@pytest.mark.asyncio
async def test_clean_gin_pending_lists_cleans_all_gin_indexes(monkeypatch):
    database = Database("postgresql://user@127.0.0.1/demo")
    conn = _FakeConn(pages=321)
    _patch_data_connection(monkeypatch, database, conn)

    result = await database.clean_gin_pending_lists()

    assert result == {
        "shared.idx_records_text_trgm": 321,
        "shared.idx_records_tsv": 321,
        "shared.idx_records_payload": 321,
    }
    clean_calls = [c for c in conn.calls if "gin_clean_pending_list" in c[0]]
    assert len(clean_calls) == 3


@pytest.mark.asyncio
async def test_clean_gin_pending_lists_skips_missing_index(monkeypatch):
    database = Database("postgresql://user@127.0.0.1/demo")
    conn = _FakeConn(pages=7, missing={"shared.idx_records_tsv"})
    _patch_data_connection(monkeypatch, database, conn)

    result = await database.clean_gin_pending_lists()

    assert "shared.idx_records_tsv" not in result
    assert result["shared.idx_records_text_trgm"] == 7


@pytest.mark.asyncio
async def test_bulk_executemany_timeout_suggests_clean_gin():
    class SlowConn:
        async def executemany(self, sql, params, timeout=None):
            raise TimeoutError()

    with pytest.raises(TimeoutError, match="clean-gin"):
        await db_module.bulk_executemany(SlowConn(), "INSERT", [(1,)])
