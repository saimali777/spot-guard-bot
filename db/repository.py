import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

import psycopg

from engine.enums import SessionState
from engine.state_machine import SessionSnapshot


class EpochConflictError(Exception):
    """Raised when a state update does not match the expected epoch or version."""


def _normalize_session_id(session_id: int | str) -> int:
    if isinstance(session_id, int):
        return session_id
    if session_id == "default":
        return 1
    return int(session_id)


@dataclass
class PostgresRepository:
    dsn: str

    def _connect(self) -> psycopg.Connection[Any]:
        return psycopg.connect(self.dsn)

    def fetch_session(self, session_id: int | str = 1) -> SessionSnapshot:
        sql = """
            SELECT
                provider_id,
                mode_epoch,
                cycle_key,
                state,
                base_amount,
                daily_limit,
                trades_used,
                extra_limit_approved,
                daily_realized_pnl,
                daily_loss_locked,
                active_flight_orders,
                session_version
            FROM sessions
            WHERE session_id = %s
        """
        with self._connect() as conn, conn.cursor() as cur:
            sid = _normalize_session_id(session_id)
            cur.execute(sql, (sid,))
            row = cur.fetchone()
            if row is None:
                raise KeyError(f"Session '{session_id}' not found")

            return SessionSnapshot(
                provider_id=row[0],
                mode_epoch=int(row[1]),
                cycle_key=row[2],
                state=SessionState(row[3]),
                base_amount=Decimal(str(row[4])),
                daily_limit=int(row[5]),
                trades_used=int(row[6]),
                extra_limit_approved=int(row[7]),
                daily_realized_pnl=Decimal(str(row[8])),
                daily_loss_locked=bool(row[9]),
                active_flight_orders=int(row[10]),
                session_version=int(row[11]),
            )

    def save_session_cas(
        self,
        snapshot: SessionSnapshot,
        *,
        expected_version: int,
        session_id: int | str = 1,
    ) -> SessionSnapshot:
        sql = """
            UPDATE sessions
            SET
                provider_id = %s,
                mode_epoch = %s,
                cycle_key = %s,
                state = %s,
                base_amount = %s,
                daily_limit = %s,
                trades_used = %s,
                extra_limit_approved = %s,
                daily_realized_pnl = %s,
                daily_loss_locked = %s,
                active_flight_orders = %s,
                session_version = %s
            WHERE session_id = %s
              AND session_version = %s
            RETURNING session_version
        """
        next_version = expected_version + 1
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                sql,
                (
                    snapshot.provider_id,
                    snapshot.mode_epoch,
                    snapshot.cycle_key,
                    snapshot.state.value,
                    snapshot.base_amount,
                    snapshot.daily_limit,
                    snapshot.trades_used,
                    snapshot.extra_limit_approved,
                    snapshot.daily_realized_pnl,
                    snapshot.daily_loss_locked,
                    snapshot.active_flight_orders,
                    next_version,
                    _normalize_session_id(session_id),
                    expected_version,
                ),
            )
            updated = cur.fetchone()
            if updated is None:
                conn.rollback()
                raise EpochConflictError(
                    f"CAS conflict on session '{session_id}' at version {expected_version}"
                )
            conn.commit()

        return SessionSnapshot(
            provider_id=snapshot.provider_id,
            mode_epoch=snapshot.mode_epoch,
            cycle_key=snapshot.cycle_key,
            state=snapshot.state,
            base_amount=snapshot.base_amount,
            daily_limit=snapshot.daily_limit,
            trades_used=snapshot.trades_used,
            extra_limit_approved=snapshot.extra_limit_approved,
            daily_realized_pnl=snapshot.daily_realized_pnl,
            daily_loss_locked=snapshot.daily_loss_locked,
            active_flight_orders=snapshot.active_flight_orders,
            session_version=int(updated[0]),
        )

    def get_idempotency_record(
        self,
        *,
        mode_epoch: int,
        idempotency_key: str,
    ) -> dict[str, Any] | None:
        sql = """
            SELECT response_json, payload_hash
            FROM order_idempotency
            WHERE mode_epoch = %s AND idempotency_key = %s
        """
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(sql, (mode_epoch, idempotency_key))
            row = cur.fetchone()
            if row is None:
                return None
            raw_payload, payload_hash = row[0], row[1]
            payload = (
                raw_payload
                if isinstance(raw_payload, dict)
                else json.loads(raw_payload)
            )
            return {"response_json": payload, "payload_hash": payload_hash}

    def get_idempotent_response(
        self,
        *,
        mode_epoch: int,
        idempotency_key: str,
    ) -> dict[str, Any] | None:
        record = self.get_idempotency_record(
            mode_epoch=mode_epoch,
            idempotency_key=idempotency_key,
        )
        return record["response_json"] if record is not None else None

    def append_ledger_and_idempotency(
        self,
        *,
        mode_epoch: int,
        idempotency_key: str,
        client_order_id: UUID,
        entry_type: str,
        amount_delta: Decimal,
        response_payload: dict[str, Any],
        payload_hash: str | None = None,
        session_id: int | str = 1,
    ) -> None:
        sid = _normalize_session_id(session_id)
        session_sql = """
            SELECT provider_id, cycle_key, daily_realized_pnl
            FROM sessions
            WHERE session_id = %s
            FOR UPDATE
        """
        seq_sql = """
            SELECT COALESCE(MAX(seq_id), 0) + 1
            FROM ledger_entries
            WHERE session_id = %s
        """
        prev_bal_sql = """
            SELECT balance_after
            FROM ledger_entries
            WHERE session_id = %s
              AND provider_id = %s
              AND mode_epoch = %s
              AND cycle_key = %s
            ORDER BY seq_id DESC
            LIMIT 1
        """
        cycle_bal_sql = """
            SELECT starting_balance
            FROM monthly_cycles
            WHERE provider_id = %s AND mode_epoch = %s AND cycle_key = %s
            ORDER BY cycle_id DESC
            LIMIT 1
        """
        ledger_sql = """
            INSERT INTO ledger_entries (
                session_id,
                provider_id,
                mode_epoch,
                cycle_key,
                entry_type,
                amount,
                balance_after,
                seq_id
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """
        idem_sql = """
            INSERT INTO order_idempotency (
                mode_epoch,
                idempotency_key,
                client_order_id,
                response_json,
                payload_hash
            )
            VALUES (%s, %s, %s, %s::jsonb, %s)
            ON CONFLICT (mode_epoch, idempotency_key) DO UPDATE
            SET payload_hash = COALESCE(order_idempotency.payload_hash, EXCLUDED.payload_hash)
        """
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(session_sql, (sid,))
            sess_row = cur.fetchone()
            if sess_row is None:
                raise KeyError(f"Session '{sid}' not found")
            provider_id, cycle_key, _daily_pnl = sess_row
            cur.execute(prev_bal_sql, (sid, provider_id, mode_epoch, cycle_key))
            prev_row = cur.fetchone()
            if prev_row is not None:
                base_bal = Decimal(str(prev_row[0]))
            else:
                cur.execute(cycle_bal_sql, (provider_id, mode_epoch, cycle_key))
                cyc_row = cur.fetchone()
                base_bal = (
                    Decimal(str(cyc_row[0])) if cyc_row is not None else Decimal(0)
                )
            balance_after = base_bal + Decimal(str(amount_delta))

            cur.execute(seq_sql, (sid,))
            next_seq = cur.fetchone()[0]

            cur.execute(
                ledger_sql,
                (
                    sid,
                    provider_id,
                    mode_epoch,
                    cycle_key,
                    entry_type,
                    amount_delta,
                    balance_after,
                    next_seq,
                ),
            )
            cur.execute(
                idem_sql,
                (
                    mode_epoch,
                    idempotency_key,
                    str(client_order_id),
                    json.dumps(response_payload),
                    payload_hash,
                ),
            )
            conn.commit()

    def ensure_monthly_cycle(
        self,
        *,
        provider_id: str,
        mode_epoch: int,
        cycle_key: str,
        starting_balance: Decimal = Decimal(10000),
    ) -> None:
        select_sql = """
            SELECT 1
            FROM monthly_cycles
            WHERE provider_id = %s AND mode_epoch = %s AND cycle_key = %s
        """
        insert_sql = """
            INSERT INTO monthly_cycles (provider_id, mode_epoch, cycle_key, starting_balance)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT DO NOTHING
        """
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(select_sql, (provider_id, mode_epoch, cycle_key))
            if cur.fetchone() is None:
                cur.execute(
                    insert_sql, (provider_id, mode_epoch, cycle_key, starting_balance)
                )
            conn.commit()
