from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from engine.cycle_clock import data_age_ms
from engine.enums import ProviderId


@dataclass(frozen=True)
class MarketTick:
    provider_id: ProviderId
    symbol: str
    price: Decimal
    tick_ts: datetime
    timeframe: str = "1h"

    def age_ms(self, server_ts: datetime) -> int:
        return data_age_ms(server_ts, self.tick_ts)

    def is_stale(self, server_ts: datetime, max_stale_ms: int) -> bool:
        return self.age_ms(server_ts) > max_stale_ms
