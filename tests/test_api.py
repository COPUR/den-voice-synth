from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi.testclient import TestClient
import numpy as np
import soundfile as sf

from den_voice_synth.app import create_app
from den_voice_synth.config import MODEL_ID, MODEL_REVISION, SAMPLE_RATE, Settings
from den_voice_synth.ports import SynthesisArtifact
from tests.test_contracts import assert_matches_asyncapi


class StubVoiceEngine:
    def __init__(self, ready: bool = True) -> None:
        self.ready = ready
        self.calls = 0

    def is_model_ready(self) -> bool:
        return self.ready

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
    ) -> SynthesisArtifact:
        del text, locale, voice_id, reference_wav, cfg, steps, seed
        self.calls += 1
        output_path.parent.mkdir(parents=True, exist_ok=True)
        samples = np.sin(np.linspace(0, 20, SAMPLE_RATE // 2, dtype=np.float32)) * 0.15
        sf.write(str(output_path), samples, SAMPLE_RATE, subtype="FLOAT")
        digest = hashlib.sha256(output_path.read_bytes()).hexdigest()
        return SynthesisArtifact(
            wav_path=output_path,
            sample_rate=SAMPLE_RATE,
            duration_sec=0.5,
            sha256=digest,
        )


def _make_client(tmp_path: Path, token: str = "test-local-op-tok") -> tuple[TestClient, StubVoiceEngine]:
    model_dir = tmp_path / "model"
    (model_dir / "examples").mkdir(parents=True, exist_ok=True)
    sf.write(
        str(model_dir / "examples" / "quickstart.wav"),
        np.ones(2400, dtype=np.float32) * 0.1,
        SAMPLE_RATE,
        subtype="FLOAT",
    )
    settings = Settings(
        operator_token=token,
        model_dir=model_dir,
        output_dir=tmp_path / "outputs",
        state_db=tmp_path / "state.sqlite3",
        device="cpu",
    )
    engine = StubVoiceEngine(ready=True)
    app = create_app(settings=settings, engine=engine)
    return TestClient(app), engine


def test_health_ui_auth_and_synthesis_lifecycle(tmp_path: Path) -> None:
    client, engine = _make_client(tmp_path)

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["modelId"] == MODEL_ID
    assert health.json()["modelRevision"] == MODEL_REVISION
    assert health.json()["localOnly"] is True

    ui = client.get("/")
    assert ui.status_code == 200
    assert "Kizagan-TTS" in ui.text

    # Negative auth checks
    assert client.get("/api/v1/tts/models").status_code == 401
    assert client.get("/api/v1/tts/models", headers={"Authorization": "Bearer wrong"}).status_code == 401

    unconfigured_client, _ = _make_client(tmp_path / "unconfigured", token="")
    assert unconfigured_client.get("/api/v1/tts/models", headers={"Authorization": "Bearer any"}).status_code == 401

    auth = {"Authorization": "Bearer test-local-op-tok"}
    models = client.get("/api/v1/tts/models", headers=auth)
    assert models.status_code == 200
    assert models.json()["sampleRate"] == SAMPLE_RATE

    # Missing Idempotency-Key & blank text
    assert client.post("/api/v1/tts/synthesize", headers=auth, json={"text": "Merhaba"}).status_code == 400
    assert (
        client.post(
            "/api/v1/tts/synthesize",
            headers={**auth, "Idempotency-Key": "k-blank"},
            json={"text": "   "},
        ).status_code
        == 400
    )

    # Path traversal referenceWav blocked (403)
    forbidden = client.post(
        "/api/v1/tts/synthesize",
        headers={**auth, "Idempotency-Key": "k-forb"},
        json={"text": "Merhaba", "referenceWav": "/etc/passwd"},
    )
    assert forbidden.status_code == 403

    # Invalid referenceWav inside allowed path (400)
    bad_wav = tmp_path / "model" / "examples" / "bad.wav"
    bad_wav.write_text("not wav", encoding="utf-8")
    invalid_ref = client.post(
        "/api/v1/tts/synthesize",
        headers={**auth, "Idempotency-Key": "k-badwav"},
        json={"text": "Merhaba", "referenceWav": str(bad_wav)},
    )
    assert invalid_ref.status_code == 400

    # Successful synthesis (201) + AsyncAPI validation
    trace = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
    created = client.post(
        "/api/v1/tts/synthesize",
        headers={
            **auth,
            "Idempotency-Key": "k-synth-1",
            "traceparent": trace,
            "X-Agent-Mandate-ID": "mandate-den65",
        },
        json={
            "text": "Merhaba, elektrikli arac bulteni basliyor.",
            "locale": "tr",
            "voiceId": "kizagan-quickstart",
            "includeWavBase64": True,
        },
    )
    assert created.status_code == 201
    body = created.json()
    assert body["sampleRate"] == 48000
    assert body["idempotentReplay"] is False
    assert body["traceparent"] == trace
    assert body["wavBase64"]

    # Idempotent replay (200) + zero extra engine calls
    replay = client.post(
        "/api/v1/tts/synthesize",
        headers={**auth, "Idempotency-Key": "k-synth-1"},
        json={
            "text": "Merhaba, elektrikli arac bulteni basliyor.",
            "locale": "tr",
            "voiceId": "kizagan-quickstart",
            "includeWavBase64": True,
        },
    )
    assert replay.status_code == 200
    assert replay.json()["idempotentReplay"] is True
    assert engine.calls == 1

    # Conflict on changed payload with same Idempotency-Key (409)
    conflict = client.post(
        "/api/v1/tts/synthesize",
        headers={**auth, "Idempotency-Key": "k-synth-1"},
        json={"text": "Farkli metin", "locale": "tr"},
    )
    assert conflict.status_code == 409

    # Download WAV & verify 404 for unknown job
    wav_res = client.get(body["wavUrl"], headers=auth)
    assert wav_res.status_code == 200
    assert wav_res.headers["content-type"].startswith("audio/wav")
    assert client.get("/api/v1/tts/jobs/missing/audio.wav", headers=auth).status_code == 404

    # Outbox event conforms strictly to AsyncAPI 3.0 schema
    outbox = client.get("/api/v1/tts/outbox", headers=auth)
    assert outbox.status_code == 200
    items = outbox.json()["items"]
    assert len(items) == 1
    assert_matches_asyncapi(items[0])
