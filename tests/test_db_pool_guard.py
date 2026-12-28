import asyncio

import pytest

import logbook.db as db_module
from logbook.db import Database


@pytest.mark.asyncio
async def test_write_gate_limits_concurrent_writers(monkeypatch):
    monkeypatch.setattr(db_module, "BULK_WRITE_CONCURRENCY", 1)
    monkeypatch.setattr(db_module, "BULK_QUEUE_TIMEOUT", 1.0)
    database = Database("postgresql://user@127.0.0.1/demo")
    active = peak = 0

    async def worker():
        nonlocal active, peak
        async with database._write_gate():
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.02)
            active -= 1

    await asyncio.gather(*(worker() for _ in range(4)))
    assert peak == 1


@pytest.mark.asyncio
async def test_write_gate_queue_timeout_is_descriptive(monkeypatch):
    monkeypatch.setattr(db_module, "BULK_WRITE_CONCURRENCY", 1)
    monkeypatch.setattr(db_module, "BULK_QUEUE_TIMEOUT", 0.05)
    database = Database("postgresql://user@127.0.0.1/demo")
    semaphore = database._get_write_semaphore()
    await semaphore.acquire()
    try:
        with pytest.raises(TimeoutError, match="数据库写入队列等待超过"):
            async with database._write_gate():
                pass
    finally:
        semaphore.release()


@pytest.mark.asyncio
async def test_pool_acquire_timeout_is_descriptive(monkeypatch):
    monkeypatch.setattr(db_module, "POOL_ACQUIRE_TIMEOUT", 0.01)
    database = Database("postgresql://user@127.0.0.1/demo")

    class TimedOutPool:
        async def acquire(self, *, timeout=None):
            await asyncio.sleep(0.02)
            raise TimeoutError()

        async def release(self, conn):
            return None

    database._pool = TimedOutPool()
    with pytest.raises(TimeoutError, match="数据库连接池等待超过"):
        async with database._data_connection():
            pass
