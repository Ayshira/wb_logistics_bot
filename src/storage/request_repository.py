import json

import asyncpg


class RequestRepository:
    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool

    async def save_wb_api_token(
        self,
        *,
        telegram_id: int,
        username: str | None,
        encrypted_token: bytes,
        token_suffix: str,
    ) -> None:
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
                await conn.execute(
                    """
                    INSERT INTO wb_api_credentials (user_id, encrypted_token, token_suffix)
                    VALUES ($1, $2, $3)
                    ON CONFLICT (user_id) DO UPDATE SET
                        encrypted_token = EXCLUDED.encrypted_token,
                        token_suffix = EXCLUDED.token_suffix,
                        updated_at = NOW()
                    """,
                    user_id,
                    encrypted_token,
                    token_suffix,
                )

    async def get_wb_api_credential(self, telegram_id: int) -> asyncpg.Record | None:
        async with self._pool.acquire() as conn:
            return await conn.fetchrow(
                """
                SELECT c.encrypted_token, c.token_suffix
                FROM wb_api_credentials AS c
                JOIN users AS u ON u.id = c.user_id
                WHERE u.tg_id = $1
                """,
                telegram_id,
            )

    async def delete_wb_api_token(self, telegram_id: int) -> bool:
        async with self._pool.acquire() as conn:
            result = await conn.execute(
                """
                DELETE FROM wb_api_credentials AS c
                USING users AS u
                WHERE c.user_id = u.id AND u.tg_id = $1
                """,
                telegram_id,
            )
        return result == "DELETE 1"

    async def create_request(
        self,
        *,
        telegram_id: int,
        username: str | None,
        warehouse_id: str,
        warehouse_name: str,
        supply_type: str,
        date_mode: str,
        target_dates: list[str],
        max_coefficient: int,
        protection_72h: bool,
        autobook_consent_version: str,
    ) -> asyncpg.Record:
        if not warehouse_id.strip() or not warehouse_name.strip():
            raise ValueError("A verified WB acceptance warehouse ID and name are required")
        if not autobook_consent_version.strip():
            raise ValueError("Explicit autobooking consent version is required")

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
                        user_id, booking_mode, warehouse_id, wb_warehouse_id,
                        wb_warehouse_name, supply_type, date_mode, target_dates,
                        max_coefficient, protection_72h, autobook_consent_at,
                        autobook_consent_version
                    )
                    VALUES ($1, 'autobook', $2, $2, $3, $4, $5, $6::jsonb,
                            $7, $8, NOW(), $9)
                    RETURNING id, booking_mode, warehouse_id, wb_warehouse_id,
                              wb_warehouse_name, supply_type, date_mode, target_dates,
                              max_coefficient, protection_72h, autobook_consent_at,
                              autobook_consent_version, status, created_at
                    """,
                    user_id,
                    warehouse_id,
                    warehouse_name,
                    supply_type,
                    date_mode,
                    json.dumps(target_dates),
                    max_coefficient,
                    protection_72h,
                    autobook_consent_version,
                )

    async def list_requests(self, telegram_id: int, limit: int = 20) -> list[asyncpg.Record]:
        async with self._pool.acquire() as conn:
            return await conn.fetch(
                """
                SELECT r.id, r.booking_mode, r.warehouse_id,
                       COALESCE(r.wb_warehouse_name, r.warehouse_id) AS warehouse_name,
                       r.supply_type,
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

    async def get_deletable_request(
        self, telegram_id: int, request_id: int
    ) -> asyncpg.Record | None:
        async with self._pool.acquire() as conn:
            return await conn.fetchrow(
                """
                SELECT r.id, r.status,
                       COALESCE(r.wb_warehouse_name, r.warehouse_id) AS warehouse_name
                FROM mvp_requests AS r
                JOIN users AS u ON u.id = r.user_id
                WHERE u.tg_id = $1 AND r.id = $2 AND r.status <> 'active'
                """,
                telegram_id,
                request_id,
            )

    async def delete_request(self, telegram_id: int, request_id: int) -> bool:
        """Permanently delete an owned, non-active request after user confirmation."""
        async with self._pool.acquire() as conn:
            result = await conn.execute(
                """
                DELETE FROM mvp_requests AS r
                USING users AS u
                WHERE r.user_id = u.id AND u.tg_id = $1 AND r.id = $2
                  AND r.status <> 'active'
                RETURNING r.id
                """,
                telegram_id,
                request_id,
            )
        return result.startswith("DELETE ") and result != "DELETE 0"