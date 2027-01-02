from dataclasses import dataclass


@dataclass(frozen=True)
class RegimeDecision:
    selected_timeframe: str
    regime_tag: str
    switched: bool


def select_sticky_timeframe(
    *,
    current_timeframe: str,
    candidate_timeframe: str,
    candidate_score: float,
    current_score: float,
    candles_in_current_tf: int,
    min_hold_candles: int = 3,
    switch_margin: float = 0.08,
    regime_tag: str = "TREND",
) -> RegimeDecision:
    if candles_in_current_tf < min_hold_candles:
        return RegimeDecision(current_timeframe, regime_tag, False)

    if (
        candidate_timeframe != current_timeframe
        and (candidate_score - current_score) >= switch_margin
    ):
        return RegimeDecision(candidate_timeframe, regime_tag, True)

    return RegimeDecision(current_timeframe, regime_tag, False)
