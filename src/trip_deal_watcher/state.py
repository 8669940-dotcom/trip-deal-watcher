from __future__ import annotations

import errno
import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Self


@dataclass(frozen=True)
class Candidate:
    origin: str
    destination: str
    outbound: date
    return_date: date

    def values(self) -> tuple[str, str, str, str]:
        return (
            self.origin,
            self.destination,
            self.outbound.isoformat(),
            self.return_date.isoformat(),
        )


@dataclass(frozen=True)
class Track:
    candidate: Candidate
    active: bool


@dataclass(frozen=True)
class Pending:
    candidate: Candidate
    version: int


@dataclass(frozen=True)
class PendingTelegram:
    candidate: Candidate
    total: int
    text: str
    departure: datetime


class RunInProgress(RuntimeError):
    pass


_SCHEMA = """
CREATE TABLE IF NOT EXISTS candidates (
    origin TEXT NOT NULL,
    destination TEXT NOT NULL,
    outbound TEXT NOT NULL,
    return_date TEXT NOT NULL,
    source TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    pending INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (origin, destination, outbound, return_date)
);
CREATE TABLE IF NOT EXISTS tracks (
    origin TEXT NOT NULL,
    destination TEXT NOT NULL,
    outbound TEXT NOT NULL,
    return_date TEXT NOT NULL,
    active INTEGER NOT NULL,
    PRIMARY KEY (origin, destination, outbound, return_date)
);
CREATE TABLE IF NOT EXISTS gmail_messages (
    message_id TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS request_cache (
    cache_key TEXT PRIMARY KEY,
    fetched_at REAL NOT NULL,
    response TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS api_calls (
    month TEXT PRIMARY KEY,
    used INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS results (
    id INTEGER PRIMARY KEY,
    origin TEXT NOT NULL,
    destination TEXT NOT NULL,
    outbound TEXT NOT NULL,
    return_date TEXT NOT NULL,
    checked_at TEXT NOT NULL,
    result TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications (
    origin TEXT NOT NULL,
    destination TEXT NOT NULL,
    outbound TEXT NOT NULL,
    return_date TEXT NOT NULL,
    channel TEXT NOT NULL,
    total INTEGER NOT NULL,
    sent_at TEXT NOT NULL,
    PRIMARY KEY (origin, destination, outbound, return_date, channel)
);
CREATE TABLE IF NOT EXISTS telegram_outbox (
    origin TEXT NOT NULL,
    destination TEXT NOT NULL,
    outbound TEXT NOT NULL,
    return_date TEXT NOT NULL,
    total INTEGER NOT NULL,
    text TEXT NOT NULL,
    departure TEXT NOT NULL,
    PRIMARY KEY (origin, destination, outbound, return_date)
);
"""

_SCHEDULE = "origin = ? AND destination = ? AND outbound = ? AND return_date = ?"
_SCHEDULE_ORDER = "outbound, return_date, origin, destination"


def _candidate(row: sqlite3.Row) -> Candidate:
    return Candidate(
        row["origin"],
        row["destination"],
        date.fromisoformat(row["outbound"]),
        date.fromisoformat(row["return_date"]),
    )


