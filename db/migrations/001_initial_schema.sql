BEGIN;

CREATE TABLE IF NOT EXISTS monthly_cycles (
    cycle_id           BIGSERIAL PRIMARY KEY,
    provider_id        VARCHAR(32) NOT NULL CHECK (provider_id IN ('paperview', 'binance_spot')),
    mode_epoch         INTEGER NOT NULL CHECK (mode_epoch >= 1),
    cycle_key          CHAR(7) NOT NULL, -- YYYY-MM
    cycle_timezone     VARCHAR(64) NOT NULL DEFAULT 'UTC',
    starting_balance   NUMERIC(28, 8) NOT NULL CHECK (starting_balance >= 0),
    realized_pnl       NUMERIC(28, 8) NOT NULL DEFAULT 0,
    fees_paid          NUMERIC(28, 8) NOT NULL DEFAULT 0 CHECK (fees_paid >= 0),
    trades_count       INTEGER NOT NULL DEFAULT 0 CHECK (trades_count >= 0),
    status             VARCHAR(16) NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'CLOSED')),
    opened_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    closed_at          TIMESTAMPTZ NULL,
    UNIQUE (provider_id, mode_epoch, cycle_key)
);

CREATE TABLE IF NOT EXISTS sessions (
    session_id           BIGSERIAL PRIMARY KEY,
    provider_id          VARCHAR(32) NOT NULL CHECK (provider_id IN ('paperview', 'binance_spot')),
    mode_epoch           INTEGER NOT NULL CHECK (mode_epoch >= 1),
    cycle_key            CHAR(7) NOT NULL,
    state                VARCHAR(32) NOT NULL CHECK (
        state IN (
            'DISARMED_IDLE',
            'ARMING_PENDING_ACK',
            'ACTIVE_MONITORING',
            'DEGRADED_STALE_HOLD',
            'RECONCILING_FLIGHT',
            'PAUSED_LIMIT_REACHED',
            'LOCKED_DAILY_LOSS',
            'KILLED_MANUAL'
        )
    ),
    base_amount          NUMERIC(28, 8) NOT NULL CHECK (base_amount > 0),
    daily_limit          INTEGER NOT NULL CHECK (daily_limit >= 1),
    trades_used          INTEGER NOT NULL DEFAULT 0 CHECK (trades_used >= 0),
    extra_limit_approved INTEGER NOT NULL DEFAULT 0 CHECK (extra_limit_approved >= 0),
    daily_realized_pnl   NUMERIC(28, 8) NOT NULL DEFAULT 0,
    daily_loss_locked    BOOLEAN NOT NULL DEFAULT FALSE,
    min_confidence       NUMERIC(5, 4) NOT NULL DEFAULT 0.7000 CHECK (min_confidence >= 0 AND min_confidence <= 1),
    session_version      BIGINT NOT NULL DEFAULT 1 CHECK (session_version >= 1),
    armed_at             TIMESTAMPTZ NULL,
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    FOREIGN KEY (provider_id, mode_epoch, cycle_key)
        REFERENCES monthly_cycles (provider_id, mode_epoch, cycle_key)
);

CREATE TABLE IF NOT EXISTS positions (
    position_id       BIGSERIAL PRIMARY KEY,
    session_id        BIGINT NOT NULL REFERENCES sessions(session_id),
    provider_id       VARCHAR(32) NOT NULL CHECK (provider_id IN ('paperview', 'binance_spot')),
    mode_epoch        INTEGER NOT NULL CHECK (mode_epoch >= 1),
    symbol            VARCHAR(24) NOT NULL,
    qty_open          NUMERIC(28, 8) NOT NULL DEFAULT 0 CHECK (qty_open >= 0),
    avg_entry_price   NUMERIC(28, 8) NOT NULL DEFAULT 0 CHECK (avg_entry_price >= 0),
    realized_pnl_cum  NUMERIC(28, 8) NOT NULL DEFAULT 0,
    status            VARCHAR(16) NOT NULL DEFAULT 'FLAT' CHECK (status IN ('FLAT', 'OPEN', 'RECONCILING')),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (provider_id, mode_epoch, symbol)
);

