from dataclasses import replace
from decimal import Decimal

from engine.enums import ErrorCode, SessionState
from engine.risk_gate import compute_working_cap, evaluate_entry_gate
from engine.state_machine import (
    SessionSnapshot,
    arm_session,
    extend_trade_limit,
    kill_session,
    record_realized_pnl,
    reset_killed_to_disarmed,
    rollover_monthly_cycle,
    settle_order_fill,
)


def _base_snap() -> SessionSnapshot:
    return SessionSnapshot(
        provider_id="paperview",
        mode_epoch=1,
        cycle_key="2026-12",
        state=SessionState.DISARMED_IDLE,
        base_amount=Decimal(100),
        daily_limit=3,
        trades_used=0,
        extra_limit_approved=0,
        daily_realized_pnl=Decimal(0),
        daily_loss_locked=False,
        active_flight_orders=0,
        session_version=1,
    )


def test_epoch_conflict_on_arm():
    snap = _base_snap()
    res = arm_session(snap, "binance_spot", 1)
    assert not res.ok
    assert res.code == ErrorCode.EPOCH_CONFLICT


def test_kill_requires_explicit_reset_before_arm():
    snap = _base_snap()
    armed = arm_session(snap, "paperview", 1).snapshot
    killed = kill_session(armed, "paperview", 1).snapshot
    assert killed.state == SessionState.KILLED_MANUAL

    re_arm = arm_session(killed, "paperview", 1)
    assert not re_arm.ok

    reset = reset_killed_to_disarmed(killed, "paperview", 1)
    assert reset.ok
    assert reset.snapshot.state == SessionState.DISARMED_IDLE


def test_compounding_cap_and_daily_loss_hard_lock():
    assert compute_working_cap(Decimal(100), Decimal(20)) == Decimal("110.0")
    assert compute_working_cap(Decimal(100), Decimal(-20)) == Decimal(100)

    snap = _base_snap()
    locked = record_realized_pnl(snap, Decimal(-100))
    assert locked.daily_loss_locked is True
    assert locked.state == SessionState.LOCKED_DAILY_LOSS

    res = arm_session(locked, "paperview", 1)
    assert not res.ok
    assert res.code == ErrorCode.LOCKED_DAILY_LOSS


def test_limit_pause_and_reapproval():
    snap = arm_session(_base_snap(), "paperview", 1).snapshot
    for _ in range(3):
        snap = settle_order_fill(
            snap,
            pnl_delta=Decimal(1),
            count_as_trade=True,
            flight_delta=0,
        )
    assert snap.state == SessionState.PAUSED_LIMIT_REACHED

    ext = extend_trade_limit(snap, "paperview", 1, 2)
    assert ext.ok
    assert ext.snapshot.state == SessionState.ACTIVE_MONITORING


def test_gate_blocks_stale_and_low_confidence():
    stale = evaluate_entry_gate(
        session_state=SessionState.ACTIVE_MONITORING,
        confidence_score=Decimal("0.80"),
        min_confidence=Decimal("0.70"),
        fee_adjusted_rr=Decimal("1.5"),
        min_rr=Decimal("1.2"),
        tick_age_ms=10_000,
        max_stale_ms=3_000,
        daily_loss_locked=False,
        trades_used=0,
        daily_limit=3,
        extra_limit_approved=0,
        base_amount=Decimal(100),
        daily_realized_pnl=Decimal(0),
        risk_budget_usdt=Decimal(25),
        exchange_max_usdt=Decimal(500),
        min_notional_usdt=Decimal(10),
    )
    assert not stale.allowed
    assert stale.code == ErrorCode.STALE_MARKET_DATA

    low_conf = evaluate_entry_gate(
        session_state=SessionState.ACTIVE_MONITORING,
        confidence_score=Decimal("0.69"),
        min_confidence=Decimal("0.70"),
        fee_adjusted_rr=Decimal("1.5"),
        min_rr=Decimal("1.2"),
        tick_age_ms=200,
        max_stale_ms=3_000,
        daily_loss_locked=False,
        trades_used=0,
        daily_limit=3,
        extra_limit_approved=0,
        base_amount=Decimal(100),
        daily_realized_pnl=Decimal(0),
        risk_budget_usdt=Decimal(25),
        exchange_max_usdt=Decimal(500),
        min_notional_usdt=Decimal(10),
    )
    assert not low_conf.allowed
    assert low_conf.code == ErrorCode.GATE_REJECTED


def test_monthly_rollover_resets_counters_and_stays_disarmed():
    snap = _base_snap()
    snap = settle_order_fill(
        snap, pnl_delta=Decimal(15), count_as_trade=True, flight_delta=0
    )
    rolled = rollover_monthly_cycle(snap, "2027-01")
    assert rolled.cycle_key == "2027-01"
    assert rolled.trades_used == 0
    assert rolled.daily_realized_pnl == Decimal(0)
    assert rolled.state == SessionState.DISARMED_IDLE


def test_in_flight_orders_block_arm_and_reset():
    snap = replace(
        _base_snap(), state=SessionState.KILLED_MANUAL, active_flight_orders=1
    )

    reset_blocked = reset_killed_to_disarmed(snap, "paperview", 1)
    assert not reset_blocked.ok
    assert reset_blocked.code == ErrorCode.RECONCILING_FLIGHT

    settled = settle_order_fill(
        snap, pnl_delta=Decimal(0), count_as_trade=False, flight_delta=-1
    )
    assert settled.active_flight_orders == 0
    assert settled.state == SessionState.KILLED_MANUAL

    reset_ok = reset_killed_to_disarmed(settled, "paperview", 1)
    assert reset_ok.ok
    assert reset_ok.snapshot.state == SessionState.DISARMED_IDLE


def test_late_fill_preserves_killed_state_and_sets_loss_lock():
    killed = replace(
        _base_snap(), state=SessionState.KILLED_MANUAL, active_flight_orders=1
    )
    settled = settle_order_fill(killed, pnl_delta=Decimal(-150), count_as_trade=True)

    assert settled.state == SessionState.KILLED_MANUAL
    assert settled.daily_loss_locked is True
    assert settled.daily_realized_pnl == Decimal(-150)
    assert settled.active_flight_orders == 0


def test_mutations_reject_epoch_and_provider_mismatch():
    snap = replace(_base_snap(), state=SessionState.PAUSED_LIMIT_REACHED)

    bad_extend_epoch = extend_trade_limit(snap, "paperview", 2, 1)
    assert not bad_extend_epoch.ok
    assert bad_extend_epoch.code == ErrorCode.EPOCH_CONFLICT

    bad_kill_provider = kill_session(snap, "binance_spot", 1)
    assert not bad_kill_provider.ok
    assert bad_kill_provider.code == ErrorCode.EPOCH_CONFLICT
