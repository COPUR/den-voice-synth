from __future__ import annotations

import hashlib
import importlib.util
import os
from pathlib import Path
import time

import numpy as np
import pytest
import soundfile as sf

from den_voice_synth.config import MODEL_ID, MODEL_REVISION, SAMPLE_RATE, Settings
from den_voice_synth.engine import KizaganVoxCpmEngine, resolve_reference_wav

TURKISH_FIVE_SECOND_UTTERANCE = (
    "Merhaba, bugün elektrikli araç batarya teknolojilerindeki yeni gelişmeleri "
    "birlikte inceliyoruz."
)


@pytest.mark.integration
def test_real_kizagan_turkish_five_second_smoke(tmp_path: Path) -> None:
    if importlib.util.find_spec("torch") is None or importlib.util.find_spec("voxcpm") is None:
        pytest.skip("Optional kizagan dependencies (torch/voxcpm) are not installed in this environment")

    settings = Settings.from_env()
    device = os.getenv("DEN_VOICE_SYNTH_DEVICE", settings.device).strip().lower() or "auto"
    engine = KizaganVoxCpmEngine(model_dir=settings.model_dir, device=device)
    if not engine.is_model_ready():
        pytest.skip(f"Kizagan-TTS weights not present at {settings.model_dir}")

    reference_wav = resolve_reference_wav(
        requested=None,
        voice_id="kizagan-quickstart",
        model_dir=settings.model_dir,
        allowed_ref_dir=settings.allowed_reference_dir,
    )
    output_wav = tmp_path / "kizagan_tr_smoke.wav"

    started = time.perf_counter()
    artifact = engine.synthesize(
        text=TURKISH_FIVE_SECOND_UTTERANCE,
        locale="tr",
        voice_id="kizagan-quickstart",
        reference_wav=reference_wav,
        output_path=output_wav,
        cfg=2.0,
        steps=16,
        seed=42,
    )
    elapsed_s = time.perf_counter() - started

    assert output_wav.is_file() and output_wav.stat().st_size > 0
    info = sf.info(str(output_wav))
    samples, sr = sf.read(str(output_wav), dtype="float32", always_2d=False)

    assert info.samplerate == SAMPLE_RATE == 48000
    assert sr == 48000
    assert info.channels == 1
    assert samples.ndim == 1
    assert np.isfinite(samples).all()
    assert float(np.max(np.abs(samples))) > 1e-4
    assert artifact.duration_sec >= 5.0
    assert artifact.sha256 == hashlib.sha256(output_wav.read_bytes()).hexdigest()

    rtf = elapsed_s / artifact.duration_sec
    print(
        f"[DEN-69 KIZAGAN SMOKE] model={MODEL_ID}@{MODEL_REVISION} device={device} "
        f"duration_s={artifact.duration_sec:.3f} wall_s={elapsed_s:.3f} rtf={rtf:.3f} "
        f"sr={info.samplerate} channels={info.channels} sha256={artifact.sha256}"
    )
