-- Поля для будущего справочника WB. Старые свободные названия складов
-- намеренно не переинтерпретируются как официальные идентификаторы WB.
ALTER TABLE mvp_requests
    ADD COLUMN IF NOT EXISTS wb_warehouse_id TEXT,
    ADD COLUMN IF NOT EXISTS wb_warehouse_name TEXT,
    ADD COLUMN IF NOT EXISTS autobook_consent_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS autobook_consent_version TEXT;

ALTER TABLE mvp_requests
    ADD CONSTRAINT chk_mvp_autobook_consent_pair
    CHECK (
        (autobook_consent_at IS NULL AND autobook_consent_version IS NULL)
        OR
        (autobook_consent_at IS NOT NULL AND autobook_consent_version IS NOT NULL)
    );

CREATE INDEX IF NOT EXISTS idx_mvp_requests_wb_warehouse
    ON mvp_requests(wb_warehouse_id)
    WHERE wb_warehouse_id IS NOT NULL;