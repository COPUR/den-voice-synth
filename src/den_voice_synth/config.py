from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

MODEL_ID = "AlicanKiraz0/Kizagan-TTS-v1.0"
BASE_MODEL = "openbmb/VoxCPM2"
MODEL_LICENSE = "Apache-2.0"
MODEL_REVISION = "a22aac87ee3d84c3757f06efec5cfa08f426e02b"
SAMPLE_RATE = 48000


def default_model_dir() -> Path:
    return Path.home() / ".cache" / "den-voice-synth" / "models" / "Kizagan-TTS-v1.0-a22aac87"


@dataclass(frozen=True)
class Settings:
    operator_token: str
    model_dir: Path
    output_dir: Path
    state_db: Path
    device: str
    allowed_reference_dir: Path | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        model_dir = Path(os.getenv("DEN_VOICE_SYNTH_MODEL_DIR", str(default_model_dir()))).expanduser()
        output_dir = Path(os.getenv("DEN_VOICE_SYNTH_OUTPUT_DIR", "./.runtime/outputs")).expanduser()
        state_db = Path(os.getenv("DEN_VOICE_SYNTH_STATE_DB", "./.runtime/outbox.sqlite3")).expanduser()
        ref_dir_raw = os.getenv("DEN_VOICE_SYNTH_ALLOWED_REF_DIR", "").strip()
        allowed_ref_dir = Path(ref_dir_raw).expanduser().resolve() if ref_dir_raw else None
        return cls(
            operator_token=os.getenv("DEN_VOICE_SYNTH_TOKEN", "").strip(),
            model_dir=model_dir,
            output_dir=output_dir,
            state_db=state_db,
            device=os.getenv("DEN_VOICE_SYNTH_DEVICE", "auto").strip().lower() or "auto",
            allowed_reference_dir=allowed_ref_dir,
        )
