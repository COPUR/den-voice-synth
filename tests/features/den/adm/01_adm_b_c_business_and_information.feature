# TOGAF ADM iteration 1: Phase B (approval roles and editorial rules) and Phase C (data and events) for the EV News MVP.
# Repos: COPUR/daily-ev-news-agent (/api/newsletter/.../approval, xApproval/), COPUR/den-media-renderer, COPUR/den-mail-dispatcher
# Gate: DEN-62 (dry-run on every channel until the owner connects accounts). Topics: news.raw.ingested, dedup.run.completed
@mvp @den @DEN-S2
Feature: DEN ADM layer rules for approval, attribution and subscriber data
  As the EV News editor
  I want approval roles, attribution rules and data duties behind the MVP tested
  So that editions ship attributable and compliant while publishing stays gated

  Background:
    Given the "DEN" acceptance stack is running
    And channel "x" is in mode "dry-run"

  @adm-b @p0 @regression @mvp-v0.2 @UC-NEWS-22
  Scenario: Owner approval is audited and still publishes nothing while dry-run holds
    # DEN-62: approval and publishing are separate decisions
    Given X posts have been prepared for every newsletter item
    When the owner approves item 1 for publishing
    Then an audit record is written for decision "APPROVE"
    And nothing is posted to channel "x"

  @adm-b @p1 @regression @mvp-v0.2 @UC-NEWS-15
  Scenario: Every Short keeps the source attribution of its story
    Given main video "MV-1" with 10 news segments has been rendered
    When Shorts are cut from main video "MV-1"
    Then every Short carries the source attribution of its story

  @adm-c @p1 @regression @mvp-v0.2 @UC-NEWS-03
  Scenario: Ingested news events use the CloudEvents envelope
    # Note: DEN topics are not versioned (news.raw.ingested); versioning is an iteration 2 Phase H item
    Given sources "tr-feed-1,global-feed-1" are registered with test content
    When the collection pipeline runs for topic "ev" and locale "tr"
    Then every emitted event carries the CloudEvents attributes "ce_id,ce_type,traceparent"

  @adm-c @p1 @regression @mvp-v0.3 @UC-NEWS-09 @UC-NEWS-10
  Scenario: Subscriber addresses are masked in DEN logs and events
    Given subscribers "a@example.com,b@example.com" have confirmed double opt-in
    When the approved edition is dispatched to confirmed subscribers
    Then personal data "email address" is masked in logs and events

  @adm-a @p1 @e2e @mvp-v0.3 @UC-NEWS-18 @gap
  Scenario: The editor sees the week's production status on the dashboard
    # Stakeholder concern: editor visibility (the owner t89u: dashboard per product). GAP: no DEN dashboard API yet
    When the editor opens the EV News dashboard
    Then the dashboard shows the status of stages "collect,newsletter,video,shorts"
