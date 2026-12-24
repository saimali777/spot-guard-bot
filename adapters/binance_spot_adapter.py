from dataclasses import dataclass, field
from decimal import Decimal
from uuid import UUID

from adapters.base import ExecutionAdapter, OrderRequest, OrderResult
from adapters.binance_filters import SymbolFilters, validate_and_quantize_order
from engine.enums import ProviderId


@dataclass
class BinanceSpotAdapter(ExecutionAdapter):
    provider_id: ProviderId = ProviderId.BINANCE_SPOT
    live_submit_enabled: bool = False
    fill_model_version: str = "binance-spot-live-v1"
    filters_by_symbol: dict[str, SymbolFilters] = field(default_factory=dict)

    def submit_order(self, req: OrderRequest) -> OrderResult:
        if req.provider_id != self.provider_id:
            return OrderResult(
                accepted=False,
                status="REJECTED",
                exchange_order_id=None,
                filled_qty=Decimal("0"),
                avg_fill_price=Decimal("0"),
                fee_paid=Decimal("0"),
                fill_model_version=self.fill_model_version,
                reason="Provider mismatch",
            )

        if not self.live_submit_enabled:
            return OrderResult(
                accepted=False,
                status="REJECTED",
                exchange_order_id=None,
                filled_qty=Decimal("0"),
                avg_fill_price=Decimal("0"),
                fee_paid=Decimal("0"),
                fill_model_version=self.fill_model_version,
                reason="Live Binance submission disabled by server gate",
            )

        symbol_filters = self.filters_by_symbol.get(req.symbol)
        if symbol_filters is None:
            return OrderResult(
                accepted=False,
                status="REJECTED",
                exchange_order_id=None,
                filled_qty=Decimal("0"),
                avg_fill_price=Decimal("0"),
                fee_paid=Decimal("0"),
                fill_model_version=self.fill_model_version,
                reason="Missing exchange symbol filters",
            )

        check = validate_and_quantize_order(
            qty=req.qty,
            price=req.ref_price,
            filters=symbol_filters,
        )
        if not check.ok:
            return OrderResult(
                accepted=False,
                status="REJECTED",
                exchange_order_id=None,
                filled_qty=Decimal("0"),
                avg_fill_price=Decimal("0"),
                fee_paid=Decimal("0"),
                fill_model_version=self.fill_model_version,
                reason=check.reason,
            )

        # Signed REST execution is wired in the next step; fail closed to RECONCILING.
        return OrderResult(
            accepted=False,
            status="RECONCILING",
            exchange_order_id=None,
            filled_qty=Decimal("0"),
            avg_fill_price=Decimal("0"),
            fee_paid=Decimal("0"),
            fill_model_version=self.fill_model_version,
            reason="REST client not attached; fail-closed reconciliation required",
        )

    def fetch_order(
        self,
        *,
        mode_epoch: int,
        client_order_id: UUID,
        exchange_order_id: str | None,
    ) -> OrderResult:
        return OrderResult(
            accepted=False,
            status="RECONCILING",
            exchange_order_id=exchange_order_id,
            filled_qty=Decimal("0"),
            avg_fill_price=Decimal("0"),
            fee_paid=Decimal("0"),
            fill_model_version=self.fill_model_version,
            reason=f"Fetch pending epoch={mode_epoch} cid={client_order_id}",
        )

    def cancel_order(
        self,
        *,
        mode_epoch: int,
        symbol: str,
        client_order_id: UUID,
        exchange_order_id: str | None,
    ) -> bool:
        return False