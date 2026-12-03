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
        return {"id": 42, "status": "pending_integration", "warehouse_name": "Казань"}

    async def fetch(self, query, *args):
        self.fetch_calls.append((query, args))
        return [{"id": 42}]

    async def execute(self, query, *args):
        self.execute_calls.append((query, args))
        return "DELETE 1" if query.lstrip().startswith("DELETE") else "UPDATE 1"


class _FakePool:
    def __init__(self):
        self.connection = _FakeConnection()

    @asynccontextmanager
    async def acquire(self):
        yield self.connection


@pytest.mark.asyncio
async def test_create_request_persists_warehouse_and_autobook_consent():
    pool = _FakePool()
    repository = RequestRepository(pool)

    result = await repository.create_request(
        telegram_id=12345,
        username="seller",
        warehouse_id="507",
        warehouse_name="Казань",
        supply_type="box",
        date_mode="custom_dates",
        target_dates=["2026-12-01", "2026-12-03"],
        max_coefficient=4,
        protection_72h=True,
        autobook_consent_version="autobook-v1",
    )

    assert result["id"] == 42
    user_query, user_args = pool.connection.fetchval_calls[0]
    assert "ON CONFLICT (tg_id) DO UPDATE" in user_query
    assert user_args == (12345, "seller")
    request_query, request_args = pool.connection.fetchrow_calls[0]
    assert "mvp_requests" in request_query
    assert request_args == (
        9,
        "507",
        "Казань",
        "box",
        "custom_dates",
        '["2026-12-01", "2026-12-03"]',
        4,
        True,
        "autobook-v1",
    )
    assert "NOW()" in request_query
    assert "wb_warehouse_id" in request_query
    assert "wb_warehouse_name" in request_query
    assert "autobook_consent_at" in request_query


@pytest.mark.asyncio
async def test_list_requests_filters_by_telegram_user_and_limits_results():
    pool = _FakePool()
    repository = RequestRepository(pool)

    results = await repository.list_requests(telegram_id=12345, limit=10)

    query, args = pool.connection.fetch_calls[0]
    assert "WHERE u.tg_id = $1" in query
    assert "COALESCE(r.wb_warehouse_name, r.warehouse_id)" in query
    assert args == (12345, 10)
    assert results == [{"id": 42}]


@pytest.mark.asyncio
async def test_save_wb_token_upserts_credential_scoped_to_telegram_user():
    pool = _FakePool()
    repository = RequestRepository(pool)
    await repository.save_wb_api_token(
        telegram_id=12345,
        username="seller",
        encrypted_token=b"ciphertext",
        token_suffix="1234",
    )
    user_query, user_args = pool.connection.fetchval_calls[0]
    credential_query, credential_args = pool.connection.execute_calls[0]
    assert "users (tg_id, username)" in user_query
    assert "ON CONFLICT (tg_id)" in user_query
    assert "ON CONFLICT (user_id) DO UPDATE" in credential_query
    assert credential_args == (9, b"ciphertext", "1234")


@pytest.mark.asyncio
async def test_get_wb_token_is_scoped_to_telegram_user():
    pool = _FakePool()
    repository = RequestRepository(pool)
    await repository.get_wb_api_credential(12345)
    query, args = pool.connection.fetchrow_calls[0]
    assert "JOIN users AS u" in query
    assert "WHERE u.tg_id = $1" in query
    assert args == (12345,)


@pytest.mark.asyncio
async def test_delete_wb_token_is_scoped_to_telegram_user():
    pool = _FakePool()
    repository = RequestRepository(pool)
    assert await repository.delete_wb_api_token(12345)
    query, args = pool.connection.execute_calls[0]
    assert "DELETE FROM wb_api_credentials" in query
    assert "u.tg_id = $1" in query
    assert args == (12345,)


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


@pytest.mark.asyncio
async def test_create_request_rejects_unverified_or_missing_warehouse_data():
    repository = RequestRepository(_FakePool())

    with pytest.raises(ValueError, match="verified WB acceptance warehouse"):
        await repository.create_request(
            telegram_id=12345,
            username=None,
            warehouse_id="",
            warehouse_name="Казань",
            supply_type="box",
            date_mode="week",
            target_dates=[],
            max_coefficient=0,
            protection_72h=True,
            autobook_consent_version="autobook-v1",
        )


@pytest.mark.asyncio
async def test_get_deletable_request_is_scoped_to_owner_and_excludes_active():
    pool = _FakePool()
    repository = RequestRepository(pool)

    result = await repository.get_deletable_request(telegram_id=12345, request_id=42)

    query, args = pool.connection.fetchrow_calls[0]
    assert "u.tg_id = $1" in query
    assert "r.id = $2" in query
    assert "r.status <> 'active'" in query
    assert args == (12345, 42)
    assert result["status"] == "pending_integration"


@pytest.mark.asyncio
async def test_delete_request_is_scoped_to_owner_and_excludes_active():
    pool = _FakePool()
    repository = RequestRepository(pool)

    deleted = await repository.delete_request(telegram_id=12345, request_id=42)

    query, args = pool.connection.execute_calls[0]
    assert query.lstrip().startswith("DELETE FROM mvp_requests")
    assert "u.tg_id = $1" in query
    assert "r.id = $2" in query
    assert "r.status <> 'active'" in query
    assert args == (12345, 42)
    assert deleted is True


@pytest.mark.asyncio
async def test_delete_request_returns_false_when_no_owned_request_matches():
    pool = _FakePool()
    pool.connection.execute = _execute_no_rows
    repository = RequestRepository(pool)

    assert await repository.delete_request(telegram_id=999, request_id=42) is False


async def _execute_no_rows(query, *args):
    return "DELETE 0" if query.lstrip().startswith("DELETE") else "UPDATE 0"