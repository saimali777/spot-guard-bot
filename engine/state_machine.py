from dataclasses import dataclass, replace
from decimal import Decimal

from engine.enums import ErrorCode, SessionState


@dataclass(frozen=True)
class SessionSnapshot:
    provider_id: str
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


@dataclass(frozen=True)
class TransitionResult:
    ok: bool
    code: ErrorCode | None
    snapshot: SessionSnapshot
    message: str


def _check_epoch(
    snap: SessionSnapshot, req_provider: str, req_epoch: int
) -> TransitionResult | None:
    if snap.provider_id != req_provider or snap.mode_epoch != req_epoch:
        return TransitionResult(
            False, ErrorCode.EPOCH_CONFLICT, snap, "Provider or mode_epoch mismatch"
        )
    return None


def arm_session(
    snap: SessionSnapshot, req_provider: str, req_epoch: int
) -> TransitionResult:
    conflict = _check_epoch(snap, req_provider, req_epoch)
    if conflict:
        return conflict

    if snap.daily_loss_locked or snap.state == SessionState.LOCKED_DAILY_LOSS:
        return TransitionResult(
            False,
            ErrorCode.LOCKED_DAILY_LOSS,
            snap,
            "Cannot arm while daily loss locked",
        )

    if snap.state == SessionState.RECONCILING_FLIGHT or snap.active_flight_orders > 0:
        return TransitionResult(
            False, ErrorCode.RECONCILING_FLIGHT, snap, "In-flight reconciliation active"
        )

    if snap.state == SessionState.KILLED_MANUAL:
        return TransitionResult(
            False,
            ErrorCode.GATE_REJECTED,
            snap,
            "Session is killed; reset to DISARMED_IDLE before re-arming",
        )

    updated = replace(
        snap,
        state=SessionState.ACTIVE_MONITORING,
        session_version=snap.session_version + 1,
    )
    return TransitionResult(True, None, updated, "Session armed")


def reset_killed_to_disarmed(
    snap: SessionSnapshot, req_provider: str, req_epoch: int
) -> TransitionResult:
    conflict = _check_epoch(snap, req_provider, req_epoch)
    if conflict:
        return conflict

    if snap.active_flight_orders > 0:
        return TransitionResult(
            False, ErrorCode.RECONCILING_FLIGHT, snap, "Wait for in-flight orders"
        )

    if snap.state != SessionState.KILLED_MANUAL:
        return TransitionResult(
            False,
            ErrorCode.GATE_REJECTED,
            snap,
            "Session is not in KILLED_MANUAL state",
        )

    updated = replace(
        snap, state=SessionState.DISARMED_IDLE, session_version=snap.session_version + 1
    )
    return TransitionResult(True, None, updated, "Reset to disarmed idle")


def extend_trade_limit(
    snap: SessionSnapshot, req_provider: str, req_epoch: int, extra_trades: int
) -> TransitionResult:
    conflict = _check_epoch(snap, req_provider, req_epoch)
    if conflict:
        return conflict

    if extra_trades <= 0:
        return TransitionResult(
            False, ErrorCode.GATE_REJECTED, snap, "extra_trades must be positive"
        )

    updated = replace(
        snap,
        extra_limit_approved=snap.extra_limit_approved + extra_trades,
        state=(
            SessionState.ACTIVE_MONITORING
            if snap.state == SessionState.PAUSED_LIMIT_REACHED
            else snap.state
        ),
        session_version=snap.session_version + 1,
    )
    return TransitionResult(True, None, updated, "Trade limit extended")


def record_realized_pnl(snap: SessionSnapshot, pnl_delta: Decimal) -> SessionSnapshot:
    new_pnl = snap.daily_realized_pnl + pnl_delta
    loss_limit = -abs(snap.base_amount)
    locked = snap.daily_loss_locked or (new_pnl <= loss_limit)
    new_state = SessionState.LOCKED_DAILY_LOSS if locked else snap.state
    return replace(
        snap,
        daily_realized_pnl=new_pnl,
        daily_loss_locked=locked,
        state=new_state,
        session_version=snap.session_version + 1,
    )


def settle_order_fill(
    snap: SessionSnapshot,
    *,
    pnl_delta: Decimal,
    count_as_trade: bool,
    flight_delta: int = -1,
) -> SessionSnapshot:
    new_flight = max(0, snap.active_flight_orders + flight_delta)
    new_trades = snap.trades_used + (1 if count_as_trade else 0)
    new_pnl = snap.daily_realized_pnl + pnl_delta
    loss_limit = -abs(snap.base_amount)
    locked = snap.daily_loss_locked or (new_pnl <= loss_limit)

    allowed_trades = snap.daily_limit + snap.extra_limit_approved
    if snap.state == SessionState.KILLED_MANUAL:
        next_state = SessionState.KILLED_MANUAL
    elif locked:
        next_state = SessionState.LOCKED_DAILY_LOSS
    elif new_flight > 0:
        next_state = SessionState.RECONCILING_FLIGHT
    elif new_trades >= allowed_trades and snap.state == SessionState.ACTIVE_MONITORING:
        next_state = SessionState.PAUSED_LIMIT_REACHED
    else:
        next_state = snap.state

    return replace(
        snap,
        trades_used=new_trades,
        daily_realized_pnl=new_pnl,
        daily_loss_locked=locked,
        active_flight_orders=new_flight,
        state=next_state,
        session_version=snap.session_version + 1,
    )


def kill_session(
    snap: SessionSnapshot, req_provider: str, req_epoch: int
) -> TransitionResult:
    conflict = _check_epoch(snap, req_provider, req_epoch)
    if conflict:
        return conflict

    updated = replace(
        snap, state=SessionState.KILLED_MANUAL, session_version=snap.session_version + 1
    )
    return TransitionResult(True, None, updated, "Manual kill switch engaged")


def rollover_monthly_cycle(
    snap: SessionSnapshot, new_cycle_key: str
) -> SessionSnapshot:
    # History is never deleted; counters reset and manual arm stays required.
    return replace(
        snap,
        cycle_key=new_cycle_key,
        trades_used=0,
        extra_limit_approved=0,
        daily_realized_pnl=Decimal(0),
        daily_loss_locked=False,
        state=SessionState.DISARMED_IDLE,
        session_version=snap.session_version + 1,
    )
