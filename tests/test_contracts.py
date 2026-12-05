from __future__ import annotations

from pathlib import Path
import re

import jsonschema
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_contracts_manifest_and_readme_provenance() -> None:
    openapi_raw = (REPO_ROOT / "contracts" / "openapi.yaml").read_text(encoding="utf-8")
    assert not re.search(r"\bnullable:\s*true\b", openapi_raw)
    openapi = yaml.safe_load(openapi_raw)
    assert openapi["openapi"] == "3.1.0"
    assert openapi["jsonSchemaDialect"] == "https://json-schema.org/draft/2020-12/schema"
    outbox_payload_ref = openapi["components"]["schemas"]["OutboxRecord"]["properties"]["payload"]
    assert outbox_payload_ref == {"$ref": "#/components/schemas/VoiceSynthesizedPayload"}
    assert openapi["components"]["schemas"]["VoiceSynthesizedPayload"]["additionalProperties"] is False

    asyncapi = yaml.safe_load((REPO_ROOT / "contracts" / "asyncapi.yaml").read_text(encoding="utf-8"))
    assert asyncapi["asyncapi"] == "3.0.0"
    payload_schema = asyncapi["components"]["schemas"]["VoiceSynthesizedPayload"]
    headers_schema = asyncapi["components"]["schemas"]["CloudEventHeaders"]
    assert payload_schema["additionalProperties"] is False
    assert headers_schema["additionalProperties"] is False

    manifest = yaml.safe_load((REPO_ROOT / "api-manifest.yaml").read_text(encoding="utf-8"))
    assert manifest["metadata"]["registeredExternally"] is False
    assert manifest["spec"]["model"]["id"] == "AlicanKiraz0/Kizagan-TTS-v1.0"
    assert manifest["spec"]["model"]["license"] == "Apache-2.0"
    assert manifest["spec"]["model"]["revision"] == "a22aac87ee3d84c3757f06efec5cfa08f426e02b"

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "AlicanKiraz0/Kizagan-TTS-v1.0" in readme
    assert "Apache-2.0" in readme
    assert "a22aac87ee3d84c3757f06efec5cfa08f426e02b" in readme
    for section in [
        "Point of View",
        "Business Architecture",
        "Data Architecture",
        "Application Architecture",
        "Technology Architecture",
    ]:
        assert section in readme


def assert_matches_asyncapi(event: dict) -> None:
    asyncapi = yaml.safe_load((REPO_ROOT / "contracts" / "asyncapi.yaml").read_text(encoding="utf-8"))
    headers_schema = asyncapi["components"]["schemas"]["CloudEventHeaders"]
    payload_schema = asyncapi["components"]["schemas"]["VoiceSynthesizedPayload"]
    jsonschema.validate(instance=event["headers"], schema=headers_schema)
    jsonschema.validate(instance=event["payload"], schema=payload_schema)
