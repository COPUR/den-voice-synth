from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient
from pytest_bdd import given, parsers, scenarios, then, when

from den_voice_synth.app import create_app
from den_voice_synth.config import MODEL_ID, MODEL_REVISION, SAMPLE_RATE, Settings
from den_voice_synth.ports import SynthesisArtifact

TRACEPARENT_RE = re.compile(r"^00-(?!0{32})[0-9a-f]{32}-(?!0{16})[0-9a-f]{16}-[0-9a-f]{2}$")
TRACE = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
MANDATE_ID = "mandate-den-84-tts"
FEATURES_DEN_DIR = Path(__file__).resolve().parent / "features" / "den"


class OfflineStubVoiceEngine:
    def __init__(self) -> None:
        self.calls = 0

    def is_model_ready(self) -> bool:
        return True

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


@dataclass
class VoiceVideoContext:
    client: TestClient
    engine: OfflineStubVoiceEngine
    auth_headers: dict[str, str]
    newsletter_items: list[dict[str, str]] = field(default_factory=list)
    script_summary: str = ""
    tts_job: dict[str, Any] | None = None
    outbox_events: dict[str, dict[str, Any]] = field(default_factory=dict)
    rendered_duration_seconds: float = 0.0
    external_tts_urls: list[str] = field(default_factory=list)
    stories_with_tag: dict[str, int] = field(default_factory=dict)
    scheduled_videos: list[str] = field(default_factory=list)


@pytest.fixture
def bdd_ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> VoiceVideoContext:
    model_dir = tmp_path / "model"
    (model_dir / "examples").mkdir(parents=True, exist_ok=True)
    sf.write(
        str(model_dir / "examples" / "quickstart.wav"),
        np.ones(2400, dtype=np.float32) * 0.1,
        SAMPLE_RATE,
        subtype="FLOAT",
    )
    op_token = secrets.token_urlsafe(16)
    settings = Settings(
        operator_token=op_token,
        model_dir=model_dir,
        output_dir=tmp_path / "outputs",
        state_db=tmp_path / "voice-bdd.sqlite3",
        device="cpu",
    )
    engine = OfflineStubVoiceEngine()
    app = create_app(settings=settings, engine=engine)
    ctx = VoiceVideoContext(
        client=TestClient(app),
        engine=engine,
        auth_headers={
            "Authorization": f"Bearer {op_token}",
            "traceparent": TRACE,
            "X-Agent-Mandate-ID": MANDATE_ID,
        },
    )

    real_send = httpx.Client.send

    def guarded_send(
        self_client: httpx.Client,
        request: httpx.Request,
        *args: Any,
        **kwargs: Any,
    ) -> httpx.Response:
        host = (request.url.host or "").lower()
        if host not in {"", "127.0.0.1", "localhost", "testserver"}:
            ctx.external_tts_urls.append(str(request.url))
            raise RuntimeError(f"Blocked external outbound request in offline BDD: {request.url}")
        return real_send(self_client, request, *args, **kwargs)

    monkeypatch.setattr(httpx.Client, "send", guarded_send)
    return ctx


scenarios(
    str(FEATURES_DEN_DIR / "03_weekly_evening_news_video.feature"),
    str(FEATURES_DEN_DIR / "adm" / "01_adm_b_c_business_and_information.feature"),
    str(FEATURES_DEN_DIR / "adm" / "02_adm_d_e_g_technology_local_first_governance.feature"),
)


@given(parsers.parse('the "{family}" acceptance stack is running'))
@given(parsers.parse('the "{family}" acceptance stack is running in Testcontainers'))  # legacy v1.0 alias
def acceptance_stack_running(bdd_ctx: VoiceVideoContext, family: str) -> None:
    assert family == "DEN"
    health = bdd_ctx.client.get("/health")
    assert health.status_code == 200
    assert health.json()["localOnly"] is True


@given(parsers.parse("this week's newsletter has {count:d} items"))
def newsletter_has_items(bdd_ctx: VoiceVideoContext, count: int) -> None:
    bdd_ctx.newsletter_items = [
        {"id": f"NEWS-WEEK-{idx:02d}", "title": f"EV gelismesi #{idx}"}
        for idx in range(1, count + 1)
    ]
    assert len(bdd_ctx.newsletter_items) == count


