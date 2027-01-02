import hashlib
import json
from dataclasses import replace
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, HTTPException

from adapters.base import OrderRequest
from api.dependencies import AppRuntime, get_runtime
from api.routes_session import _persist_snapshot_cas, _to_response
from api.schemas import OrderSubmitRequest, OrderSubmitResponse
from db.repository import EpochConflictError
from engine.enums import ErrorCode, ProviderId
from engine.risk_gate import evaluate_entry_gate
from engine.state_machine import settle_order_fill

router = APIRouter(prefix="/orders", tags=["orders"])


def _normalize_side(side: object) -> str:
    value = side.value if hasattr(side, "value") else str(side)
    return value.upper()


def _request_hash(req: OrderSubmitRequest) -> str:
    canonical = json.dumps(
        req.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _get_cached_response(
    rt: AppRuntime,
    *,
    mode_epoch: int,
    idempotency_key: str,
    req_hash: str | None = None,
) -> dict | None:
    cache_key = (mode_epoch, idempotency_key)
    if rt.repository is not None:
        record = rt.repository.get_idempotency_record(
            mode_epoch=mode_epoch,
            idempotency_key=idempotency_key,
        )
        if record is not None:
            stored_hash = record.get("payload_hash")
            if req_hash and stored_hash and stored_hash != req_hash:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": ErrorCode.EPOCH_CONFLICT.value,
                        "message": "Idempotency-Key reused with different request payload",
                    },
                )
            stored = record["response_json"]
            rt.idempotency_cache[cache_key] = stored
            if stored_hash:
                rt.idempotency_hashes[cache_key] = stored_hash
            return stored
    return rt.idempotency_cache.get(cache_key)


def _commit_idempotent_ledger(
    rt: AppRuntime,
    *,
    mode_epoch: int,
    idempotency_key: str,
    client_order_id,
    side: object,
    filled_qty: Decimal | None,
    avg_fill_price: Decimal | None,
    payload: OrderSubmitResponse,
    payload_hash: str | None = None,
) -> None:
    dumped = payload.model_dump(mode="json")
    rt.idempotency_cache[(mode_epoch, idempotency_key)] = payload.model_dump()
    if rt.repository is None:
        return

    qty = filled_qty if filled_qty is not None else Decimal(0)
    price = avg_fill_price if avg_fill_price is not None else Decimal(0)
    notional = qty * price

    if _normalize_side(side) == "BUY":
        entry_type = "TRADE_DEBIT"
        amount_delta = -notional
    else:
        entry_type = "TRADE_CREDIT"
        amount_delta = notional

    rt.repository.append_ledger_and_idempotency(
        mode_epoch=mode_epoch,
        idempotency_key=idempotency_key,
        client_order_id=client_order_id,
        entry_type=entry_type,
        amount_delta=amount_delta,
        response_payload=dumped,
        payload_hash=payload_hash,
    )


