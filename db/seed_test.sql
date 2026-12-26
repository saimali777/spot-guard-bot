INSERT INTO monthly_cycles (provider_id, mode_epoch, cycle_key, starting_balance, status)
VALUES ('paperview', 1, '2026-12', 10000, 'OPEN')
ON CONFLICT (provider_id, mode_epoch, cycle_key) DO NOTHING;

INSERT INTO sessions (
    session_id, provider_id, mode_epoch, cycle_key, state,
    base_amount, daily_limit
)
VALUES (
    1, 'paperview', 1, '2026-12', 'DISARMED_IDLE',
    1000, 5
)
ON CONFLICT (session_id) DO NOTHING;
