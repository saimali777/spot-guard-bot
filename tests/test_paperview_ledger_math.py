from decimal import Decimal
from uuid import uuid4

from adapters.base import OrderRequest
from adapters.paperview_adapter import PaperViewAdapter
from engine.enums import ProviderId


def test_paperview_buy_slippage_and_fee_math():
    adapter = PaperViewAdapter()
    req = OrderRequest(
        client_order_id=uuid4(),
        provider_id=ProviderId.PAPERVIEW,
        mode_epoch=1,
        cycle_key="2026-12",
        symbol="BTCUSDT",
        side="BUY",
        qty=Decimal("0.01"),
        ref_price=Decimal("50000"),
        selected_timeframe="1h",
        regime_tag="TREND",
        confidence_score=Decimal("0.85"),
        expected_rr=Decimal("1.8"),
    )
    res = adapter.submit_order(req)

    assert res.accepted is True
    assert res.status == "FILLED"
    assert res.avg_fill_price == Decimal("50025.00000000")
    assert res.filled_qty * res.avg_fill_price == Decimal("500.25000000")
    assert res.fee_paid == Decimal("0.50025000")


def test_paperview_sell_slippage_math():
    adapter = PaperViewAdapter()
    req = OrderRequest(
        client_order_id=uuid4(),
        provider_id=ProviderId.PAPERVIEW,
        mode_epoch=1,
        cycle_key="2026-12",
        symbol="BTCUSDT",
        side="SELL",
        qty=Decimal("0.01"),
        ref_price=Decimal("50000"),
        selected_timeframe="1h",
        regime_tag="TREND",
        confidence_score=Decimal("0.85"),
        expected_rr=Decimal("1.8"),
    )
    res = adapter.submit_order(req)

    assert res.accepted is True
    assert res.status == "FILLED"
    assert res.avg_fill_price == Decimal("49975.00000000")
    assert res.filled_qty * res.avg_fill_price == Decimal("499.75000000")
    assert res.fee_paid == Decimal("0.49975000")
