from dataclasses import dataclass
from decimal import Decimal

from engine.money import quantize_down, to_decimal


@dataclass(frozen=True)
class SymbolFilters:
    step_size: Decimal
    tick_size: Decimal
    min_qty: Decimal
    max_qty: Decimal
    min_notional: Decimal


@dataclass(frozen=True)
class FilterValidation:
    ok: bool
    qty: Decimal
    price: Decimal
    reason: str = ""


def validate_and_quantize_order(
    *,
    qty: Decimal,
    price: Decimal,
    filters: SymbolFilters,
) -> FilterValidation:
    q_qty = quantize_down(to_decimal(qty), filters.step_size)
    q_price = quantize_down(to_decimal(price), filters.tick_size)

    if q_qty <= Decimal(0) or q_price <= Decimal(0):
        return FilterValidation(
            False, Decimal(0), Decimal(0), "Quantized qty or price is zero"
        )

    if q_qty < filters.min_qty:
        return FilterValidation(False, q_qty, q_price, "Below LOT_SIZE min_qty")

    if q_qty > filters.max_qty:
        return FilterValidation(False, q_qty, q_price, "Exceeds LOT_SIZE max_qty")

    notional = q_qty * q_price
    if notional < filters.min_notional:
        return FilterValidation(False, q_qty, q_price, "Below MIN_NOTIONAL")

    return FilterValidation(True, q_qty, q_price, "OK")
