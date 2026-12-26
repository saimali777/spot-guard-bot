from dataclasses import replace
from decimal import Decimal
from fastapi.testclient import TestClient

from adapters.base import OrderRequest
from adapters.binance_filters import SymbolFilters, validate_and_quantize_order
from adapters.binance_spot_adapter import BinanceSpotAdapter
from api import dependencies
from api.main import app
from engine.enums import ErrorCode, ProviderId, SessionState


def test_binance_adapter_rejects_provider_mismatch():
    adapter = BinanceSpotAdapter()
    req = OrderRequest(
        client_order_id="cid-mismatch-1",
        provider_id=ProviderId.PAPERVIEW,
        mode_epoch=1,
        cycle_key="2026-12",
        symbol="BTCUSDT",
        side="BUY",
        qty=Decimal("0.01"),
        ref_price=Decimal("90000"),
        selected_timeframe="1h",
        regime_tag="TREND",
        confidence_score=Decimal("0.85"),
        expected_rr=Decimal("2.0"),
    )

    res = adapter.submit_order(req)
    assert not res.accepted
    assert res.status == "REJECTED"
    assert res.reason == "Provider mismatch"


def test_binance_filters_zero_and_min_notional():
    filters = SymbolFilters(
        step_size=Decimal("0.001"),
        tick_size=Decimal("0.01"),
        min_qty=Decimal("0.001"),
        max_qty=Decimal("1000"),
        min_notional=Decimal("10"),
    )

    zero_res = validate_and_quantize_order(
        qty=Decimal("0.0001"),
        price=Decimal("90000"),
        filters=filters,
    )
    assert not zero_res.ok

    notional_res = validate_and_quantize_order(
        qty=Decimal("0.001"),
        price=Decimal("5000"),
        filters=filters,
    )
    assert not notional_res.ok
    assert notional_res.reason == "Below MIN_NOTIONAL"


def test_orders_submit_gate_rejection_is_idempotent_in_cache():
    rt = dependencies.get_runtime()
    prev_repo = rt.repository
    prev_snap = rt.snapshot
    prev_cache = dict(rt.idempotency_cache)

    try:
        rt.repository = None
        rt.idempotency_cache.clear()
        rt.snapshot = replace(
            rt.snapshot,
            provider_id="paperview",
            mode_epoch=1,
            cycle_key="2026-12",
            state=SessionState.ACTIVE_MONITORING,
            base_amount=Decimal("100"),
            daily_limit=3,
            trades_used=0,
            extra_limit_approved=0,
            daily_realized_pnl=Decimal("0"),
            daily_loss_locked=False,
            active_flight_orders=0,
        )

        client = TestClient(app)
        body = {
            "client_order_id": "11111111-1111-4111-8111-111111111111",
            "provider_id": "paperview",
            "mode_epoch": 1,
            "symbol": "BTCUSDT",
            "side": "BUY",
            "qty": "0.001",
            "ref_price": "90000",
            "selected_timeframe": "1h",
            "regime_tag": "TREND",
            "confidence_score": "0.85",
            "expected_rr": "2.0",
            "tick_age_ms": 99999,
        }
        headers = {"Idempotency-Key": "idem-stale-replay-01"}

        first = client.post("/orders/submit", json=body, headers=headers)
        assert first.status_code == 200, first.text
        assert first.json()["accepted"] is False
        assert first.json()["code"] == ErrorCode.STALE_MARKET_DATA.value

        body_retry = dict(body, tick_age_ms=100)
        second = client.post("/orders/submit", json=body_retry, headers=headers)
        assert second.status_code == 200, second.text
        assert second.json() == first.json()
    finally:
        rt.repository = prev_repo
        rt.snapshot = prev_snap
        rt.idempotency_cache.clear()
        rt.idempotency_cache.update(prev_cache)
