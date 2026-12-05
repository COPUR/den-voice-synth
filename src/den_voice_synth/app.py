from __future__ import annotations

import base64
from datetime import datetime, timezone
import hmac
from pathlib import Path
import secrets
from typing import Any, Literal

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from .config import BASE_MODEL, MODEL_ID, MODEL_LICENSE, MODEL_REVISION, SAMPLE_RATE, Settings
from .engine import (
    InvalidReferenceAudioError,
    KizaganVoxCpmEngine,
    ReferencePathForbiddenError,
    resolve_reference_wav,
)
from .ports import OutboxStorePort, VoiceEnginePort
from .store import (
    IdempotencyConflictError,
    SqliteOutboxStore,
    build_voice_synthesized_event,
    normalize_or_generate_traceparent,
    stable_request_hash,
)
from .ui import WEB_UI_HTML


class SynthesizeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=2000)
    locale: Literal["tr", "en"] = "tr"
    voiceId: str = Field(default="kizagan-quickstart", min_length=1, max_length=128)
    referenceWav: str | None = None
    cfg: float = Field(default=2.0, ge=0.5, le=5.0)
    steps: int = Field(default=16, ge=4, le=64)
    seed: int = Field(default=42, ge=0)
    includeWavBase64: bool = False


def _authorize(authorization: str | None, expected_token: str) -> None:
    if not expected_token:
        raise HTTPException(
            status_code=401,
            detail="DEN_VOICE_SYNTH_TOKEN is not configured; local API rejects unauthenticated access.",
        )
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token.")
    supplied = authorization.removeprefix("Bearer ").strip()
    if not hmac.compare_digest(supplied, expected_token):
        raise HTTPException(status_code=401, detail="Invalid operator bearer token.")


