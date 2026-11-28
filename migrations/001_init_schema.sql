-- Пользователи бота
CREATE TABLE users (
    id BIGSERIAL PRIMARY KEY,
    tg_id BIGINT NOT NULL UNIQUE,
    username TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Сессии авторизации в кабинетах WB
CREATE TABLE wb_sessions (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    phone_masked TEXT NOT NULL,
    encrypted_session_data BYTEA, -- хранить зашифрованным (AES-256-GCM / KMS)
    status TEXT NOT NULL CHECK (status IN (
        'pending_captcha',
        'pending_sms',
        'pending_2fa',
        'active',
        'expired',
        'banned',
        'logged_out'
    )),
    cooldown_until TIMESTAMPTZ,
    last_checked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_wb_sessions_user_id ON wb_sessions(user_id);

-- Кабинеты продавца (ИП / ООО)
CREATE TABLE wb_cabinets (
    id BIGSERIAL PRIMARY KEY,
    wb_session_id BIGINT NOT NULL REFERENCES wb_sessions(id) ON DELETE CASCADE,
    external_id TEXT NOT NULL,
    title TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (wb_session_id, external_id)
);

-- Подписки пользователей (например, на 30 дней)
CREATE TABLE subscriptions (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TIMESTAMPTZ NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('active', 'expired')),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_subscriptions_user_expires ON subscriptions(user_id, expires_at DESC);

-- Балансы автоброней (с разделением на доступный остаток и резерв)
CREATE TABLE balances (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    autobooking_available INTEGER NOT NULL DEFAULT 0 CHECK (autobooking_available >= 0),
    autobooking_reserved INTEGER NOT NULL DEFAULT 0 CHECK (autobooking_reserved >= 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Журнал всех движений баланса (аудит и идемпотентность)
CREATE TABLE balance_ledger (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    resource_type TEXT NOT NULL CHECK (resource_type IN ('autobooking')),
    operation TEXT NOT NULL CHECK (operation IN ('topup', 'reserve', 'consume', 'release')),
    delta_available INTEGER NOT NULL DEFAULT 0,
    delta_reserved INTEGER NOT NULL DEFAULT 0,
    reference_type TEXT NOT NULL CHECK (reference_type IN (
        'payment',
        'autobooking_request',
        'manual'
    )),
    reference_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_ledger_non_zero CHECK (delta_available <> 0 OR delta_reserved <> 0)
);

CREATE INDEX idx_balance_ledger_user_created ON balance_ledger(user_id, created_at DESC);

-- Платежи (ЮKassa)
CREATE TABLE payments (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider TEXT NOT NULL DEFAULT 'yookassa',
    external_payment_id TEXT NOT NULL UNIQUE,
    payment_mode TEXT NOT NULL CHECK (payment_mode IN ('standard', 'link')),
    email TEXT,
    product_type TEXT NOT NULL CHECK (product_type IN (
        'subscription_30d',
        'autobooking_pack'
    )),
    product_amount INTEGER NOT NULL DEFAULT 0 CHECK (product_amount >= 0),
    amount_rub NUMERIC(12, 2) NOT NULL CHECK (amount_rub > 0),
    status TEXT NOT NULL CHECK (status IN ('pending', 'succeeded', 'canceled', 'failed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    paid_at TIMESTAMPTZ
);

-- Заявки на автобронирование поставок по черновикам
CREATE TABLE autobooking_requests (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    wb_cabinet_id BIGINT NOT NULL REFERENCES wb_cabinets(id) ON DELETE RESTRICT,
    draft_external_id TEXT NOT NULL,
    draft_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
    warehouse_id TEXT NOT NULL,
    transit_warehouse_id TEXT,
    supply_type TEXT NOT NULL CHECK (supply_type IN ('box', 'monopallet', 'supersafe')),
    date_mode TEXT NOT NULL CHECK (date_mode IN ('week', 'month', 'custom_dates', 'custom_period')),
    target_dates JSONB NOT NULL DEFAULT '[]'::jsonb,
    max_coefficient INTEGER NOT NULL CHECK (max_coefficient >= 0 AND max_coefficient <= 20),
    protection_72h BOOLEAN NOT NULL DEFAULT TRUE,
    reserved_units INTEGER NOT NULL DEFAULT 0 CHECK (reserved_units >= 0),
    consumed_units INTEGER NOT NULL DEFAULT 0 CHECK (consumed_units >= 0),
    status TEXT NOT NULL CHECK (status IN ('active', 'completed', 'cancelled', 'expired', 'error')),
    expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT chk_autobooking_units CHECK (consumed_units <= reserved_units)
);

CREATE INDEX idx_autobooking_active ON autobooking_requests(status, warehouse_id)
    WHERE status = 'active';

-- Заявки на поиск таймслотов
CREATE TABLE slot_search_requests (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    warehouse_id TEXT NOT NULL,
    supply_type TEXT NOT NULL CHECK (supply_type IN ('box', 'monopallet', 'supersafe')),
    date_mode TEXT NOT NULL CHECK (date_mode IN ('week', 'month', 'custom_dates', 'custom_period')),
    target_dates JSONB NOT NULL DEFAULT '[]'::jsonb,
    max_coefficient INTEGER NOT NULL CHECK (max_coefficient >= 0 AND max_coefficient <= 20),
    status TEXT NOT NULL CHECK (status IN ('active', 'completed', 'cancelled', 'expired')),
    expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_slot_search_active ON slot_search_requests(status, warehouse_id)
    WHERE status = 'active';

-- История отработки заявок (чтобы не спамить в чат холостыми проверками)
CREATE TABLE request_logs (
    id BIGSERIAL PRIMARY KEY,
    request_type TEXT NOT NULL CHECK (request_type IN ('autobooking', 'slot_search')),
    request_id BIGINT NOT NULL,
    level TEXT NOT NULL CHECK (level IN ('info', 'warn', 'error', 'success')),
    message TEXT NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_request_logs_lookup ON request_logs(request_type, request_id, created_at DESC);
