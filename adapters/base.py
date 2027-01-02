from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from engine.enums import ProviderId


@dataclass(frozen=True)
class OrderRequest:
    client_order_id: UUID
    provider_id: ProviderId
    mode_epoch: int
    cycle_key: str
    symbol: str
    side: str  # "BUY" | "SELL"
    qty: Decimal
    ref_price: Decimal
    selected_timeframe: str
    regime_tag: str
    confidence_score: Decimal
    expected_rr: Decimal


@dataclass(frozen=True)
class OrderResult:
    accepted: bool
    status: (
        str  # "SUBMITTED" | "PARTIALLY_FILLED" | "FILLED" | "REJECTED" | "RECONCILING"
    )
    exchange_order_id: str | None
    filled_qty: Decimal
    avg_fill_price: Decimal
    fee_paid: Decimal
    fill_model_version: str
    reason: str = ""


class ExecutionAdapter(ABC):
    provider_id: ProviderId

    @abstractmethod
    def submit_order(self, req: OrderRequest) -> OrderResult:
        raise NotImplementedError

    @abstractmethod
    def fetch_order(
        self, *, mode_epoch: int, client_order_id: UUID, exchange_order_id: str | None
    ) -> OrderResult:
        raise NotImplementedError

    @abstractmethod
    def cancel_order(
        self,
        *,
        mode_epoch: int,
        symbol: str,
        client_order_id: UUID,
        exchange_order_id: str | None
    ) -> bool:
        raise NotImplementedError