def create_app(
    settings: Settings | None = None,
    engine: VoiceEnginePort | None = None,
    store: OutboxStorePort | None = None,
) -> FastAPI:
    cfg = settings or Settings.from_env()
    voice_engine: VoiceEnginePort = engine or KizaganVoxCpmEngine(cfg.model_dir, device=cfg.device)
    outbox_store: OutboxStorePort = store or SqliteOutboxStore(cfg.state_db)

    application = FastAPI(
        title="DEN Voice Synth API",
        version="0.1.0",
        description="Self-hosted local Kizagan-TTS v1.0 voice synthesis microservice",
    )

    @application.exception_handler(HTTPException)
    async def http_exc_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        code = {
            400: "bad_request",
            401: "unauthorized",
            403: "forbidden",
            404: "not_found",
            409: "conflict",
        }.get(exc.status_code, "error")
        headers = {"WWW-Authenticate": 'Bearer realm="den-voice-synth"'} if exc.status_code == 401 else None
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc.detail), "code": code}, headers=headers)

    @application.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "den-voice-synth",
            "modelId": MODEL_ID,
            "modelRevision": MODEL_REVISION,
            "license": MODEL_LICENSE,
            "modelReady": voice_engine.is_model_ready(),
            "localOnly": True,
        }

    @application.get("/", response_class=HTMLResponse)
    def web_ui() -> HTMLResponse:
        return HTMLResponse(content=WEB_UI_HTML)

    @application.get("/api/v1/tts/models")
    def list_models(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        _authorize(authorization, cfg.operator_token)
        quickstart_path = cfg.model_dir / "examples" / "quickstart.wav"
        return {
            "modelId": MODEL_ID,
            "baseModel": BASE_MODEL,
            "revision": MODEL_REVISION,
            "license": MODEL_LICENSE,
            "sampleRate": SAMPLE_RATE,
            "presets": [
                {
                    "id": "kizagan-quickstart",
                    "label": "Kizagan Quickstart Reference (TR)",
                    "locale": "tr",
                    "referenceWav": str(quickstart_path) if quickstart_path.is_file() else None,
                },
                {
                    "id": "kizagan-default",
                    "label": "Kizagan Default Speaker (No Reference)",
                    "locale": "en",
                    "referenceWav": None,
                },
            ],
        }

    @application.post("/api/v1/tts/synthesize")
    def synthesize(
        body: SynthesizeRequest,
        response: Response,
        authorization: str | None = Header(default=None),
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        traceparent: str | None = Header(default=None),
        mandate_id: str | None = Header(default=None, alias="X-Agent-Mandate-ID"),
    ) -> dict[str, Any]:
        _authorize(authorization, cfg.operator_token)
        idem_key = (idempotency_key or "").strip()
        if not idem_key:
            raise HTTPException(status_code=400, detail="Idempotency-Key header is required.")

        canonical_text = " ".join(body.text.split())
        if not canonical_text:
            raise HTTPException(status_code=400, detail="text must contain non-whitespace characters.")

        req_hash = stable_request_hash(
            {
                "text": canonical_text,
                "locale": body.locale,
                "voiceId": body.voiceId,
                "referenceWav": body.referenceWav,
                "cfg": body.cfg,
                "steps": body.steps,
                "seed": body.seed,
                "includeWavBase64": body.includeWavBase64,
            },
        )

        try:
            hit, cached = outbox_store.find_idempotency(idem_key, req_hash)
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

        if hit and cached is not None:
            response.status_code = 200
            return {**cached, "idempotentReplay": True}

        try:
            ref_path: Path | None = resolve_reference_wav(
                requested=body.referenceWav,
                voice_id=body.voiceId,
                model_dir=cfg.model_dir,
                allowed_ref_dir=cfg.allowed_reference_dir,
            )
        except ReferencePathForbiddenError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except InvalidReferenceAudioError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        job_id = f"tts_{secrets.token_hex(8)}"
        out_path = (cfg.output_dir / f"{job_id}.wav").resolve()
        artifact = voice_engine.synthesize(
            text=canonical_text,
            locale=body.locale,
            voice_id=body.voiceId,
            reference_wav=ref_path,
            output_path=out_path,
            cfg=body.cfg,
            steps=body.steps,
            seed=body.seed,
        )

        resolved_trace = normalize_or_generate_traceparent(traceparent)
        occurred_at = datetime.now(timezone.utc).isoformat()
        event_id = f"evt_tts_{secrets.token_hex(8)}"
        event_payload: dict[str, Any] = {
            "jobId": job_id,
            "modelId": MODEL_ID,
            "modelRevision": MODEL_REVISION,
            "license": MODEL_LICENSE,
            "locale": body.locale,
            "voiceId": body.voiceId,
            "sampleRate": artifact.sample_rate,
            "durationSec": round(artifact.duration_sec, 4),
            "sha256": artifact.sha256,
            "wavPath": str(artifact.wav_path),
            "localOnly": True,
            "synthesizedAt": occurred_at,
        }
        if mandate_id:
            event_payload["mandateId"] = mandate_id

        outbox_event = build_voice_synthesized_event(
            event_id=event_id,
            occurred_at=occurred_at,
            traceparent=resolved_trace,
            mandate_id=mandate_id,
            payload=event_payload,
        )

        wav_b64: str | None = None
        if body.includeWavBase64:
            wav_b64 = base64.b64encode(artifact.wav_path.read_bytes()).decode("ascii")

        payload: dict[str, Any] = {
            "jobId": job_id,
            "status": "completed",
            "modelId": MODEL_ID,
            "modelRevision": MODEL_REVISION,
            "license": MODEL_LICENSE,
            "locale": body.locale,
            "voiceId": body.voiceId,
            "sampleRate": artifact.sample_rate,
            "durationSec": round(artifact.duration_sec, 4),
            "sha256": artifact.sha256,
            "wavUrl": f"/api/v1/tts/jobs/{job_id}/audio.wav",
            "wavBase64": wav_b64,
            "traceparent": resolved_trace,
            "idempotentReplay": False,
            "outboxEventId": event_id,
        }

        outbox_store.record_synthesis(
            job_id=job_id,
            idempotency_key=idem_key,
            request_hash=req_hash,
            response_payload=payload,
            outbox_event=outbox_event,
            wav_path=str(artifact.wav_path),
        )
        response.status_code = 201
        return payload

    @application.get("/api/v1/tts/jobs/{job_id}/audio.wav")
    def get_job_audio(job_id: str, authorization: str | None = Header(default=None)) -> FileResponse:
        _authorize(authorization, cfg.operator_token)
        wav_path = outbox_store.get_job_wav_path(job_id)
        if wav_path is None or not wav_path.is_file():
            raise HTTPException(status_code=404, detail="Synthesized audio job not found.")
        return FileResponse(path=str(wav_path), media_type="audio/wav", filename=f"{job_id}.wav")

    @application.get("/api/v1/tts/outbox")
    def list_outbox(
        limit: int = 50,
        authorization: str | None = Header(default=None),
    ) -> dict[str, Any]:
        _authorize(authorization, cfg.operator_token)
        return {"items": outbox_store.list_outbox_events(limit=limit)}

    return application


app = create_app()
