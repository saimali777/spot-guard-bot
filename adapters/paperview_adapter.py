from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from adapters.base import ExecutionAdapter, OrderRequest, OrderResult
from engine.enums import ProviderId
from engine.money import PRECISION_8, quantize_down, to_decimal


@dataclass
class PaperViewAdapter(ExecutionAdapter):
    provider_id: ProviderId = ProviderId.PAPERVIEW
    fee_rate: Decimal = Decimal("0.001")  # 0.1% spot fee
    slippage_bps: Decimal = Decimal(5)  # 0.05% deterministic slippage
    fill_model_version: str = "paperview-v1-deterministic"

    def __post_init__(self) -> None:
        self._orders: dict[tuple[int, UUID], OrderResult] = {}

    def submit_order(self, req: OrderRequest) -> OrderResult:
        if req.provider_id != self.provider_id:
            return OrderResult(
                accepted=False,
                status="REJECTED",
                exchange_order_id=None,
                filled_qty=Decimal(0),
                avg_fill_price=Decimal(0),
                fee_paid=Decimal(0),
                fill_model_version=self.fill_model_version,
                reason="Provider mismatch",
            )

        key = (req.mode_epoch, req.client_order_id)
        existing = self._orders.get(key)
        if existing is not None:
            return existing

        if req.qty <= Decimal(0) or req.ref_price <= Decimal(0):
            rejected = OrderResult(
                accepted=False,
                status="REJECTED",
                exchange_order_id=None,
                filled_qty=Decimal(0),
                avg_fill_price=Decimal(0),
                fee_paid=Decimal(0),
                fill_model_version=self.fill_model_version,
                reason="Invalid qty or ref_price",
            )
            self._orders[key] = rejected
            return rejected

        slip_mult = to_decimal(self.slippage_bps) / Decimal(10000)
        if req.side == "BUY":
            fill_price = quantize_down(
                req.ref_price * (Decimal(1) + slip_mult), PRECISION_8
            )
        elif req.side == "SELL":
            fill_price = quantize_down(
                max(Decimal(0), req.ref_price * (Decimal(1) - slip_mult)), PRECISION_8
            )
        else:
            rejected = OrderResult(
                accepted=False,
                status="REJECTED",
                exchange_order_id=None,
                filled_qty=Decimal(0),
                avg_fill_price=Decimal(0),
                fee_paid=Decimal(0),
                fill_model_version=self.fill_model_version,
                reason="Unsupported side",
            )
            self._orders[key] = rejected
            return rejected

        filled_qty = quantize_down(req.qty, PRECISION_8)
        notional = filled_qty * fill_price
        fee_paid = quantize_down(notional * to_decimal(self.fee_rate), PRECISION_8)

        result = OrderResult(
            accepted=True,
            status="FILLED",
            exchange_order_id=f"pv-{req.mode_epoch}-{req.client_order_id}",
            filled_qty=filled_qty,
            avg_fill_price=fill_price,
            fee_paid=fee_paid,
            fill_model_version=self.fill_model_version,
            reason="FILLED",
        )
        self._orders[key] = result
        return result

    def fetch_order(
        self, *, mode_epoch: int, client_order_id: UUID, exchange_order_id: str | None
    ) -> OrderResult:
        key = (mode_epoch, client_order_id)
        if key in self._orders:
            return self._orders[key]
        return OrderResult(
            accepted=False,
            status="REJECTED",
            exchange_order_id=exchange_order_id,
            filled_qty=Decimal(0),
            avg_fill_price=Decimal(0),
            fee_paid=Decimal(0),
            fill_model_version=self.fill_model_version,
            reason="Order not found in epoch",
        )

    def cancel_order(
        self,
        *,
        mode_epoch: int,
        symbol: str,
        client_order_id: UUID,
        exchange_order_id: str | None,
    ) -> bool:
        key = (mode_epoch, client_order_id)
        existing = self._orders.get(key)
        if existing is None or existing.status == "FILLED":  # noqa: SIM103
            return False
        return True
