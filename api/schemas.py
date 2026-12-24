from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field

from engine.enums import ErrorCode, ProviderId, SessionState


class SessionStateResponse(BaseModel):
    provider_id: ProviderId
    mode_epoch: int
    cycle_key: str
    state: SessionState
    base_amount: Decimal
    daily_limit: int
    trades_used: int
    extra_limit_approved: int
    daily_realized_pnl: Decimal
    daily_loss_locked: bool
    active_flight_orders: int
    session_version: int


class EpochCommandRequest(BaseModel):
    provider_id: ProviderId
    mode_epoch: int = Field(ge=1)


class ExtendLimitRequest(EpochCommandRequest):
    extra_trades: int = Field(ge=1, le=50)


class ProviderSwitchRequest(BaseModel):
    target_provider: ProviderId


class OrderSubmitRequest(EpochCommandRequest):
    client_order_id: UUID
    symbol: str = Field(min_length=3, max_length=20)
    side: str = Field(pattern="^(BUY|SELL)$")
    qty: Decimal = Field(gt=Decimal("0"))
    ref_price: Decimal = Field(gt=Decimal("0"))
    selected_timeframe: str = "1h"
    regime_tag: str = "TREND"
    confidence_score: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    expected_rr: Decimal = Field(ge=Decimal("0"))
    tick_age_ms: int = Field(ge=0)


class OrderSubmitResponse(BaseModel):
    accepted: bool
    status: str
    code: ErrorCode | None = None
    exchange_order_id: str | None = None
    filled_qty: Decimal = Decimal("0")
    avg_fill_price: Decimal = Decimal("0")
    fee_paid: Decimal = Decimal("0")
    session: SessionStateResponse
    reason: str = ""