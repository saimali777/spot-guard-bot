from decimal import Decimal, ROUND_DOWN

PRECISION_8 = Decimal("0.00000001")


def to_decimal(value: Decimal | int | str) -> Decimal:
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def quantize_down(value: Decimal | int | str, step: Decimal = PRECISION_8) -> Decimal:
    dec = to_decimal(value)
    return dec.quantize(step, rounding=ROUND_DOWN)


def clamp_notional(
    working_cap_today: Decimal,
    risk_budget_usdt: Decimal,
    exchange_max_usdt: Decimal,
) -> Decimal:
    cap = min(working_cap_today, risk_budget_usdt, exchange_max_usdt)
    return quantize_down(max(Decimal("0"), cap))