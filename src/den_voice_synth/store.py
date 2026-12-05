from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import secrets
import sqlite3
import threading
from typing import Any

TRACEPARENT_RE = re.compile(r"^00-(?!0{32})[0-9a-f]{32}-(?!0{16})[0-9a-f]{16}-[0-9a-f]{2}$")
IDEMPOTENCY_TTL = timedelta(hours=24)


def normalize_or_generate_traceparent(raw: str | None) -> str:
    candidate = (raw or "").strip().lower()
    if TRACEPARENT_RE.match(candidate):
        return candidate
    trace_id = secrets.token_hex(16)
    span_id = secrets.token_hex(8)
    return f"00-{trace_id}-{span_id}-01"


def stable_request_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def build_voice_synthesized_event(
    *,
    event_id: str,
    occurred_at: str,
    traceparent: str,
    mandate_id: str | None,
    payload: dict[str, Any],
) -> dict[str, Any]:
    headers: dict[str, str] = {
        "ce_id": event_id,
        "ce_type": "den.media.voice.synthesized.v1",
        "ce_specversion": "1.0",
        "ce_source": "/den-voice-synth/local-tts",
        "ce_time": occurred_at,
        "traceparent": traceparent,
    }
    if mandate_id:
        headers["X-Agent-Mandate-ID"] = mandate_id
    return {
        "id": event_id,
        "topic": "den.media.voice.synthesized.v1",
        "headers": headers,
        "payload": payload,
        "createdAt": occurred_at,
    }


class IdempotencyConflictError(ValueError):
    """Raised when an Idempotency-Key is reused with a different request payload."""


class SqliteOutboxStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS idempotency_receipts (
                  key TEXT PRIMARY KEY,
                  request_hash TEXT NOT NULL,
                  response_json TEXT NOT NULL,
                  created_at TEXT NOT NULL,
                  expires_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS synthesis_jobs (
                  job_id TEXT PRIMARY KEY,
                  wav_path TEXT NOT NULL,
                  created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS event_outbox (
                  id TEXT PRIMARY KEY,
                  topic TEXT NOT NULL,
                  headers_json TEXT NOT NULL,
                  payload_json TEXT NOT NULL,
                  created_at TEXT NOT NULL
                );
                """,
            )

    def find_idempotency(self, key: str, request_hash: str) -> tuple[bool, dict[str, Any] | None]:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT request_hash, response_json, expires_at FROM idempotency_receipts WHERE key = ?",
                (key,),
            ).fetchone()
            if row is None:
                return False, None
            if str(row["expires_at"]) <= now_iso:
                conn.execute("DELETE FROM idempotency_receipts WHERE key = ?", (key,))
                return False, None
            if str(row["request_hash"]) != request_hash:
                raise IdempotencyConflictError(
                    "Idempotency-Key was already used with a different request payload.",
                )
            return True, json.loads(str(row["response_json"]))

    def record_synthesis(
        self,
        *,
        job_id: str,
        idempotency_key: str,
        request_hash: str,
        response_payload: dict[str, Any],
        outbox_event: dict[str, Any],
        wav_path: str,
    ) -> None:
        now = datetime.now(timezone.utc)
        created_at = now.isoformat()
        expires_at = (now + IDEMPOTENCY_TTL).isoformat()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO synthesis_jobs (job_id, wav_path, created_at)
                VALUES (?, ?, ?)
                """,
                (job_id, wav_path, created_at),
            )
            conn.execute(
                """
                INSERT INTO event_outbox (id, topic, headers_json, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    outbox_event["id"],
                    outbox_event["topic"],
                    json.dumps(outbox_event["headers"], ensure_ascii=False),
                    json.dumps(outbox_event["payload"], ensure_ascii=False),
                    outbox_event["createdAt"],
                ),
            )
            conn.execute(
                """
                INSERT OR REPLACE INTO idempotency_receipts (key, request_hash, response_json, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    idempotency_key,
                    request_hash,
                    json.dumps(response_payload, ensure_ascii=False),
                    created_at,
                    expires_at,
                ),
            )

    def get_job_wav_path(self, job_id: str) -> Path | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT wav_path FROM synthesis_jobs WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            if row is None:
                return None
            return Path(str(row["wav_path"]))

    def list_outbox_events(self, limit: int = 50) -> list[dict[str, Any]]:
        bounded = max(1, min(limit, 200))
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, topic, headers_json, payload_json, created_at FROM event_outbox ORDER BY rowid DESC LIMIT ?",
                (bounded,),
            ).fetchall()
        return [
            {
                "id": str(row["id"]),
                "topic": str(row["topic"]),
                "headers": json.loads(str(row["headers_json"])),
                "payload": json.loads(str(row["payload_json"])),
                "createdAt": str(row["created_at"]),
            }
            for row in rows
        ]
