BEGIN;

-- 1. Strict idempotency per provider
ALTER TABLE orders
    ADD CONSTRAINT uq_orders_provider_client_order
    UNIQUE (provider_id, client_order_id);

-- 2. Prevent duplicate sequence numbers per provider+epoch
ALTER TABLE ledger_entries
    ADD CONSTRAINT uq_ledger_provider_epoch_seq
    UNIQUE (provider_id, mode_epoch, seq_id);

-- 3. Enforce append-only ledger (no UPDATE or DELETE)
CREATE OR REPLACE FUNCTION prevent_ledger_mutation()
RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'ledger_entries is append-only; % is forbidden', TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_ledger_no_update ON ledger_entries;
CREATE TRIGGER trg_ledger_no_update
    BEFORE UPDATE ON ledger_entries
    FOR EACH ROW
    EXECUTE FUNCTION prevent_ledger_mutation();

DROP TRIGGER IF EXISTS trg_ledger_no_delete ON ledger_entries;
CREATE TRIGGER trg_ledger_no_delete
    BEFORE DELETE ON ledger_entries
    FOR EACH ROW
    EXECUTE FUNCTION prevent_ledger_mutation();

-- 4. Guard against daily loss lock bypass on active state
CREATE OR REPLACE FUNCTION enforce_loss_lock_state()
RETURNS TRIGGER AS $$
BEGIN
    IF NEW.daily_loss_locked = TRUE AND NEW.state = 'ACTIVE_MONITORING' THEN
        RAISE EXCEPTION 'Cannot enter ACTIVE_MONITORING while daily_loss_locked is TRUE';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_session_loss_lock ON sessions;
CREATE TRIGGER trg_session_loss_lock
    BEFORE INSERT OR UPDATE ON sessions
    FOR EACH ROW
    EXECUTE FUNCTION enforce_loss_lock_state();

COMMIT;