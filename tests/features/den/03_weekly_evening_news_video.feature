# Stage 3. Repos: COPUR/den-llm-gateway (POST /api/v1/editorial/summarize; topic den.llm.inference.completed.v1)
#   COPUR/den-voice-synth (POST /api/v1/tts/synthesize, GET /api/v1/tts/jobs/{jobId}/audio.wav; topic den.media.voice.synthesized.v1) - PR #1 OPEN, not on main
#   COPUR/den-media-renderer (POST /api/v1/renders, GET /api/v1/renders/{jobId}; topic den.media.video.rendered.v1)
# GAP: evening-news script generator (segments, lower-thirds) has no API; NEWS-11/NEWS-31
# Kaneo: DEN-58, DEN-65, DEN-66, DEN-69
# Steps v1.1 (STEP-CHANGES-v1.1.md)
@mvp @den @DEN-S3 @UC-NEWS-11 @UC-NEWS-12 @UC-NEWS-13 @UC-NEWS-31
Feature: Weekly evening-news video produced locally
  As the EV News editor
  I want the weekly newsletter turned into an anchor-voiced news video on this Mac
  So that we publish a 15-minute weekly show without external TTS or video APIs

  Background:
    Given the "DEN" acceptance stack is running
    And this week's newsletter has 10 items
    And the local TTS model "AlicanKiraz0/Kizagan-TTS-v1.0" is available at a pinned revision

  @p0 @e2e @mvp-v0.2
  Scenario: Script, voice and render produce one video
    Given the weekly video script has been generated from this week's newsletter
    And the anchor voice has been synthesised locally for the script
    When the video is rendered with segments and lower-thirds
    Then an event "den.media.voice.synthesized.v1" is emitted
    And an event "den.media.video.rendered.v1" is emitted
    And the rendered video lasts between 12 and 16 minutes

  @p0 @regression @mvp-v0.2
  Scenario: No external TTS endpoint is called
    When the anchor voice is synthesised locally for the script
    Then no external "TTS" service is called

  @p1 @regression @mvp-v0.3
  Scenario: Turkey video is produced only when there is relevant news
    Given this week has 0 stories tagged "tr-charging-tariff"
    When the weekly content plan runs
    Then only the global EV video is scheduled
