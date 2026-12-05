from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

FROZEN_ADM_SKIP_TAGS = frozenset(
    {
        "adm-prelim",
        "adm-a",
        "adm-b",
        "adm-c",
        "adm-d",
        "adm-e",
        "adm-h",
        "gap",
    }
)

_SKIPPED_SCENARIOS_KEY = pytest.StashKey[list[dict[str, Any]]]()


def pytest_configure(config: pytest.Config) -> None:
    config.stash[_SKIPPED_SCENARIOS_KEY] = []


def pytest_bdd_before_scenario(
    request: pytest.FixtureRequest,
    feature: Any,
    scenario: Any,
) -> None:
    tags = {tag.lstrip("@") for tag in getattr(scenario, "tags", ())}
    matched = sorted(tags & FROZEN_ADM_SKIP_TAGS)
    if not matched:
        return

    cucumber_path_raw = getattr(request.config.option, "cucumber_json_path", None)
    if cucumber_path_raw:
        feat_tags = sorted(getattr(feature, "tags", ()))
        scen_tags = sorted(getattr(scenario, "tags", ()))
        feat_line = getattr(feature, "line_number", 1)
        scen_line = getattr(scenario, "line_number", 1)
        steps_list = getattr(scenario, "steps", ())
        steps_json = [
            {
                "keyword": getattr(step, "keyword", ""),
                "name": getattr(step, "name", ""),
                "line": getattr(step, "line_number", scen_line),
                "match": {"location": ""},
                "result": {"status": "skipped", "duration": 0},
            }
            for step in steps_list
        ]
        rel_uri = getattr(feature, "rel_filename", getattr(feature, "filename", ""))
        request.config.stash[_SKIPPED_SCENARIOS_KEY].append(
            {
                "feature": {
                    "keyword": getattr(feature, "keyword", "Feature"),
                    "uri": str(rel_uri),
                    "name": getattr(feature, "name", str(rel_uri)) or str(rel_uri),
                    "id": str(rel_uri).lower().replace(" ", "-"),
                    "line": feat_line,
                    "description": getattr(feature, "description", "") or "",
                    "language": getattr(feature, "language", "en"),
                    "tags": [{"name": t, "line": max(1, feat_line - 1)} for t in feat_tags],
                },
                "element": {
                    "keyword": getattr(scenario, "keyword", "Scenario"),
                    "id": request.node.name,
                    "name": getattr(scenario, "name", request.node.name),
                    "line": scen_line,
                    "description": getattr(scenario, "description", "") or "",
                    "tags": [{"name": t, "line": max(1, scen_line - 1)} for t in scen_tags],
                    "type": "scenario",
                    "steps": steps_json,
                },
            }
        )

    pytest.skip(f"MVP Iteration 1 freeze / @gap skip: {', '.join('@' + t for t in matched)}")


def pytest_terminal_summary(terminalreporter: Any, exitstatus: int, config: pytest.Config) -> None:
    del terminalreporter, exitstatus
    cucumber_path_raw = getattr(config.option, "cucumber_json_path", None)
    skipped_entries = config.stash.get(_SKIPPED_SCENARIOS_KEY, [])
    if not cucumber_path_raw or not skipped_entries:
        return

    cucumber_path = Path(cucumber_path_raw).expanduser().resolve()
    if not cucumber_path.exists():
        return

    features_list: list[dict[str, Any]] = json.loads(cucumber_path.read_text(encoding="utf-8"))
    by_uri = {feat.get("uri"): feat for feat in features_list}

    for entry in skipped_entries:
        feat_meta = entry["feature"]
        uri = feat_meta["uri"]
        if uri not in by_uri:
            feat_obj = {**feat_meta, "elements": []}
            by_uri[uri] = feat_obj
            features_list.append(feat_obj)
        by_uri[uri]["elements"].append(entry["element"])

    cucumber_path.write_text(json.dumps(features_list), encoding="utf-8")