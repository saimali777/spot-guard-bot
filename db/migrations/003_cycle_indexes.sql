BEGIN;

CREATE INDEX IF NOT EXISTS idx_cycles_lookup
    ON monthly_cycles (provider_id, mode_epoch, cycle_key DESC);

CREATE INDEX IF NOT EXISTS idx_sessions_provider_epoch_cycle
    ON sessions (provider_id, mode_epoch, cycle_key, updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_orders_provider_epoch_cycle
    ON orders (provider_id, mode_epoch, cycle_key, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_ledger_provider_epoch_cycle
    ON ledger_entries (provider_id, mode_epoch, cycle_key, seq_id DESC);

CREATE INDEX IF NOT EXISTS idx_reconcile_session_ts
    ON reconciliation_runs (session_id, server_ts DESC);

CREATE INDEX IF NOT EXISTS idx_audit_provider_epoch_ts
    ON audit_events (provider_id, mode_epoch, server_ts DESC);

COMMIT;