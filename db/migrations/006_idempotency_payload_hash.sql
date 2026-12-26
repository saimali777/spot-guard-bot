ALTER TABLE order_idempotency
    ADD COLUMN IF NOT EXISTS payload_hash text;

CREATE INDEX IF NOT EXISTS idx_order_idempotency_epoch_key
    ON order_idempotency (mode_epoch, idempotency_key);
