from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from adapters.binance_spot_adapter import BinanceSpotAdapter
from adapters.paperview_adapter import PaperViewAdapter
from api.dependencies import AppRuntime, get_runtime
from api.main import app
from engine.enums import ProviderId, SessionState
from engine.state_machine import SessionSnapshot


def _make_snapshot(mode_epoch: int = 1) -> SessionSnapshot:
    return SessionSnapshot(
        provider_id=ProviderId.PAPERVIEW.value,
        mode_epoch=mode_epoch,
        cycle_key="2026-12",
        state=SessionState.ACTIVE_MONITORING,
        base_amount=Decimal("1000"),
        daily_limit=5,
        trades_used=0,
        extra_limit_approved=0,
        daily_realized_pnl=Decimal("0"),
        daily_loss_locked=False,
        active_flight_orders=0,
        session_version=1,
    )


def _make_runtime() -> AppRuntime:
    return AppRuntime(
        snapshot=_make_snapshot(mode_epoch=1),
        paperview=PaperViewAdapter(),
        binance_spot=BinanceSpotAdapter(),
        idempotency_cache={},
        idempotency_hashes={},
        in_flight_keys=set(),
        repository=None,
    )


def _order_payload(client_order_id: str, ref_price: str = "50000") -> dict:
    return {
        "client_order_id": client_order_id,
        "provider_id": "paperview",
        "mode_epoch": 1,
        "symbol": "BTCUSDT",
        "side": "BUY",
        "qty": "0.01",
        "ref_price": ref_price,
        "selected_timeframe": "1h",
        "regime_tag": "TREND",
        "confidence_score": "0.85",
        "expected_rr": "1.8",
        "tick_age_ms": 100,
    }


def test_in_flight_key_blocks_duplicate_and_releases_on_error():
    rt = _make_runtime()
    flight_key = (1, "idem-flight-001")
    rt.in_flight_keys.add(flight_key)

    app.dependency_overrides[get_runtime] = lambda: rt
    try:
        client = TestClient(app)
        resp = client.post(
            "/orders/submit",
            json=_order_payload(str(uuid4())),
            headers={"Idempotency-Key": "idem-flight-001"},
        )
        assert resp.status_code == 409
        assert "in flight" in resp.json()["detail"]["message"].lower()

        rt.in_flight_keys.clear()
        with patch.object(
            rt.paperview, "submit_order", side_effect=RuntimeError("boom")
        ):
            with pytest.raises(RuntimeError, match="boom"):
                client.post(
                    "/orders/submit",
                    json=_order_payload(str(uuid4())),
                    headers={"Idempotency-Key": "idem-flight-002"},
                )
        assert (1, "idem-flight-002") not in rt.in_flight_keys
    finally:
        app.dependency_overrides.clear()


def test_payload_mismatch_rejected_and_epoch_scoped():
    rt = _make_runtime()
    app.dependency_overrides[get_runtime] = lambda: rt
    try:
        client = TestClient(app)
        cid = str(uuid4())
        headers = {"Idempotency-Key": "idem-scope-001"}

        ok = client.post(
            "/orders/submit", json=_order_payload(cid, "50000"), headers=headers
        )
        assert ok.status_code == 200

        conflict = client.post(
            "/orders/submit", json=_order_payload(cid, "51000"), headers=headers
        )
        assert conflict.status_code == 409

        rt.snapshot = _make_snapshot(mode_epoch=2)
        epoch2_payload = _order_payload(str(uuid4()), "52000")
        epoch2_payload["mode_epoch"] = 2
        epoch2_resp = client.post(
            "/orders/submit", json=epoch2_payload, headers=headers
        )
        assert epoch2_resp.status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_ledger_append_only_triggers_when_test_db_configured(monkeypatch):
    dsn = "postgresql://postgres:postgres@localhost:5432/spot_guard_test"
    monkeypatch.setenv("DATABASE_URL", dsn)
    try:
        conn = psycopg.connect(dsn)
    except psycopg.Error:
        pytest.skip("spot_guard_test not reachable")

    with conn:
        row = conn.execute("SELECT ctid FROM ledger_entries LIMIT 1").fetchone()
        if row is None:
            pytest.skip("ledger_entries has 0 rows")
        tid = row[0]
        for sql in (
            "UPDATE ledger_entries SET amount = 0 WHERE ctid = %s",
            "DELETE FROM ledger_entries WHERE ctid = %s",
        ):
            with pytest.raises(psycopg.Error) as exc_info:
                with conn.transaction():
                    conn.execute(sql, (tid,))
            assert exc_info.value.sqlstate == "P0001"
