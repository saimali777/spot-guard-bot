CREATE TABLE IF NOT EXISTS order_idempotency (
    mode_epoch integer NOT NULL,
    idempotency_key text NOT NULL,
    client_order_id uuid NOT NULL,
    response_json jsonb NOT NULL,
    created_at timestamp with time zone NOT NULL DEFAULT now(),
    PRIMARY KEY (mode_epoch, idempotency_key)
);
