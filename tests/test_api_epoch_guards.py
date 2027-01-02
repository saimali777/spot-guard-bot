from uuid import uuid4

from fastapi.testclient import TestClient

from api import dependencies
from api.main import app


def _reset_runtime() -> None:
    import os

    import psycopg

    dsn = os.environ.get("DATABASE_URL")
    if dsn:
        with psycopg.connect(dsn) as conn:
            conn.execute("DELETE FROM order_idempotency")
            conn.execute("""
                UPDATE sessions
                SET provider_id = 'paperview',
                    mode_epoch = 1,
                    cycle_key = '2026-12',
                    state = 'DISARMED_IDLE',
                    trades_used = 0,
                    extra_limit_approved = 0,
                    daily_realized_pnl = 0,
                    daily_loss_locked = false,
                    active_flight_orders = 0,
                    session_version = 1
                WHERE session_id = 1
                """)
            conn.execute("""
                UPDATE monthly_cycles
                SET starting_balance = 10000, status = 'OPEN'
                WHERE provider_id = 'paperview' AND mode_epoch = 1 AND cycle_key = '2026-12'
                """)
            conn.commit()
    dependencies.RUNTIME = dependencies.create_default_runtime()


def test_api_epoch_conflict_and_kill_reset_flow():
    _reset_runtime()
    client = TestClient(app)

    # Wrong epoch must fail with 409
    bad_arm = client.post(
        "/session/arm", json={"provider_id": "paperview", "mode_epoch": 99}
    )
    assert bad_arm.status_code == 409
    assert bad_arm.json()["detail"]["code"] == "EPOCH_CONFLICT"

    # Arm -> Kill -> Direct Re-arm must fail (422) -> Reset -> Re-arm ok
    assert (
        client.post(
            "/session/arm", json={"provider_id": "paperview", "mode_epoch": 1}
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/session/kill", json={"provider_id": "paperview", "mode_epoch": 1}
        ).status_code
        == 200
    )

    bypass_arm = client.post(
        "/session/arm", json={"provider_id": "paperview", "mode_epoch": 1}
    )
    assert bypass_arm.status_code == 422

    assert (
        client.post(
            "/session/reset-killed", json={"provider_id": "paperview", "mode_epoch": 1}
        ).status_code
        == 200
    )
    re_arm = client.post(
        "/session/arm", json={"provider_id": "paperview", "mode_epoch": 1}
    )
    assert re_arm.status_code == 200
    assert re_arm.json()["state"] == "ACTIVE_MONITORING"


def test_api_order_idempotency_and_stale_gate():
    _reset_runtime()
    client = TestClient(app)

    assert (
        client.post(
            "/session/arm", json={"provider_id": "paperview", "mode_epoch": 1}
        ).status_code
        == 200
    )

    idem = str(uuid4())
    body = {
        "provider_id": "paperview",
        "mode_epoch": 1,
        "client_order_id": str(uuid4()),
        "symbol": "BTCUSDT",
        "side": "BUY",
        "qty": "0.01",
        "ref_price": "50000",
        "selected_timeframe": "1h",
        "regime_tag": "TREND",
        "confidence_score": "0.85",
        "expected_rr": "1.8",
        "tick_age_ms": 200,
    }
    headers = {"Idempotency-Key": idem}

    first = client.post("/orders/submit", json=body, headers=headers)
    second = client.post("/orders/submit", json=body, headers=headers)

    assert first.status_code == 200
    assert first.json()["accepted"] is True
    assert second.status_code == 200
    assert second.json()["exchange_order_id"] == first.json()["exchange_order_id"]
    assert second.json()["session"]["trades_used"] == 1

    stale_body = {**body, "client_order_id": str(uuid4()), "tick_age_ms": 10_000}
    stale = client.post(
        "/orders/submit", json=stale_body, headers={"Idempotency-Key": str(uuid4())}
    )
    assert stale.status_code == 200
    assert stale.json()["accepted"] is False
    assert stale.json()["code"] == "STALE_MARKET_DATA"


def test_api_provider_switch_increments_epoch_and_disarms():
    _reset_runtime()
    client = TestClient(app)

    assert (
        client.post(
            "/session/arm", json={"provider_id": "paperview", "mode_epoch": 1}
        ).status_code
        == 200
    )
    switched = client.post(
        "/session/switch-provider", json={"target_provider": "binance_spot"}
    )

    assert switched.status_code == 200
    data = switched.json()
    assert data["provider_id"] == "binance_spot"
    assert data["mode_epoch"] == 2
    assert data["state"] == "DISARMED_IDLE"
