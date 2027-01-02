from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest

from db.repository import EpochConflictError, PostgresRepository
from engine.enums import SessionState
from engine.state_machine import SessionSnapshot


@dataclass
class _FakeCursor:
    fetchone_queue: list[Any]
    executed: list[tuple[str, tuple[Any, ...] | None]]

    def __enter__(self) -> "_FakeCursor":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    def execute(self, sql: str, params: tuple[Any, ...] | None = None) -> None:
        self.executed.append((sql, params))

    def fetchone(self) -> Any:
        if not self.fetchone_queue:
            return None
        return self.fetchone_queue.pop(0)


@dataclass
class _FakeConn:
    cursor_obj: _FakeCursor
    committed: bool = False
    rolled_back: bool = False

    def __enter__(self) -> "_FakeConn":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    def cursor(self) -> _FakeCursor:
        return self.cursor_obj

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.rolled_back = True


def _sample_snapshot(version: int = 1) -> SessionSnapshot:
    return SessionSnapshot(
        provider_id="paperview",
        mode_epoch=1,
        cycle_key="2026-12",
        state=SessionState.ACTIVE_MONITORING,
        base_amount=Decimal(100),
        daily_limit=3,
        trades_used=0,
        extra_limit_approved=0,
        daily_realized_pnl=Decimal(0),
        daily_loss_locked=False,
        active_flight_orders=0,
        session_version=version,
    )


def test_save_session_cas_increments_version(monkeypatch: pytest.MonkeyPatch):
    cursor = _FakeCursor(fetchone_queue=[(2,)], executed=[])
    conn = _FakeConn(cursor_obj=cursor)
    repo = PostgresRepository(dsn="postgresql://fake")
    monkeypatch.setattr(repo, "_connect", lambda: conn)

    updated = repo.save_session_cas(_sample_snapshot(version=1), expected_version=1)

    assert updated.session_version == 2
    assert conn.committed is True
    assert conn.rolled_back is False


def test_save_session_cas_raises_epoch_conflict(monkeypatch: pytest.MonkeyPatch):
    cursor = _FakeCursor(fetchone_queue=[None], executed=[])
    conn = _FakeConn(cursor_obj=cursor)
    repo = PostgresRepository(dsn="postgresql://fake")
    monkeypatch.setattr(repo, "_connect", lambda: conn)

    with pytest.raises(EpochConflictError):
        repo.save_session_cas(_sample_snapshot(version=1), expected_version=1)

    assert conn.rolled_back is True
    assert conn.committed is False


def test_append_ledger_and_idempotency_executes_both_inserts(
    monkeypatch: pytest.MonkeyPatch,
):
    cursor = _FakeCursor(
        fetchone_queue=[("paperview", "2026-12", Decimal(0)), (Decimal(10000),), (1,)],
        executed=[],
    )
    conn = _FakeConn(cursor_obj=cursor)
    repo = PostgresRepository(dsn="postgresql://fake")
    monkeypatch.setattr(repo, "_connect", lambda: conn)

    repo.append_ledger_and_idempotency(
        mode_epoch=1,
        idempotency_key="idem-key-123456",
        client_order_id=uuid4(),
        entry_type="FILL",
        amount_delta=Decimal("-0.20020000"),
        response_payload={"accepted": True, "status": "FILLED"},
    )

    assert len(cursor.executed) == 5
    assert "FOR UPDATE" in cursor.executed[0][0]
    assert "INSERT INTO ledger_entries" in cursor.executed[3][0]
    assert "INSERT INTO order_idempotency" in cursor.executed[4][0]
    assert conn.committed is True
