from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


@dataclass(frozen=True)
class SynthesisArtifact:
    wav_path: Path
    sample_rate: int
    duration_sec: float
    sha256: str


class VoiceEnginePort(Protocol):
    def is_model_ready(self) -> bool: ...

    def synthesize(
        self,
        *,
        text: str,
        locale: str,
        voice_id: str,
        reference_wav: Path | None,
        output_path: Path,
        cfg: float,
        steps: int,
        seed: int,
    ) -> SynthesisArtifact: ...


class OutboxStorePort(Protocol):
    def find_idempotency(self, key: str, request_hash: str) -> tuple[bool, dict[str, Any] | None]: ...

    def record_synthesis(
        self,
        *,
        job_id: str,
        idempotency_key: str,
        request_hash: str,
        response_payload: dict[str, Any],
        outbox_event: dict[str, Any],
        wav_path: str,
    ) -> None: ...

    def get_job_wav_path(self, job_id: str) -> Path | None: ...

    def list_outbox_events(self, limit: int = 50) -> list[dict[str, Any]]: ...
