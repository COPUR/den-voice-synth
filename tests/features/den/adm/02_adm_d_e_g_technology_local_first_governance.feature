# TOGAF ADM iteration 1: Phase D (local runtime NFRs), Phase E (build-not-buy decision trigger), Phase G (contract compliance).
# Local-first rule (the owner, 5 Dec): local Kizagan TTS and local video; a paid service is allowed only if this Mac cannot render a 5-minute video in under one hour.
# Repos: COPUR/den-voice-synth (PR #1), COPUR/den-media-renderer (POST /api/v1/renders), COPUR/den-engagement-analytics
# Queues: render jobs with retries and DLQ; Redis rate-limit buckets per platform API (business-choreography/den.md)
@mvp @den @DEN-S3
Feature: DEN ADM local runtime objectives, build-not-buy trigger and contract compliance
  As the EV News technology architect
  I want the local media runtime and governance rules tested in CI
  So that the weekly show is produced on this Mac and paid services stay a measured exception

  Background:
    Given the "DEN" acceptance stack is running
    And the local TTS model "AlicanKiraz0/Kizagan-TTS-v1.0" is available at a pinned revision

  @adm-e @p0 @regression @mvp-v0.2 @UC-NEWS-13
  Scenario: A 5-minute video renders locally in under one hour
    # Phase E trigger: if this fails on the reference Mac, the cheapest suitable paid renderer may be evaluated (the owner's rule)
    Given a 5-minute script with a synthesised voice track is ready
    When the video is rendered with segments and lower-thirds
    Then rendering finishes on the local machine in under 60 minutes
    And no external "video rendering" service is called

  @adm-d @p1 @regression @mvp-v0.2 @UC-NEWS-12
  Scenario: Synthesised audio records the pinned model revision
    When the anchor voice is synthesised locally for the script
    Then the synthesised audio records the model revision it was produced with

  @adm-d @p1 @regression @mvp-v0.2 @UC-NEWS-13 @gap
  Scenario: A failing render job is retried and then dead-lettered
    # GAP: queue technology for render jobs not decided (technology-architect: Redis dispatcher or Kafka)
    Given the local renderer fails every attempt
    When the video is rendered with segments and lower-thirds
    Then the render job is retried and then dead-lettered
    And no event "den.media.video.rendered.v1" is emitted

  @adm-d @p1 @regression @mvp-v0.3 @UC-NEWS-28
  Scenario: Platform API calls stay within the per-platform rate budget
    Given publication "PUB-1" exists on platforms "youtube,x,tiktok,instagram" in dry-run
    And platform "x" allows 10 requests per minute
    When engagement is collected for publication "PUB-1"
    Then no more than 10 requests per minute are sent to platform "x"

  @adm-g @p1 @regression @mvp-v0.1 @UC-NEWS-03 @gap
  Scenario: The EV News agent publishes an API contract
    # GAP: daily-ev-news-agent has no OpenAPI file (integration-inventory.json); /api/pipeline and /api/newsletter are undocumented
    Then repository "daily-ev-news-agent" publishes an API contract for "/api"

  @adm-prelim @p0 @regression @mvp-v0.2 @UC-NEWS-12
  Scenario: EV News journeys stay inside the product family
    When the anchor voice is synthesised locally for the script
    Then no call leaves the "DEN" product family

  @adm-h @p1 @regression @mvp-v0.3 @UC-NEWS-22
  Scenario: Switching a channel live is an audited owner decision
    # Test stack only. Real accounts stay dry-run until the owner connects them (DEN-62)
    When the owner switches channel "youtube" to "live"
    Then an audit record is written for decision "SWITCH_LIVE"
    And channel "youtube" is in mode "live"
