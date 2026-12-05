from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys
import types

import numpy as np
import pytest
import soundfile as sf

from den_voice_synth.config import MODEL_ID, MODEL_LICENSE, MODEL_REVISION, SAMPLE_RATE, Settings
from den_voice_synth.engine import (
    InvalidReferenceAudioError,
    KizaganVoxCpmEngine,
    ReferencePathForbiddenError,
    resolve_reference_wav,
    select_torch_device,
    validate_reference_wav,
)
from den_voice_synth.store import (
    TRACEPARENT_RE,
    IdempotencyConflictError,
    SqliteOutboxStore,
    build_voice_synthesized_event,
    normalize_or_generate_traceparent,
    stable_request_hash,
)


def _write_wav(path: Path, samples: np.ndarray, sr: int = SAMPLE_RATE) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), samples, sr, subtype="FLOAT")
    return path


def test_traceparent_and_sqlite_outbox_store(tmp_path: Path) -> None:
    all_zero_trace = "00-00000000000000000000000000000000-00f067aa0ba902b7-01"
    all_zero_span = "00-4bf92f3577b34da6a3ce929d0e0e4736-0000000000000000-01"
    valid = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"

    assert normalize_or_generate_traceparent(valid) == valid
    assert TRACEPARENT_RE.match(normalize_or_generate_traceparent(all_zero_trace))
    assert TRACEPARENT_RE.match(normalize_or_generate_traceparent(all_zero_span))

    db_path = tmp_path / "outbox.sqlite3"
    store = SqliteOutboxStore(db_path)
    req_hash = stable_request_hash({"text": "Merhaba"})
    hit, payload = store.find_idempotency("k1", req_hash)
    assert (hit, payload) == (False, None)

    event = build_voice_synthesized_event(
        event_id="evt_1",
        occurred_at="2026-12-05T06:00:00+00:00",
        traceparent=valid,
        mandate_id="m1",
        payload={
            "jobId": "tts_1",
            "modelId": MODEL_ID,
            "modelRevision": MODEL_REVISION,
            "license": MODEL_LICENSE,
            "locale": "tr",
            "voiceId": "kizagan-quickstart",
            "sampleRate": SAMPLE_RATE,
            "durationSec": 1.2,
            "sha256": "a" * 64,
            "wavPath": str(tmp_path / "tts_1.wav"),
            "localOnly": True,
            "synthesizedAt": "2026-12-05T06:00:00+00:00",
        },
    )
    store.record_synthesis(
        job_id="tts_1",
        idempotency_key="k1",
        request_hash=req_hash,
        response_payload={"jobId": "tts_1"},
        outbox_event=event,
        wav_path=str(tmp_path / "tts_1.wav"),
    )

    assert store.find_idempotency("k1", req_hash) == (True, {"jobId": "tts_1"})
    with pytest.raises(IdempotencyConflictError):
        store.find_idempotency("k1", "different-hash")

    assert store.get_job_wav_path("tts_1") == tmp_path / "tts_1.wav"
    assert store.get_job_wav_path("missing") is None
    assert len(store.list_outbox_events()) == 1

    # Expired receipt branch
    expired = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("UPDATE idempotency_receipts SET expires_at = ? WHERE key = ?", (expired, "k1"))
    assert store.find_idempotency("k1", req_hash) == (False, None)


