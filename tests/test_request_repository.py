from contextlib import asynccontextmanager

import pytest

from storage.request_repository import RequestRepository


class _FakeConnection:
    def __init__(self):
        self.fetchval_calls = []
        self.fetchrow_calls = []
        self.fetch_calls = []
        self.execute_calls = []

    @asynccontextmanager
    async def transaction(self):
        yield

    async def fetchval(self, query, *args):
        self.fetchval_calls.append((query, args))
        return 9

    async def fetchrow(self, query, *args):
        self.fetchrow_calls.append((query, args))
        return {"id": 42, "status": "pending_integration"}

    async def fetch(self, query, *args):
        self.fetch_calls.append((query, args))
        return [{"id": 42}]

    async def execute(self, query, *args):
        self.execute_calls.append((query, args))
        return "UPDATE 1"


class _FakePool:
    def __init__(self):
        self.connection = _FakeConnection()

    @asynccontextmanager
    async def acquire(self):
        yield self.connection


@pytest.mark.asyncio
async def test_create_request_saves_selected_mode_and_json_dates():
    pool = _FakePool()
    repository = RequestRepository(pool)

    result = await repository.create_request(
        telegram_id=12345,
        username="seller",
        booking_mode="autobook",
        warehouse_id="kazan",
        supply_type="box",
        date_mode="custom_dates",
        target_dates=["2026-12-01", "2026-12-03"],
        max_coefficient=4,
        protection_72h=True,
    )

    assert result["id"] == 42
    user_query, user_args = pool.connection.fetchval_calls[0]
    assert "ON CONFLICT (tg_id) DO UPDATE" in user_query
    assert user_args == (12345, "seller")
    request_query, request_args = pool.connection.fetchrow_calls[0]
    assert "mvp_requests" in request_query
    assert request_args == (
        9,
        "autobook",
        "kazan",
        "box",
        "custom_dates",
        '["2026-12-01", "2026-12-03"]',
        4,
        True,
    )


@pytest.mark.asyncio
async def test_list_requests_filters_by_telegram_user_and_limits_results():
    pool = _FakePool()
    repository = RequestRepository(pool)

    results = await repository.list_requests(telegram_id=12345, limit=10)

    query, args = pool.connection.fetch_calls[0]
    assert "WHERE u.tg_id = $1" in query
    assert args == (12345, 10)
    assert results == [{"id": 42}]


@pytest.mark.asyncio
async def test_cancel_request_is_scoped_to_owner_and_pending_status():
    pool = _FakePool()
    repository = RequestRepository(pool)

    cancelled = await repository.cancel_request(telegram_id=12345, request_id=42)

    query, args = pool.connection.execute_calls[0]
    assert "u.tg_id = $1" in query
    assert "r.id = $2" in query
    assert "r.status IN ('pending_integration', 'active')" in query
    assert args == (12345, 42)
    assert cancelled is True


@pytest.mark.asyncio
async def test_cancel_request_returns_false_when_update_did_not_match():
    pool = _FakePool()
    pool.connection.execute = _execute_no_rows
    repository = RequestRepository(pool)

    assert await repository.cancel_request(telegram_id=12345, request_id=404) is False


async def _execute_no_rows(query, *args):
    return "UPDATE 0"