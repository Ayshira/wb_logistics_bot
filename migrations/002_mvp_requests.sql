-- Унифицированные заявки MVP: режим поиска выбирает сам пользователь.
CREATE TABLE IF NOT EXISTS mvp_requests (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    booking_mode TEXT NOT NULL CHECK (booking_mode IN ('search', 'autobook')),
    warehouse_id TEXT NOT NULL,
    supply_type TEXT NOT NULL CHECK (supply_type IN ('box', 'monopallet', 'supersafe')),
    date_mode TEXT NOT NULL CHECK (date_mode IN ('week', 'month', 'custom_dates', 'custom_period')),
    target_dates JSONB NOT NULL DEFAULT '[]'::jsonb,
    max_coefficient INTEGER NOT NULL CHECK (max_coefficient BETWEEN 0 AND 20),
    protection_72h BOOLEAN NOT NULL DEFAULT TRUE,
    status TEXT NOT NULL DEFAULT 'pending_integration'
        CHECK (status IN ('pending_integration', 'active', 'completed', 'cancelled', 'error')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()


    
);

CREATE INDEX IF NOT EXISTS idx_mvp_requests_user_created
    ON mvp_requests(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_mvp_requests_pending
    ON mvp_requests(status, created_at)
    WHERE status IN ('pending_integration', 'active');