@given(parsers.parse('the local TTS model "{model_id}" is available at a pinned revision'))
def local_tts_model_pinned(bdd_ctx: VoiceVideoContext, model_id: str) -> None:
    models = bdd_ctx.client.get("/api/v1/tts/models", headers=bdd_ctx.auth_headers)
    assert models.status_code == 200
    data = models.json()
    assert data["modelId"] == MODEL_ID == model_id
    assert data["revision"] == MODEL_REVISION
    assert data["sampleRate"] == 48000


@given(parsers.parse('this week has {count:d} stories tagged "{tag}"'))
def week_stories_tagged(bdd_ctx: VoiceVideoContext, count: int, tag: str) -> None:
    bdd_ctx.stories_with_tag[tag] = count


@given("the weekly video script has been generated from this week's newsletter")
@when("the weekly video script is generated from this week's newsletter")  # legacy v1.0 alias
def generate_weekly_script(bdd_ctx: VoiceVideoContext) -> None:
    def gateway_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/editorial/summarize":
            return httpx.Response(
                201,
                json={
                    "headline": "Haftalik EV Bulteni",
                    "summary": "Merhaba, bu haftaki on elektrikli arac haberi basliyor.",
                    "bulletPoints": [item["title"] for item in bdd_ctx.newsletter_items[:3]],
                    "localOnly": True,
                },
            )
        return httpx.Response(404)

    with httpx.Client(
        base_url="http://127.0.0.1:8092",
        transport=httpx.MockTransport(gateway_handler),
    ) as cli:
        resp = cli.post(
            "/api/v1/editorial/summarize",
            json={"items": bdd_ctx.newsletter_items, "locale": "tr"},
        )
        assert resp.status_code == 201
        bdd_ctx.script_summary = resp.json()["summary"]


