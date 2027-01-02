from dataclasses import dataclass
from decimal import Decimal

from engine.enums import ErrorCode, SessionState
from engine.money import clamp_notional, to_decimal


@dataclass(frozen=True)
class GateDecision:
    allowed: bool
    code: ErrorCode | None
    reason: str
    max_notional_usdt: Decimal


def compute_working_cap(base_amount: Decimal, daily_realized_pnl: Decimal) -> Decimal:
    base = to_decimal(base_amount)
    pnl = to_decimal(daily_realized_pnl)
    profit_boost = (pnl * Decimal("0.5")) if pnl > Decimal(0) else Decimal(0)
    return base + profit_boost


def evaluate_entry_gate(
    *,
    session_state: SessionState,
    confidence_score: Decimal,
    min_confidence: Decimal,
    fee_adjusted_rr: Decimal,
    min_rr: Decimal,
    tick_age_ms: int,
    max_stale_ms: int,
    daily_loss_locked: bool,
    trades_used: int,
    daily_limit: int,
    extra_limit_approved: int,
    base_amount: Decimal,
    daily_realized_pnl: Decimal,
    risk_budget_usdt: Decimal,
    exchange_max_usdt: Decimal,
    min_notional_usdt: Decimal,
) -> GateDecision:
    if daily_loss_locked:
        return GateDecision(
            False,
            ErrorCode.LOCKED_DAILY_LOSS,
            "Daily loss hard-lock active",
            Decimal(0),
        )

    if tick_age_ms > max_stale_ms:
        return GateDecision(
            False, ErrorCode.STALE_MARKET_DATA, "Market feed is stale", Decimal(0)
        )

    if session_state != SessionState.ACTIVE_MONITORING:
        return GateDecision(
            False,
            ErrorCode.GATE_REJECTED,
            "Session is not actively monitoring",
            Decimal(0),
        )

    allowed_trades = daily_limit + extra_limit_approved
    if trades_used >= allowed_trades:
        return GateDecision(
            False,
            ErrorCode.LIMIT_EXCEEDED,
            "Trade quota reached; approval required",
            Decimal(0),
        )

    if to_decimal(confidence_score) < to_decimal(min_confidence):
        return GateDecision(
            False, ErrorCode.GATE_REJECTED, "Confidence below 70% gate", Decimal(0)
        )

    if to_decimal(fee_adjusted_rr) < to_decimal(min_rr):
        return GateDecision(
            False, ErrorCode.GATE_REJECTED, "Fee-adjusted R:R insufficient", Decimal(0)
        )

    working_cap = compute_working_cap(base_amount, daily_realized_pnl)
    max_notional = clamp_notional(working_cap, risk_budget_usdt, exchange_max_usdt)

    if max_notional < to_decimal(min_notional_usdt):
        return GateDecision(
            False,
            ErrorCode.GATE_REJECTED,
            "Order notional below exchange minimum",
            Decimal(0),
        )

    return GateDecision(True, None, "PASS", max_notional)
