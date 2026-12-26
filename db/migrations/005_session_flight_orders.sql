ALTER TABLE sessions
    ADD COLUMN IF NOT EXISTS active_flight_orders integer NOT NULL DEFAULT 0
    CHECK (active_flight_orders >= 0);