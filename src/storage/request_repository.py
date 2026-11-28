import json

import asyncpg


class RequestRepository:
    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool

    async def create_request(
        self,
        *,
        telegram_id: int,
        username: str | None,
        booking_mode: str,
        warehouse_id: str,
        supply_type: str,
        date_mode: str,
        target_dates: list[str],
        max_coefficient: int,
        protection_72h: bool,
    ) -> asyncpg.Record:
        async with self._pool.acquire() as conn:
            async with conn.transaction():
                user_id = await conn.fetchval(
                    """
                    INSERT INTO users (tg_id, username)
                    VALUES ($1, $2)
                    ON CONFLICT (tg_id) DO UPDATE
                    SET username = EXCLUDED.username, updated_at = NOW()
                    RETURNING id
                    """,
                    telegram_id,
                    username,
                )
                return await conn.fetchrow(
                    """
                    INSERT INTO mvp_requests (
                        user_id, booking_mode, warehouse_id, supply_type, date_mode,
                        target_dates, max_coefficient, protection_72h
                    )
                    VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7, $8)
                    RETURNING id, booking_mode, warehouse_id, supply_type, date_mode,
                              target_dates, max_coefficient, protection_72h, status, created_at
                    """,
                    user_id,
                    booking_mode,
                    warehouse_id,
                    supply_type,
                    date_mode,
                    json.dumps(target_dates),
                    max_coefficient,
                    protection_72h,
                )

    async def list_requests(self, telegram_id: int, limit: int = 20) -> list[asyncpg.Record]:
        async with self._pool.acquire() as conn:
            return await conn.fetch(
                """
                SELECT r.id, r.booking_mode, r.warehouse_id, r.supply_type,
                       r.date_mode, r.max_coefficient, r.status, r.created_at
                FROM mvp_requests AS r
                JOIN users AS u ON u.id = r.user_id
                WHERE u.tg_id = $1
                ORDER BY r.created_at DESC
                LIMIT $2
                """,
                telegram_id,
                limit,
            )

    async def cancel_request(self, telegram_id: int, request_id: int) -> bool:
        async with self._pool.acquire() as conn:
            result = await conn.execute(
                """
                UPDATE mvp_requests AS r
                SET status = 'cancelled', updated_at = NOW()
                FROM users AS u
                WHERE r.user_id = u.id AND u.tg_id = $1 AND r.id = $2
                  AND r.status IN ('pending_integration', 'active')
                """,
                telegram_id,
                request_id,
            )
        return result == "UPDATE 1"