@router.post("/submit", response_model=OrderSubmitResponse)
def submit_order(
    req: OrderSubmitRequest,
    idempotency_key: str = Header(
        ..., alias="Idempotency-Key", min_length=8, max_length=128
    ),
    rt: AppRuntime = Depends(get_runtime),
) -> OrderSubmitResponse:
    snap = rt.snapshot
    if snap.provider_id != req.provider_id.value or snap.mode_epoch != req.mode_epoch:
        raise HTTPException(
            status_code=409,
            detail={
                "code": ErrorCode.EPOCH_CONFLICT.value,
                "message": "Provider or mode_epoch mismatch",
            },
        )

    req_hash = _request_hash(req)
    idem_key = (req.mode_epoch, idempotency_key)

    expected_hash = rt.idempotency_hashes.get(idem_key)
    if expected_hash is not None and expected_hash != req_hash:
        raise HTTPException(
            status_code=409,
            detail={
                "code": ErrorCode.EPOCH_CONFLICT.value,
                "message": "Idempotency-Key reused with different request payload",
            },
        )

    flight_key = (req.mode_epoch, idempotency_key)
    if flight_key in rt.in_flight_keys:
        raise HTTPException(
            status_code=409,
            detail={
                "code": ErrorCode.EPOCH_CONFLICT.value,
                "message": "Order submission with this Idempotency-Key is already in flight",
            },
        )

    cached = _get_cached_response(
        rt,
        mode_epoch=req.mode_epoch,
        idempotency_key=idempotency_key,
    )
    if cached is not None:
        rt.idempotency_hashes.setdefault(idem_key, req_hash)
        return OrderSubmitResponse(**cached)

    rt.idempotency_hashes[idem_key] = req_hash
    rt.in_flight_keys.add(flight_key)
    reserved_in_db = False
    if rt.repository is not None:
        last_err: Exception | None = None
        for _ in range(3):
            snap = rt.repository.fetch_session(1)
            reserved = replace(
                snap,
                active_flight_orders=snap.active_flight_orders + 1,
            )
            try:
                updated_snap = rt.repository.save_session_cas(
                    reserved,
                    expected_version=snap.session_version,
                )
                rt.snapshot = updated_snap
                reserved_in_db = True
                last_err = None
                break
            except (EpochConflictError, RuntimeError) as exc:
                last_err = exc
        if not reserved_in_db:
            rt.in_flight_keys.discard(flight_key)
            raise HTTPException(
                status_code=409,
                detail={
                    "code": ErrorCode.EPOCH_CONFLICT.value,
                    "message": (
                        str(last_err)
                        if last_err
                        else "CAS conflict on flight slot reserve"
                    ),
                },
            )
    try:
        gate = evaluate_entry_gate(
            session_state=snap.state,
            confidence_score=req.confidence_score,
            min_confidence=Decimal("0.70"),
            fee_adjusted_rr=req.expected_rr,
            min_rr=Decimal("1.20"),
            tick_age_ms=req.tick_age_ms,
            max_stale_ms=3_000,
            daily_loss_locked=snap.daily_loss_locked,
            trades_used=snap.trades_used,
            daily_limit=snap.daily_limit,
            extra_limit_approved=snap.extra_limit_approved,
            base_amount=snap.base_amount,
            daily_realized_pnl=snap.daily_realized_pnl,
            risk_budget_usdt=req.qty * req.ref_price,
            exchange_max_usdt=Decimal(5000),
            min_notional_usdt=Decimal(10),
        )
        if not gate.allowed:
            payload = OrderSubmitResponse(
                accepted=False,
                status="REJECTED",
                code=gate.code,
                session=_to_response(rt),
                reason=gate.reason,
            )
            rt.idempotency_cache[idem_key] = payload.model_dump()
            return payload

        adapter = (
            rt.paperview if req.provider_id == ProviderId.PAPERVIEW else rt.binance_spot
        )
        order_req = OrderRequest(
            client_order_id=req.client_order_id,
            provider_id=req.provider_id,
            mode_epoch=req.mode_epoch,
            cycle_key=snap.cycle_key,
            symbol=req.symbol,
            side=req.side,
            qty=req.qty,
            ref_price=req.ref_price,
            selected_timeframe=req.selected_timeframe,
            regime_tag=req.regime_tag,
            confidence_score=req.confidence_score,
            expected_rr=req.expected_rr,
        )
        result = adapter.submit_order(order_req)

        if result.accepted and result.status == "FILLED":
            base_snap = rt.snapshot if rt.repository is not None else snap
            settled = settle_order_fill(
                base_snap,
                pnl_delta=Decimal(0),
                count_as_trade=True,
                flight_delta=0,
            )
            settled = _persist_snapshot_cas(rt, base_snap, settled)
            rt.snapshot = settled

        payload = OrderSubmitResponse(
            accepted=result.accepted,
            status=result.status,
            code=(
                None
                if result.accepted
                else (getattr(result, "code", None) or ErrorCode.GATE_REJECTED)
            ),
            exchange_order_id=result.exchange_order_id,
            filled_qty=result.filled_qty,
            avg_fill_price=result.avg_fill_price,
            fee_paid=result.fee_paid,
            session=_to_response(rt),
            reason=result.reason,
        )

        if result.accepted and result.status == "FILLED":
            _commit_idempotent_ledger(
                rt,
                mode_epoch=req.mode_epoch,
                idempotency_key=idempotency_key,
                client_order_id=req.client_order_id,
                side=req.side,
                filled_qty=result.filled_qty,
                avg_fill_price=result.avg_fill_price,
                payload=payload,
                payload_hash=req_hash,
            )
        else:
            rt.idempotency_cache[idem_key] = payload.model_dump()

        return payload
    finally:
        if reserved_in_db and rt.repository is not None:
            for _ in range(3):
                cur_snap = rt.repository.fetch_session(1)
                released = replace(
                    cur_snap,
                    active_flight_orders=max(0, cur_snap.active_flight_orders - 1),
                )
                try:
                    rt.snapshot = rt.repository.save_session_cas(
                        released,
                        expected_version=cur_snap.session_version,
                    )
                    break
                except (EpochConflictError, RuntimeError):
                    continue
        rt.in_flight_keys.discard(flight_key)
