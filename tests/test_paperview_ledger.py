from decimal import Decimal
from uuid import uuid4

from adapters.base import OrderRequest
from adapters.binance_filters import SymbolFilters
from adapters.binance_spot_adapter import BinanceSpotAdapter
from adapters.paperview_adapter import PaperViewAdapter
from engine.enums import ProviderId


def _req(*, epoch: int = 1, side: str = "BUY", qty: str = "0.01", price: str = "50000") -> OrderRequest:
    return OrderRequest(
        client_order_id=uuid4(),
        provider_id=ProviderId.PAPERVIEW,
        mode_epoch=epoch,
        cycle_key="2026-12",
        symbol="BTCUSDT",
        side=side,
        qty=Decimal(qty),
        ref_price=Decimal(price),
        selected_timeframe="1h",
        regime_tag="TREND",
        confidence_score=Decimal("0.82"),
        expected_rr=Decimal("1.8"),
    )


def test_paperview_idempotent_same_epoch():
    adapter = PaperViewAdapter()
    req = _req(epoch=1)

    first = adapter.submit_order(req)
    second = adapter.submit_order(req)

    assert first.accepted is True
    assert first.status == "FILLED"
    assert second == first


def test_paperview_epoch_isolation_on_fetch():
    adapter = PaperViewAdapter()
    req = _req(epoch=1)
    first = adapter.submit_order(req)

    same_epoch = adapter.fetch_order(
        mode_epoch=1,
        client_order_id=req.client_order_id,
        exchange_order_id=first.exchange_order_id,
    )
    other_epoch = adapter.fetch_order(
        mode_epoch=2,
        client_order_id=req.client_order_id,
        exchange_order_id=first.exchange_order_id,
    )

    assert same_epoch.accepted is True
    assert other_epoch.accepted is False
    assert other_epoch.status == "REJECTED"


def test_paperview_decimal_fee_and_slippage():
    adapter = PaperViewAdapter(fee_rate=Decimal("0.001"), slippage_bps=Decimal("10"))
    req = _req(epoch=1, side="BUY", qty="2", price="100")

    res = adapter.submit_order(req)

    assert res.avg_fill_price == Decimal("100.10000000")
    assert res.filled_qty == Decimal("2.00000000")
    assert res.fee_paid == Decimal("0.20020000")


def test_binance_spot_fails_closed_when_disabled_and_validates_filters():
    filters = SymbolFilters(
        step_size=Decimal("0.001"),
        tick_size=Decimal("0.01"),
        min_qty=Decimal("0.001"),
        max_qty=Decimal("100"),
        min_notional=Decimal("10"),
    )
    adapter = BinanceSpotAdapter(
        live_submit_enabled=False,
        filters_by_symbol={"BTCUSDT": filters},
    )

    req = OrderRequest(
        client_order_id=uuid4(),
        provider_id=ProviderId.BINANCE_SPOT,
        mode_epoch=1,
        cycle_key="2026-12",
        symbol="BTCUSDT",
        side="BUY",
        qty=Decimal("0.01"),
        ref_price=Decimal("50000"),
        selected_timeframe="1h",
        regime_tag="TREND",
        confidence_score=Decimal("0.80"),
        expected_rr=Decimal("1.5"),
    )

    res = adapter.submit_order(req)
    assert res.accepted is False
    assert res.status == "REJECTED"


def test_binance_spot_enabled_without_rest_client_fails_closed_to_reconciling():
    filters = SymbolFilters(
        step_size=Decimal("0.001"),
        tick_size=Decimal("0.01"),
        min_qty=Decimal("0.001"),
        max_qty=Decimal("100"),
        min_notional=Decimal("10"),
    )
    adapter = BinanceSpotAdapter(
        live_submit_enabled=True,
        filters_by_symbol={"BTCUSDT": filters},
    )

    req = OrderRequest(
        client_order_id=uuid4(),
        provider_id=ProviderId.BINANCE_SPOT,
        mode_epoch=1,
        cycle_key="2026-12",
        symbol="BTCUSDT",
        side="BUY",
        qty=Decimal("0.01"),
        ref_price=Decimal("50000"),
        selected_timeframe="1h",
        regime_tag="TREND",
        confidence_score=Decimal("0.80"),
        expected_rr=Decimal("1.5"),
    )

    res = adapter.submit_order(req)
    assert res.accepted is False
    assert res.status == "RECONCILING"