CREATE TABLE IF NOT EXISTS orders (
    order_id           BIGSERIAL PRIMARY KEY,
    client_order_id    UUID NOT NULL,
    exchange_order_id  VARCHAR(128) NULL,
    session_id         BIGINT NOT NULL REFERENCES sessions(session_id),
    provider_id        VARCHAR(32) NOT NULL CHECK (provider_id IN ('paperview', 'binance_spot')),
    mode_epoch         INTEGER NOT NULL CHECK (mode_epoch >= 1),
    cycle_key          CHAR(7) NOT NULL,
    symbol             VARCHAR(24) NOT NULL,
    side               VARCHAR(8) NOT NULL CHECK (side IN ('BUY', 'SELL')),
    selected_timeframe VARCHAR(16) NOT NULL,
    regime_tag         VARCHAR(32) NOT NULL,
    confidence_score   NUMERIC(5, 4) NOT NULL CHECK (confidence_score >= 0 AND confidence_score <= 1),
    expected_rr        NUMERIC(10, 4) NOT NULL DEFAULT 0,
    status             VARCHAR(24) NOT NULL CHECK (
        status IN (
            'SUBMITTING',
            'RECONCILING',
            'PARTIALLY_FILLED',
            'FILLED',
            'REJECTED',
            'CANCELED',
            'FAILED'
        )
    ),
    requested_qty      NUMERIC(28, 8) NOT NULL CHECK (requested_qty > 0),
    filled_qty         NUMERIC(28, 8) NOT NULL DEFAULT 0 CHECK (filled_qty >= 0),
    avg_fill_price     NUMERIC(28, 8) NOT NULL DEFAULT 0 CHECK (avg_fill_price >= 0),
    fee_paid           NUMERIC(28, 8) NOT NULL DEFAULT 0 CHECK (fee_paid >= 0),
    fill_model_version VARCHAR(32) NULL,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    reconciled_at      TIMESTAMPTZ NULL
);

CREATE TABLE IF NOT EXISTS ledger_entries (
    entry_id       BIGSERIAL PRIMARY KEY,
    session_id     BIGINT NOT NULL REFERENCES sessions(session_id),
    provider_id    VARCHAR(32) NOT NULL CHECK (provider_id IN ('paperview', 'binance_spot')),
    mode_epoch     INTEGER NOT NULL CHECK (mode_epoch >= 1),
    cycle_key      CHAR(7) NOT NULL,
    entry_type     VARCHAR(24) NOT NULL CHECK (
        entry_type IN (
            'DEPOSIT',
            'TRADE_DEBIT',
            'TRADE_CREDIT',
            'FEE',
            'SLIPPAGE_ADJ',
            'ADJUSTMENT',
            'LOCK_EVENT'
        )
    ),
    amount         NUMERIC(28, 8) NOT NULL,
    balance_after  NUMERIC(28, 8) NOT NULL CHECK (balance_after >= 0),
    server_ts      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    seq_id         BIGINT NOT NULL CHECK (seq_id >= 1)
);

CREATE TABLE IF NOT EXISTS reconciliation_runs (
    run_id        BIGSERIAL PRIMARY KEY,
    session_id    BIGINT NOT NULL REFERENCES sessions(session_id),
    provider_id   VARCHAR(32) NOT NULL CHECK (provider_id IN ('paperview', 'binance_spot')),
    mode_epoch    INTEGER NOT NULL CHECK (mode_epoch >= 1),
    disconnect_ts TIMESTAMPTZ NULL,
    reconnect_ts  TIMESTAMPTZ NULL,
    stale_age_ms  BIGINT NOT NULL DEFAULT 0 CHECK (stale_age_ms >= 0),
    outcome       VARCHAR(32) NOT NULL CHECK (
        outcome IN ('MATCHED', 'PARTIAL_FILL_SYNCED', 'EPOCH_CONFLICT', 'KILL_SWITCH', 'FAILED')
    ),
    server_ts     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS audit_events (
    event_id    BIGSERIAL PRIMARY KEY,
    session_id  BIGINT NULL REFERENCES sessions(session_id),
    provider_id VARCHAR(32) NOT NULL CHECK (provider_id IN ('paperview', 'binance_spot')),
    mode_epoch  INTEGER NOT NULL CHECK (mode_epoch >= 1),
    event_type  VARCHAR(40) NOT NULL,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    server_ts   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

COMMIT;