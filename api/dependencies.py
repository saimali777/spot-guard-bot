from dataclasses import dataclass
from decimal import Decimal
import logging
import os

from adapters.binance_spot_adapter import BinanceSpotAdapter
from adapters.paperview_adapter import PaperViewAdapter
from db.repository import PostgresRepository
from engine.enums import ProviderId, SessionState
from engine.state_machine import SessionSnapshot

logger = logging.getLogger(__name__)


@dataclass
class AppRuntime:
    snapshot: SessionSnapshot
    paperview: PaperViewAdapter
    binance_spot: BinanceSpotAdapter
    idempotency_cache: dict[tuple[int, str], dict]
    idempotency_hashes: dict[tuple[int, str], str]
    in_flight_keys: set[tuple[int, str]]
    repository: PostgresRepository | None = None

    @property
    def persistence_enabled(self) -> bool:
        return self.repository is not None


def create_default_runtime() -> AppRuntime:
    dsn = os.getenv("DATABASE_URL", "").strip()
    repo = PostgresRepository(dsn=dsn) if dsn else None

    snap = SessionSnapshot(
        provider_id=ProviderId.PAPERVIEW.value,
        mode_epoch=1,
        cycle_key="2026-12",
        state=SessionState.DISARMED_IDLE,
        base_amount=Decimal("100"),
        daily_limit=3,
        trades_used=0,
        extra_limit_approved=0,
        daily_realized_pnl=Decimal("0"),
        daily_loss_locked=False,
        active_flight_orders=0,
        session_version=1,
    )

    if repo is not None:
        try:
            snap = repo.fetch_session()
        except Exception as exc:
            logger.warning(
                "Failed to load initial session from PostgreSQL; keeping default snapshot in memory: %s",
                exc,
            )

    return AppRuntime(
        snapshot=snap,
        paperview=PaperViewAdapter(),
        binance_spot=BinanceSpotAdapter(live_submit_enabled=False),
        idempotency_cache={},
        idempotency_hashes={},
        in_flight_keys=set(),
        repository=repo,
    )


RUNTIME = create_default_runtime()


def get_runtime() -> AppRuntime:
    return RUNTIME