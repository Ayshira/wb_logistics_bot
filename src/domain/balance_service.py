from dataclasses import dataclass
from enum import Enum
import asyncpg


class ResourceType(str, Enum):
    AUTOBOOKING = "autobooking"


class InsufficientBalanceError(Exception):
    """Недостаточно доступных единиц на балансе."""


class InvalidReservationOperationError(Exception):
    """Некорректное количество или состояние резерва."""


@dataclass(frozen=True)
class BalanceMutation:
    user_id: int
    resource_type: ResourceType
    amount: int
    reference_type: str
    reference_id: str
    idempotency_key: str


_COLUMN_MAP = {
    ResourceType.AUTOBOOKING: ("autobooking_available", "autobooking_reserved"),
}


async def _get_locked_balance(conn: asyncpg.Connection, user_id: int) -> asyncpg.Record:
    row = await conn.fetchrow(
        """
        SELECT
            user_id,
            autobooking_available,
            autobooking_reserved
        FROM balances
        WHERE user_id = $1
        FOR UPDATE
        """,
        user_id,
    )
    if row is None:
        await conn.execute(
            """
            INSERT INTO balances (user_id)
            VALUES ($1)
            ON CONFLICT (user_id) DO NOTHING
            """,
            user_id,
        )
        row = await conn.fetchrow(
            """
            SELECT
                user_id,
                autobooking_available,
                autobooking_reserved
            FROM balances
            WHERE user_id = $1
            FOR UPDATE
            """,
            user_id,
        )
    return row


async def _write_ledger_if_new(
    conn: asyncpg.Connection,
    mutation: BalanceMutation,
    operation: str,
    delta_available: int,
    delta_reserved: int,
) -> bool:
    inserted = await conn.fetchval(
        """
        INSERT INTO balance_ledger (
            user_id,
            resource_type,
            operation,
            delta_available,
            delta_reserved,
            reference_type,
            reference_id,
            idempotency_key
        )
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
        ON CONFLICT (idempotency_key) DO NOTHING
        RETURNING id
        """,
        mutation.user_id,
        mutation.resource_type.value,
        operation,
        delta_available,
        delta_reserved,
        mutation.reference_type,
        mutation.reference_id,
        mutation.idempotency_key,
    )
    return inserted is not None


async def topup_balance(conn: asyncpg.Connection, mutation: BalanceMutation) -> None:
    if mutation.amount <= 0:
        raise InvalidReservationOperationError("Amount must be positive")

    avail_col, _ = _COLUMN_MAP[mutation.resource_type]

    async with conn.transaction():
        row = await _get_locked_balance(conn, mutation.user_id)
        applied = await _write_ledger_if_new(
            conn, mutation, operation="topup", delta_available=mutation.amount, delta_reserved=0
        )
        if not applied:
            return

        new_available = row[avail_col] + mutation.amount
        await conn.execute(
            f"""
            UPDATE balances
            SET {avail_col} = $2, updated_at = NOW()
            WHERE user_id = $1
            """,
            mutation.user_id,
            new_available,
        )


async def reserve_balance(conn: asyncpg.Connection, mutation: BalanceMutation) -> None:
    if mutation.amount <= 0:
        raise InvalidReservationOperationError("Amount must be positive")

    avail_col, res_col = _COLUMN_MAP[mutation.resource_type]

    async with conn.transaction():
        row = await _get_locked_balance(conn, mutation.user_id)
        applied = await _write_ledger_if_new(
            conn,
            mutation,
            operation="reserve",
            delta_available=-mutation.amount,
            delta_reserved=mutation.amount,
        )
        if not applied:
            return

        if row[avail_col] < mutation.amount:
            raise InsufficientBalanceError("Not enough available units to reserve")

        await conn.execute(
            f"""
            UPDATE balances
            SET
                {avail_col} = {avail_col} - $2,
                {res_col} = {res_col} + $2,
                updated_at = NOW()
            WHERE user_id = $1
            """,
            mutation.user_id,
            mutation.amount,
        )


async def consume_reserved_balance(conn: asyncpg.Connection, mutation: BalanceMutation) -> None:
    if mutation.amount <= 0:
        raise InvalidReservationOperationError("Amount must be positive")

    _, res_col = _COLUMN_MAP[mutation.resource_type]

    async with conn.transaction():
        row = await _get_locked_balance(conn, mutation.user_id)
        applied = await _write_ledger_if_new(
            conn,
            mutation,
            operation="consume",
            delta_available=0,
            delta_reserved=-mutation.amount,
        )
        if not applied:
            return

        if row[res_col] < mutation.amount:
            raise InvalidReservationOperationError("Not enough reserved units to consume")

        await conn.execute(
            f"""
            UPDATE balances
            SET {res_col} = {res_col} - $2, updated_at = NOW()
            WHERE user_id = $1
            """,
            mutation.user_id,
            mutation.amount,
        )


async def release_reserved_balance(conn: asyncpg.Connection, mutation: BalanceMutation) -> None:
    if mutation.amount <= 0:
        raise InvalidReservationOperationError("Amount must be positive")

    avail_col, res_col = _COLUMN_MAP[mutation.resource_type]

    async with conn.transaction():
        row = await _get_locked_balance(conn, mutation.user_id)
        applied = await _write_ledger_if_new(
            conn,
            mutation,
            operation="release",
            delta_available=mutation.amount,
            delta_reserved=-mutation.amount,
        )
        if not applied:
            return

        if row[res_col] < mutation.amount:
            raise InvalidReservationOperationError("Cannot release more than reserved")

        await conn.execute(
            f"""
            UPDATE balances
            SET
                {avail_col} = {avail_col} + $2,
                {res_col} = {res_col} - $2,
                updated_at = NOW()
            WHERE user_id = $1
            """,
            mutation.user_id,
            mutation.amount,
        )
