# `den-voice-synth` (DEN-65)

Self-hosted local TTS & voice synthesis microservice for the `DEN` bounded context (`t65u`).

## Model Provenance (Pinned)
- **Model ID:** `AlicanKiraz0/Kizagan-TTS-v1.0` (`https://huggingface.co/AlicanKiraz0/Kizagan-TTS-v1.0`)
- **Base Model:** `openbmb/VoxCPM2`
- **License:** `Apache-2.0`
- **Pinned Revision:** `a22aac87ee3d84c3757f06efec5cfa08f426e02b`
- **Sample Rate:** `48000 Hz` mono WAV
- **External Cloud TTS Calls:** `None` (100% local CPU/MPS/CUDA execution)

## Local Smoke & Benchmark (`DEN-69`)
- **Hardware / OS:** Apple M1 Max (`32 GB` unified memory), macOS `27.2.1` (`Build 26B131`), FFmpeg `9.1`, Python `3.12.14`, PyTorch `2.15.0`, `voxcpm 2.0.3.post33+gf772e498a`
- **Real Turkish Smoke (`mps` / `float16`):**
  - Direct engine split run: rendered `5.280 s` (`48000 Hz` mono float WAV, `1,013,840` bytes, `sha256: 2cb3380b6378b154449e9d0300d48fd186cab4686ed22874083f52c5dc0ebffb`); cold model load `482.665 s`, synthesis `309.746 s` (`RTF = 58.664`).
  - `pytest -s tests/test_kizagan_smoke.py --no-cov`: `1 passed` (`duration_s = 5.280`, `48000 Hz` mono, `wall_s = 1393.482 s` including cold load on contested 32 GB host, `RTF = 263.917`, `sha256: b3008c4561c4189e1fd951ac132428c9facb46c6bc5fd952161b157569b3cc1d`).
  - Note on M1 CPU fallback: ARMv8.5-A lacks native `BF16` ISA instructions (`bfloat16` CPU synthesis measured `68.20 s/patch`); use `VOXCPM_MPS_DTYPE=float16` + `DEN_VOICE_SYNTH_DEVICE=mps` on 32 GB Apple Silicon hosts.
- **Integration test:** `tests/test_kizagan_smoke.py` (`@pytest.mark.integration`; skips cleanly when optional `kizagan` deps or local weights are absent in offline CI).

---

## 1. Point of View (PoV)
`den-voice-synth` replaces third-party paid TTS SaaS (`DEN-63`) with an owned local inference service running `AlicanKiraz0/Kizagan-TTS-v1.0` (`Apache-2.0`, revision `a22aac87ee3d84c3757f06efec5cfa08f426e02b`) behind a FastAPI HTTP API and an operator Web UI (`GET /`) for Turkish (`tr`) and English (`en`) narration.

## 2. Business Architecture
- **Capabilities:** Single-utterance Turkish/English speech synthesis (`NEWS-12`), optional reference-voice cloning (`quickstart.wav` or operator-supplied local mono WAV), WAV preview & download, and replay-safe batch narration for weekly `DEN` video episodes.
- **Compliance & Guardrails:** Zero external TTS network calls; weights stay out of git (`.gitignore` blocks `*.safetensors`, `*.pth`, `*.wav`, `models/`).

## 3. Data Architecture
- **Persistence:** SQLite transactional store (`.runtime/outbox.sqlite3`) holding:
  - `idempotency_receipts`: 24-hour TTL replay cache (`Idempotency-Key` + SHA-256 request hash; `409` on payload mismatch).
  - `event_outbox`: Transactional CloudEvents `1.0` queue emitting `den.media.voice.synthesized.v1` with non-zero W3C `traceparent` and `X-Agent-Mandate-ID`.
  - `synthesis_jobs`: Recorded WAV path, SHA-256 checksum, sample rate (`48000`), duration, and pinned model revision.

## 4. Application Architecture
- **Hexagonal Ports & Adapters:**
  - `VoiceEnginePort` (`KizaganVoxCpmEngine` using pinned `voxcpm @ git+https://github.com/OpenBMB/VoxCPM.git@f772e498a45fbb5fb8e13fbf9b9c48be9fe33e69` and local `AlicanKiraz0/Kizagan-TTS-v1.0` revision `a22aac87ee3d84c3757f06efec5cfa08f426e02b`).
  - `OutboxStorePort` (`SqliteOutboxStore`).
  - Contracts: `contracts/openapi.yaml` (`OpenAPI 3.1.0`, JSON Schema Draft `2020-12`), `contracts/asyncapi.yaml` (`AsyncAPI 3.0.0`), `api-manifest.yaml` (in-repo only).

## 5. Technology Architecture
- **Runtime:** Python `3.12` managed with `uv` (`pyproject.toml` + `uv.lock`), FastAPI, Uvicorn, SoundFile, NumPy, and non-root `Dockerfile` pinned by digest.
- **Quickstart (Local Mac / Container):**
  ```bash
  uv sync --frozen --all-extras
  export DEN_VOICE_SYNTH_TOKEN="<your-local-token>"
  export DEN_VOICE_SYNTH_MODEL_DIR="$HOME/.cache/den-voice-synth/models/Kizagan-TTS-v1.0-a22aac87"
  uv run uvicorn den_voice_synth.app:app --host 127.0.0.1 --port 8090
  ```
  Then open `http://127.0.0.1:8090/` in your browser.