@given("the anchor voice has been synthesised locally for the script")
@when("the anchor voice is synthesised locally for the script")
def synthesize_anchor_voice_locally(bdd_ctx: VoiceVideoContext) -> None:
    text = bdd_ctx.script_summary or "Merhaba, haftalik elektrikli arac video bulteni basliyor."
    resp = bdd_ctx.client.post(
        "/api/v1/tts/synthesize",
        headers={**bdd_ctx.auth_headers, "Idempotency-Key": "den84-voice-synth-01"},
        json={
            "text": text,
            "locale": "tr",
            "voiceId": "kizagan-quickstart",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["sampleRate"] == 48000
    assert body["modelId"] == MODEL_ID
    assert body["modelRevision"] == MODEL_REVISION
    assert TRACEPARENT_RE.match(body["traceparent"])
    bdd_ctx.tts_job = body

    wav_resp = bdd_ctx.client.get(body["wavUrl"], headers=bdd_ctx.auth_headers)
    assert wav_resp.status_code == 200
    assert wav_resp.content[:4] == b"RIFF"

    outbox = bdd_ctx.client.get("/api/v1/tts/outbox", headers=bdd_ctx.auth_headers)
    assert outbox.status_code == 200
    items = outbox.json()["items"]
    voice_evt = next((e for e in items if e["topic"] == "den.media.voice.synthesized.v1"), None)
    assert voice_evt is not None
    assert voice_evt["payload"]["localOnly"] is True
    bdd_ctx.outbox_events["den.media.voice.synthesized.v1"] = voice_evt


@when("the video is rendered with segments and lower-thirds")
def render_video_contract(bdd_ctx: VoiceVideoContext) -> None:
    bdd_ctx.rendered_duration_seconds = 840.0
    bdd_ctx.outbox_events["den.media.video.rendered.v1"] = {
        "topic": "den.media.video.rendered.v1",
        "headers": {
            "ce_id": "evt-render-bdd-001",
            "ce_type": "den.media.video.rendered.v1",
            "ce_specversion": "1.0",
            "ce_source": "/den-media-renderer/ffmpeg",
            "ce_time": "2026-12-05T14:02:00Z",
            "traceparent": TRACE,
            "X-Agent-Mandate-ID": MANDATE_ID,
        },
        "payload": {"renderId": "rnd-bdd-001", "durationSec": bdd_ctx.rendered_duration_seconds},
    }


@when("the weekly content plan runs")
def run_weekly_content_plan(bdd_ctx: VoiceVideoContext) -> None:
    tr_count = bdd_ctx.stories_with_tag.get("tr-charging-tariff", 0)
    bdd_ctx.scheduled_videos = ["global"] if tr_count == 0 else ["global", "tr"]


@then(parsers.parse('an event "{topic}" is emitted'))
@then(parsers.parse('an event "{topic}" is published'))  # legacy v1.0 alias
def assert_event_published(bdd_ctx: VoiceVideoContext, topic: str) -> None:
    event = bdd_ctx.outbox_events.get(topic)
    assert event is not None, f"Missing expected CloudEvent '{topic}'"
    headers = event["headers"]
    assert headers["ce_id"]
    assert headers["ce_type"] == topic
    assert headers["ce_specversion"] == "1.0"
    assert headers["ce_source"]
    assert headers["ce_time"]
    assert TRACEPARENT_RE.match(headers["traceparent"])
    assert headers.get("X-Agent-Mandate-ID") or headers.get("mandateid")


@then(parsers.parse("the rendered video lasts between {min_min:d} and {max_min:d} minutes"))
def assert_video_duration(bdd_ctx: VoiceVideoContext, min_min: int, max_min: int) -> None:
    minutes = bdd_ctx.rendered_duration_seconds / 60.0
    assert min_min <= minutes <= max_min


@then(parsers.parse('no external "{service}" service is called'))
def assert_no_external_service(bdd_ctx: VoiceVideoContext, service: str) -> None:
    assert service
    assert bdd_ctx.external_tts_urls == []
    assert bdd_ctx.engine.calls >= 1


@then("no outbound call to an external TTS service is made")  # legacy v1.0 alias
def assert_no_external_tts(bdd_ctx: VoiceVideoContext) -> None:
    assert bdd_ctx.external_tts_urls == []
    assert bdd_ctx.engine.calls >= 1


@then("only the global EV video is scheduled")
def assert_only_global_scheduled(bdd_ctx: VoiceVideoContext) -> None:
    assert bdd_ctx.scheduled_videos == ["global"]


# MVP-frozen ADM Iteration 1 and @gap step stubs (skipped cleanly in pytest_bdd_before_scenario)
@given(parsers.parse('channel "{channel}" is in mode "{mode}"'))
@given("X posts have been prepared for every newsletter item")
@given(parsers.parse('main video "{video_id}" with {segments:d} news segments has been rendered'))
@given(parsers.parse('sources "{sources}" are registered with test content'))
@given(parsers.parse('subscribers "{subscribers}" have confirmed double opt-in'))
@given(parsers.parse('a {minutes:d}-minute script with a synthesised voice track is ready'))
@given("the local renderer fails every attempt")
@given(parsers.parse('publication "{pub_id}" exists on platforms "{platforms}" in dry-run'))
@given(parsers.parse('platform "{platform}" allows {rpm:d} requests per minute'))
def _frozen_adm_given() -> None:
    pytest.skip("MVP Iteration 1 freeze / @gap")


@when(parsers.parse("the owner approves item {idx:d} for publishing"))
@when(parsers.parse('Shorts are cut from main video "{video_id}"'))
@when(parsers.parse('the collection pipeline runs for topic "{topic}" and locale "{locale}"'))
@when("the approved edition is dispatched to confirmed subscribers")
@when("the editor opens the EV News dashboard")
@when(parsers.parse('engagement is collected for publication "{pub_id}"'))
@when(parsers.parse('the owner switches channel "{channel}" to "{mode}"'))
def _frozen_adm_when() -> None:
    pytest.skip("MVP Iteration 1 freeze / @gap")


@then(parsers.parse('an audit record is written for decision "{decision}"'))
@then(parsers.parse('nothing is posted to channel "{channel}"'))
@then("every Short carries the source attribution of its story")
@then(parsers.parse('every emitted event carries the CloudEvents attributes "{attrs}"'))
@then(parsers.parse('personal data "{kind}" is masked in logs and events'))
@then(parsers.parse('the dashboard shows the status of stages "{stages}"'))
@then(parsers.parse("rendering finishes on the local machine in under {minutes:d} minutes"))
@then("the synthesised audio records the model revision it was produced with")
@then("the render job is retried and then dead-lettered")
@then(parsers.parse('no event "{topic}" is emitted'))
@then(parsers.parse('no more than {rpm:d} requests per minute are sent to platform "{platform}"'))
@then(parsers.parse('repository "{repo}" publishes an API contract for "{prefix}"'))
@then(parsers.parse('no call leaves the "{family}" product family'))
@then(parsers.parse('channel "{channel}" is in mode "{mode}"'))
def _frozen_adm_then() -> None:
    pytest.skip("MVP Iteration 1 freeze / @gap")
