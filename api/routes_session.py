from dataclasses import replace

from fastapi import APIRouter, Depends, HTTPException

from api.dependencies import AppRuntime, get_runtime
from api.schemas import (
    EpochCommandRequest,
    ExtendLimitRequest,
    ProviderSwitchRequest,
    SessionStateResponse,
)
from db.repository import EpochConflictError
from engine.enums import ErrorCode, SessionState
from engine.state_machine import (
    SessionSnapshot,
    arm_session,
    extend_trade_limit,
    kill_session,
    reset_killed_to_disarmed,
)

router = APIRouter(prefix="/session", tags=["session"])


def _to_response(rt: AppRuntime) -> SessionStateResponse:
    s = rt.snapshot
    return SessionStateResponse(
        provider_id=s.provider_id,
        mode_epoch=s.mode_epoch,
        cycle_key=s.cycle_key,
        state=s.state,
        base_amount=s.base_amount,
        daily_limit=s.daily_limit,
        trades_used=s.trades_used,
        extra_limit_approved=s.extra_limit_approved,
        daily_realized_pnl=s.daily_realized_pnl,
        daily_loss_locked=s.daily_loss_locked,
        active_flight_orders=s.active_flight_orders,
        session_version=s.session_version,
    )


def _raise_transition_error(code: ErrorCode | None, detail: str) -> None:
    if code == ErrorCode.EPOCH_CONFLICT:
        raise HTTPException(
            status_code=409, detail={"code": code.value, "message": detail}
        )
    if code == ErrorCode.RECONCILING_FLIGHT:
        raise HTTPException(
            status_code=409, detail={"code": code.value, "message": detail}
        )
    if code == ErrorCode.LOCKED_DAILY_LOSS:
        raise HTTPException(
            status_code=423, detail={"code": code.value, "message": detail}
        )
    raise HTTPException(
        status_code=422,
        detail={"code": (code.value if code else "GATE_REJECTED"), "message": detail},
    )


def _persist_snapshot_cas(
    rt: AppRuntime,
    previous: SessionSnapshot,
    candidate: SessionSnapshot,
) -> SessionSnapshot:
    if rt.repository is None:
        return candidate
    try:
        return rt.repository.save_session_cas(
            candidate,
            expected_version=previous.session_version,
        )
    except EpochConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": ErrorCode.EPOCH_CONFLICT.value,
                "message": str(exc) or "Session version or mode_epoch conflict",
            },
        ) from exc


@router.get("/state", response_model=SessionStateResponse)
def get_session_state(rt: AppRuntime = Depends(get_runtime)) -> SessionStateResponse:
    return _to_response(rt)


@router.post("/arm", response_model=SessionStateResponse)
def post_arm(
    req: EpochCommandRequest, rt: AppRuntime = Depends(get_runtime)
) -> SessionStateResponse:
    res = arm_session(rt.snapshot, req.provider_id.value, req.mode_epoch)
    if not res.ok:
        _raise_transition_error(res.code, res.message)
    prev = rt.snapshot
    rt.snapshot = _persist_snapshot_cas(rt, prev, res.snapshot)
    return _to_response(rt)


@router.post("/kill", response_model=SessionStateResponse)
def post_kill(
    req: EpochCommandRequest, rt: AppRuntime = Depends(get_runtime)
) -> SessionStateResponse:
    res = kill_session(rt.snapshot, req.provider_id.value, req.mode_epoch)
    if not res.ok:
        _raise_transition_error(res.code, res.message)
    prev = rt.snapshot
    rt.snapshot = _persist_snapshot_cas(rt, prev, res.snapshot)
    return _to_response(rt)


@router.post("/reset-killed", response_model=SessionStateResponse)
def post_reset_killed(
    req: EpochCommandRequest, rt: AppRuntime = Depends(get_runtime)
) -> SessionStateResponse:
    res = reset_killed_to_disarmed(rt.snapshot, req.provider_id.value, req.mode_epoch)
    if not res.ok:
        _raise_transition_error(res.code, res.message)
    prev = rt.snapshot
    rt.snapshot = _persist_snapshot_cas(rt, prev, res.snapshot)
    return _to_response(rt)


@router.post("/extend-limit", response_model=SessionStateResponse)
def post_extend_limit(
    req: ExtendLimitRequest, rt: AppRuntime = Depends(get_runtime)
) -> SessionStateResponse:
    res = extend_trade_limit(
        rt.snapshot, req.provider_id.value, req.mode_epoch, req.extra_trades
    )
    if not res.ok:
        _raise_transition_error(res.code, res.message)
    prev = rt.snapshot
    rt.snapshot = _persist_snapshot_cas(rt, prev, res.snapshot)
    return _to_response(rt)


@router.post("/switch-provider", response_model=SessionStateResponse)
def post_switch_provider(
    req: ProviderSwitchRequest, rt: AppRuntime = Depends(get_runtime)
) -> SessionStateResponse:
    if rt.snapshot.active_flight_orders > 0:
        raise HTTPException(
            status_code=409,
            detail={
                "code": ErrorCode.RECONCILING_FLIGHT.value,
                "message": "Cannot switch provider with in-flight orders",
            },
        )
    prev = rt.snapshot
    candidate = replace(
        prev,
        provider_id=req.target_provider.value,
        mode_epoch=prev.mode_epoch + 1,
        state=SessionState.DISARMED_IDLE,
        session_version=prev.session_version + 1,
    )
    if rt.repository is not None and hasattr(rt.repository, "ensure_monthly_cycle"):
        rt.repository.ensure_monthly_cycle(
            provider_id=candidate.provider_id,
            mode_epoch=candidate.mode_epoch,
            cycle_key=candidate.cycle_key,
        )
    rt.snapshot = _persist_snapshot_cas(rt, prev, candidate)
    return _to_response(rt)
