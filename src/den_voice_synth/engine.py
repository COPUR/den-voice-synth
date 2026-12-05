from __future__ import annotations

import hashlib
from pathlib import Path
import threading
from typing import Any

import numpy as np
import soundfile as sf

from .config import SAMPLE_RATE
from .ports import SynthesisArtifact


class ReferencePathForbiddenError(PermissionError):
    """Raised when a reference WAV path escapes allowed local directories."""


class InvalidReferenceAudioError(ValueError):
    """Raised when a reference WAV is missing, unreadable, or non-mono."""


def validate_reference_wav(path: Path) -> dict[str, Any]:
    if not path.is_file() or path.stat().st_size == 0:
        raise InvalidReferenceAudioError("referenceWav must point to an existing non-empty WAV file")
    try:
        samples, sample_rate = sf.read(str(path), dtype="float32", always_2d=True)
        info = sf.info(str(path))
    except Exception as exc:  # pragma: no cover - soundfile decode error path
        raise InvalidReferenceAudioError(f"referenceWav is not readable audio: {exc}") from exc
    if samples.shape[0] == 0 or samples.shape[1] != 1 or info.channels != 1 or not np.isfinite(samples).all():
        raise InvalidReferenceAudioError("referenceWav must contain finite, non-empty mono audio")
    return {
        "sample_rate": int(sample_rate),
        "frames": int(samples.shape[0]),
        "duration_s": float(samples.shape[0]) / float(sample_rate),
    }


def resolve_reference_wav(
    *,
    requested: str | None,
    voice_id: str,
    model_dir: Path,
    allowed_ref_dir: Path | None,
) -> Path | None:
    if requested:
        candidate = Path(requested).expanduser().resolve()
        allowed_roots = [ (model_dir / "examples").resolve() ]
        if allowed_ref_dir is not None:
            allowed_roots.append(allowed_ref_dir.resolve())
        if not any(candidate.is_relative_to(root) for root in allowed_roots):
            raise ReferencePathForbiddenError(
                "referenceWav must reside under the model examples directory or DEN_VOICE_SYNTH_ALLOWED_REF_DIR",
            )
        validate_reference_wav(candidate)
        return candidate

    if voice_id == "kizagan-quickstart":
        quickstart = (model_dir / "examples" / "quickstart.wav").resolve()
        if quickstart.is_file():
            validate_reference_wav(quickstart)
            return quickstart
    return None


def select_torch_device(preferred: str, torch_module: Any) -> str:
    if preferred and preferred != "auto":
        return preferred
    if torch_module.cuda.is_available():
        return "cuda"
    mps_backend = getattr(torch_module.backends, "mps", None)
    if mps_backend is not None and mps_backend.is_available():
        return "mps"
    return "cpu"


class KizaganVoxCpmEngine:
    """Self-hosted Kizagan-TTS v1.0 (openbmb/VoxCPM2) local inference adapter."""

    def __init__(self, model_dir: Path, device: str = "auto") -> None:
        self.model_dir = model_dir
        self.device = device
        self._lock = threading.Lock()
        self._model: Any | None = None

    def is_model_ready(self) -> bool:
        return (
            (self.model_dir / "config.json").is_file()
            and (self.model_dir / "model.safetensors").is_file()
            and (self.model_dir / "audiovae.pth").is_file()
        )

    def _get_or_load_model(self) -> Any:
        if self._model is not None:
            return self._model
        with self._lock:
            if self._model is not None:
                return self._model
            if not self.is_model_ready():
                raise RuntimeError(
                    f"Kizagan-TTS model files not complete in {self.model_dir}; "
                    "expected config.json, model.safetensors, and audiovae.pth",
                )
            import torch
            from voxcpm import VoxCPM

            target_device = select_torch_device(self.device, torch)
            self._model = VoxCPM.from_pretrained(
                str(self.model_dir),
                device=target_device,
                load_denoiser=False,
                optimize=False,
            )
            return self._model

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
        del locale, voice_id
        model = self._get_or_load_model()
        canonical_text = " ".join(text.split())
        if not canonical_text:
            raise ValueError("text must be non-empty")

        kwargs: dict[str, Any] = {
            "text": canonical_text,
            "cfg_value": float(cfg),
            "inference_timesteps": int(steps),
            "seed": int(seed),
            "min_len": 2,
            "max_len": 1024,
            "normalize": False,
            "denoise": False,
            "retry_badcase": False,
        }
        if reference_wav is not None:
            kwargs["reference_wav_path"] = str(reference_wav)

        with self._lock:
            wav = model.generate(**kwargs)

        samples = np.asarray(wav, dtype=np.float32).reshape(-1)
        if samples.size == 0 or not np.isfinite(samples).all():
            raise RuntimeError("Kizagan-TTS returned empty or non-finite audio")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        sample_rate = int(getattr(getattr(model, "tts_model", None), "sample_rate", SAMPLE_RATE) or SAMPLE_RATE)
        sf.write(str(output_path), samples, sample_rate, subtype="FLOAT")
        digest = hashlib.sha256(output_path.read_bytes()).hexdigest()
        duration_sec = float(samples.size) / float(sample_rate)
        return SynthesisArtifact(
            wav_path=output_path,
            sample_rate=sample_rate,
            duration_sec=duration_sec,
            sha256=digest,
        )