class State:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path, timeout=10)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_SCHEMA)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._db.close()

    @contextmanager
    def run_lock(self) -> Iterator[None]:
        """Serialize checks sharing this state file, including notification delivery."""
        lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        with lock_path.open("a+b") as handle:
            try:
                if os.name == "nt":
                    import msvcrt

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                if error.errno not in {errno.EAGAIN, errno.EACCES, errno.EDEADLK}:
                    raise
                raise RunInProgress("같은 상태 파일로 다른 점검이 실행 중입니다.") from None
            yield

    def add_candidate(self, candidate: Candidate, source: str = "manual") -> bool:
        with self._db:
            return self._enqueue(candidate, source)

    def _enqueue(self, candidate: Candidate, source: str, *, new_event: bool = False) -> bool:
        cursor = self._db.execute(
            """
            INSERT INTO candidates (origin, destination, outbound, return_date, source)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (origin, destination, outbound, return_date)
            DO UPDATE SET
                source = excluded.source, version = candidates.version + 1, pending = 1
            WHERE candidates.pending = 0 OR ?
            """,
            (*candidate.values(), source, new_event),
        )
        return cursor.rowcount > 0

    def candidates(self) -> list[Candidate]:
        rows = self._db.execute(f"SELECT * FROM candidates ORDER BY {_SCHEDULE_ORDER}")
        return [_candidate(row) for row in rows]

    def pending_candidates(self) -> list[Pending]:
        rows = self._db.execute(
            f"SELECT * FROM candidates WHERE pending = 1 ORDER BY {_SCHEDULE_ORDER}"
        )
        return [Pending(_candidate(row), row["version"]) for row in rows]

    def add_track(self, candidate: Candidate, active: bool = False) -> bool:
        """Add a proposed track. An existing user confirmation is preserved."""
        with self._db:
            cursor = self._db.execute(
                """
                INSERT OR IGNORE INTO tracks (origin, destination, outbound, return_date, active)
                VALUES (?, ?, ?, ?, ?)
                """,
                (*candidate.values(), active),
            )
        return cursor.rowcount > 0

    def set_track_active(self, candidate: Candidate, active: bool) -> bool:
        with self._db:
            cursor = self._db.execute(
                f"UPDATE tracks SET active = ? WHERE {_SCHEDULE}", (active, *candidate.values())
            )
        return cursor.rowcount > 0

    def tracks(self, active_only: bool = False) -> list[Track]:
        rows = self._db.execute(
            f"SELECT * FROM tracks WHERE active = 1 OR ? ORDER BY {_SCHEDULE_ORDER}",
            (not active_only,),
        )
        return [Track(_candidate(row), bool(row["active"])) for row in rows]

    def has_gmail_message(self, message_id: str) -> bool:
        return (
            self._db.execute(
                "SELECT 1 FROM gmail_messages WHERE message_id = ?", (message_id,)
            ).fetchone()
            is not None
        )

    def record_gmail_message(self, message_id: str, candidate: Candidate | None) -> bool:
        """Record an examined message and enqueue an exact match in one transaction."""
        with self._db:
            cursor = self._db.execute(
                "INSERT OR IGNORE INTO gmail_messages (message_id) VALUES (?)", (message_id,)
            )
            if not cursor.rowcount or candidate is None:
                return False
            return self._enqueue(candidate, "gmail", new_event=True)

    def get_cache(self, cache_key: str, now: datetime, ttl: timedelta) -> dict | None:
        if ttl <= timedelta(0):
            return None
        row = self._db.execute(
            """
            SELECT response FROM request_cache
            WHERE cache_key = ? AND fetched_at > ? AND fetched_at <= ?
            """,
            (cache_key, (now - ttl).timestamp(), now.timestamp()),
        ).fetchone()
        return json.loads(row["response"]) if row else None

    def put_cache(self, cache_key: str, now: datetime, response: dict) -> None:
        with self._db:
            self._db.execute(
                """
                INSERT INTO request_cache (cache_key, fetched_at, response) VALUES (?, ?, ?)
                ON CONFLICT (cache_key) DO UPDATE SET
                    fetched_at = excluded.fetched_at, response = excluded.response
                WHERE excluded.fetched_at >= request_cache.fetched_at
                """,
                (cache_key, now.timestamp(), json.dumps(response, ensure_ascii=False)),
            )

    def reserve_call(self, month: str, limit: int) -> bool:
        """Count an outgoing attempt before making it, even if the request fails."""
        with self._db:
            cursor = self._db.execute(
                """
                INSERT INTO api_calls (month, used)
                SELECT ?, 1 WHERE ? > 0
                ON CONFLICT (month) DO UPDATE SET used = api_calls.used + 1
                WHERE api_calls.used < ?
                """,
                (month, limit, limit),
            )
        return cursor.rowcount > 0

    def api_usage(self, month: str) -> int:
        row = self._db.execute("SELECT used FROM api_calls WHERE month = ?", (month,)).fetchone()
        return row["used"] if row else 0

    def record_result(
        self,
        candidate: Candidate,
        result: dict,
        checked_at: datetime,
        queue_version: int | None = None,
    ) -> None:
        """Retain the result and leave any newer queue event pending."""
        with self._db:
            self._db.execute(
                """
                INSERT INTO results (origin, destination, outbound, return_date, checked_at, result)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    *candidate.values(),
                    checked_at.isoformat(),
                    json.dumps(result, ensure_ascii=False),
                ),
            )
            if queue_version is not None:
                self._db.execute(
                    f"UPDATE candidates SET pending = 0 WHERE {_SCHEDULE} AND version = ?",
                    (*candidate.values(), queue_version),
                )

    def has_results(self) -> bool:
        return self._db.execute("SELECT 1 FROM results LIMIT 1").fetchone() is not None

    def last_result(self, candidate: Candidate) -> tuple[datetime, dict] | None:
        row = self._db.execute(
            f"SELECT checked_at, result FROM results WHERE {_SCHEDULE} ORDER BY id DESC LIMIT 1",
            candidate.values(),
        ).fetchone()
        if row is None:
            return None
        return datetime.fromisoformat(row["checked_at"]), json.loads(row["result"])

    def last_notification(self, candidate: Candidate, channel: str) -> int | None:
        row = self._db.execute(
            f"SELECT total FROM notifications WHERE {_SCHEDULE} AND channel = ?",
            (*candidate.values(), channel),
        ).fetchone()
        return row["total"] if row else None

    def has_notifications(self, channel: str) -> bool:
        return (
            self._db.execute(
                "SELECT 1 FROM notifications WHERE channel = ? LIMIT 1", (channel,)
            ).fetchone()
            is not None
        )

    def record_notification(
        self,
        candidate: Candidate,
        channel: str,
        total: int,
        sent_at: datetime,
    ) -> None:
        with self._db:
            self._record_notification(candidate, channel, total, sent_at)

    def _record_notification(
        self,
        candidate: Candidate,
        channel: str,
        total: int,
        sent_at: datetime,
    ) -> None:
        self._db.execute(
            """
            INSERT INTO notifications
                (origin, destination, outbound, return_date, channel, total, sent_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (origin, destination, outbound, return_date, channel)
            DO UPDATE SET total = excluded.total, sent_at = excluded.sent_at
            """,
            (*candidate.values(), channel, total, sent_at.isoformat()),
        )

    def queue_telegram(
        self,
        candidate: Candidate,
        total: int,
        text: str,
        departure: datetime,
    ) -> None:
        with self._db:
            self._db.execute(
                """
                INSERT INTO telegram_outbox
                    (origin, destination, outbound, return_date, total, text, departure)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (origin, destination, outbound, return_date)
                DO UPDATE SET
                    total = excluded.total, text = excluded.text, departure = excluded.departure
                """,
                (*candidate.values(), total, text, departure.isoformat()),
            )

    def pending_telegram(self) -> list[PendingTelegram]:
        rows = self._db.execute(f"SELECT * FROM telegram_outbox ORDER BY total, {_SCHEDULE_ORDER}")
        return [
            PendingTelegram(
                _candidate(row), row["total"], row["text"], datetime.fromisoformat(row["departure"])
            )
            for row in rows
        ]

    def finish_telegram(
        self,
        candidate: Candidate,
        total: int,
        sent_at: datetime | None,
    ) -> None:
        with self._db:
            removed = self._db.execute(
                f"DELETE FROM telegram_outbox WHERE {_SCHEDULE} AND total = ?",
                (*candidate.values(), total),
            )
            if sent_at is not None and removed.rowcount:
                self._record_notification(candidate, "telegram", total, sent_at)