def test_reference_validation_device_selection_and_kizagan_engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    model_dir = tmp_path / "model"
    ref_mono = _write_wav(model_dir / "examples" / "quickstart.wav", np.ones(4800, dtype=np.float32) * 0.1)
    ref_stereo = _write_wav(
        model_dir / "examples" / "stereo.wav",
        np.ones((4800, 2), dtype=np.float32) * 0.1,
    )
    ref_outside = _write_wav(tmp_path / "outside.wav", np.ones(4800, dtype=np.float32) * 0.1)

    info = validate_reference_wav(ref_mono)
    assert info["sample_rate"] == SAMPLE_RATE

    with pytest.raises(InvalidReferenceAudioError):
        validate_reference_wav(tmp_path / "missing.wav")
    with pytest.raises(InvalidReferenceAudioError):
        validate_reference_wav(ref_stereo)

    assert resolve_reference_wav(requested=None, voice_id="kizagan-quickstart", model_dir=model_dir, allowed_ref_dir=None) == ref_mono.resolve()
    assert resolve_reference_wav(requested=None, voice_id="kizagan-default", model_dir=model_dir, allowed_ref_dir=None) is None
    assert resolve_reference_wav(requested=str(ref_outside), voice_id="kizagan-default", model_dir=model_dir, allowed_ref_dir=tmp_path) == ref_outside.resolve()

    with pytest.raises(ReferencePathForbiddenError):
        resolve_reference_wav(requested=str(ref_outside), voice_id="kizagan-default", model_dir=model_dir, allowed_ref_dir=None)

    fake_torch_cuda = types.SimpleNamespace(
        cuda=types.SimpleNamespace(is_available=lambda: True),
        backends=types.SimpleNamespace(mps=types.SimpleNamespace(is_available=lambda: True)),
    )
    fake_torch_mps = types.SimpleNamespace(
        cuda=types.SimpleNamespace(is_available=lambda: False),
        backends=types.SimpleNamespace(mps=types.SimpleNamespace(is_available=lambda: True)),
    )
    fake_torch_cpu = types.SimpleNamespace(
        cuda=types.SimpleNamespace(is_available=lambda: False),
        backends=types.SimpleNamespace(mps=types.SimpleNamespace(is_available=lambda: False)),
    )
    assert select_torch_device("cpu", fake_torch_cuda) == "cpu"
    assert select_torch_device("auto", fake_torch_cuda) == "cuda"
    assert select_torch_device("auto", fake_torch_mps) == "mps"
    assert select_torch_device("auto", fake_torch_cpu) == "cpu"

    engine = KizaganVoxCpmEngine(model_dir, device="cpu")
    assert engine.is_model_ready() is False
    with pytest.raises(RuntimeError, match="not complete"):
        engine.synthesize(
            text="Merhaba",
            locale="tr",
            voice_id="kizagan-quickstart",
            reference_wav=ref_mono,
            output_path=tmp_path / "out.wav",
            cfg=2.0,
            steps=16,
            seed=42,
        )

    (model_dir / "config.json").write_text("{}", encoding="utf-8")
    (model_dir / "model.safetensors").write_bytes(b"stub")
    (model_dir / "audiovae.pth").write_bytes(b"stub")
    assert engine.is_model_ready() is True

    class FakeVoxCpmModel:
        tts_model = types.SimpleNamespace(sample_rate=48000)

        def generate(self, **kwargs):
            assert kwargs["text"] == "Merhaba dunya"
            assert kwargs["reference_wav_path"] == str(ref_mono)
            return np.sin(np.linspace(0, 10, 4800, dtype=np.float32)) * 0.2

    class FakeVoxCPM:
        @staticmethod
        def from_pretrained(path, device, load_denoiser, optimize):
            assert path == str(model_dir)
            assert device == "cpu"
            assert load_denoiser is False
            assert optimize is False
            return FakeVoxCpmModel()

    monkeypatch.setitem(sys.modules, "torch", fake_torch_cpu)
    monkeypatch.setitem(sys.modules, "voxcpm", types.SimpleNamespace(VoxCPM=FakeVoxCPM))

    artifact = engine.synthesize(
        text="  Merhaba   dunya ",
        locale="tr",
        voice_id="kizagan-quickstart",
        reference_wav=ref_mono,
        output_path=tmp_path / "out" / "speech.wav",
        cfg=2.0,
        steps=16,
        seed=42,
    )
    assert artifact.sample_rate == 48000
    assert artifact.duration_sec == pytest.approx(0.1)
    assert len(artifact.sha256) == 64

    with pytest.raises(ValueError, match="non-empty"):
        engine.synthesize(
            text="   ",
            locale="tr",
            voice_id="kizagan-default",
            reference_wav=None,
            output_path=tmp_path / "empty.wav",
            cfg=2.0,
            steps=16,
            seed=42,
        )

    # Exercise Settings.from_env defaults
    monkeypatch.setenv("DEN_VOICE_SYNTH_TOKEN", "tok")
    monkeypatch.setenv("DEN_VOICE_SYNTH_ALLOWED_REF_DIR", str(tmp_path))
    cfg = Settings.from_env()
    assert cfg.operator_token == "tok"
    assert cfg.allowed_reference_dir == tmp_path.resolve()
    assert json.loads((model_dir / "config.json").read_text(encoding="utf-8")) == {}
