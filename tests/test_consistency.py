"""Checks that keep the code base consistent as it grows.

These tests guard the rules in docs/architecture.md. If one fails, fix the
inconsistency it points at rather than weakening the test.
"""

from __future__ import annotations

import json
from pathlib import Path
import re

from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import section
from homeassistant.helpers import entity_registry as er

from custom_components.lionchief.const import (
    DOMAIN,
    ISSUE_NO_CONNECTABLE_ADAPTER,
    ISSUE_UNSUPPORTED_DEVICE,
    PLATFORMS,
)
from custom_components.lionchief.lionchief_ble.commands import COMMANDS, Confidence
from custom_components.lionchief.lionchief_ble.models import WriteMode
from custom_components.lionchief.lionchief_ble.protocol import ChecksumMode
from custom_components.lionchief.profiles import PROFILES, LocomotiveType
from custom_components.lionchief.select import (
    DIRECTION_OPTIONS,
    PITCH_DESCRIPTIONS,
    PITCH_OPTIONS,
)
from tests.common import MockConfigEntry

ROOT = Path(__file__).resolve().parent.parent
COMPONENT = ROOT / "custom_components" / "lionchief"
PROTOCOL_LAYER = COMPONENT / "lionchief_ble"


def load_json(path: Path) -> dict:
    return json.loads(path.read_text())


def strings() -> dict:
    return load_json(COMPONENT / "strings.json")


def source(module: str) -> str:
    return (COMPONENT / f"{module}.py").read_text()


def test_protocol_layer_is_home_assistant_free() -> None:
    """lionchief_ble must stay usable without Home Assistant (CLI, other projects)."""
    offenders = []
    for path in PROTOCOL_LAYER.glob("*.py"):
        for line_number, line in enumerate(path.read_text().splitlines(), start=1):
            stripped = line.strip()
            if stripped.startswith(("import homeassistant", "from homeassistant")):
                offenders.append(f"{path.name}:{line_number}: {stripped}")
    assert not offenders, "Home Assistant imports in the protocol layer:\n" + "\n".join(offenders)


def test_translations_match_strings() -> None:
    """strings.json is the source; translations/en.json must be an exact copy."""
    assert load_json(COMPONENT / "strings.json") == load_json(
        COMPONENT / "translations" / "en.json"
    )


async def test_every_entity_has_translation_and_icon(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """Every entity needs a name in strings.json and an icon, unless a device class provides one."""
    strings = load_json(COMPONENT / "strings.json")["entity"]
    icons = load_json(COMPONENT / "icons.json")["entity"]
    registry = er.async_get(hass)
    entries = er.async_entries_for_config_entry(registry, setup_entry.entry_id)
    assert entries, "no entities were created"
    problems = []
    for entry in entries:
        key = entry.translation_key
        if not key:
            problems.append(f"{entry.entity_id}: no translation_key")
            continue
        if "name" not in strings.get(entry.domain, {}).get(key, {}):
            problems.append(f"{entry.entity_id}: missing strings.entity.{entry.domain}.{key}.name")
        has_icon = key in icons.get(entry.domain, {})
        if not has_icon and entry.original_device_class is None:
            problems.append(f"{entry.entity_id}: missing icons.entity.{entry.domain}.{key}")
    assert not problems, "\n".join(problems)


def test_select_options_are_translated() -> None:
    """Each select option needs a state translation, or the UI shows the raw key."""
    selects = strings()["entity"]["select"]
    assert set(selects["direction"]["state"]) == set(DIRECTION_OPTIONS)
    for description in PITCH_DESCRIPTIONS:
        assert set(selects[description.key]["state"]) == set(PITCH_OPTIONS), description.key


def test_dropdown_choices_are_translated() -> None:
    """Every choice offered in a dropdown of the options form needs a label."""
    selectors = strings()["selector"]
    assert set(selectors["locomotive_type"]["options"]) == {item.value for item in LocomotiveType}
    assert set(selectors["write_mode"]["options"]) == {item.value for item in WriteMode}
    assert set(selectors["checksum_mode"]["options"]) == {item.value for item in ChecksumMode}
    # Every selectable family (other than Automatic) must have a profile.
    assert set(PROFILES) == {item.value for item in LocomotiveType} - {LocomotiveType.AUTO}


async def test_options_are_documented(hass: HomeAssistant, setup_entry: MockConfigEntry) -> None:
    """Every option field needs a label and a help text in strings.json, sections included."""
    result = await hass.config_entries.options.async_init(setup_entry.entry_id)
    step = strings()["options"]["step"]["init"]
    fields: set[str] = set()
    for key, value in result["data_schema"].schema.items():
        if isinstance(value, section):
            # A collapsible section has a name, a description and its own fields.
            texts = step["sections"][str(key)]
            assert texts["name"] and texts["description"]
            inner = {str(inner_key) for inner_key in value.schema.schema}
            assert inner == set(texts["data"]) == set(texts["data_description"])
            continue
        fields.add(str(key))
    assert fields == set(step["data"]) == set(step["data_description"])


def test_every_platform_sets_parallel_updates() -> None:
    """Home Assistant's quality rules ask every platform to say how it may be called."""
    for platform in PLATFORMS:
        assert re.search(r"^PARALLEL_UPDATES = ", source(platform.value), re.MULTILINE), platform


def test_error_messages_exist() -> None:
    """Every error the code raises needs a message, and every message must be used."""
    used = set(re.findall(r'translation_key="(\w+)"', source("services")))
    used |= set(re.findall(r'_error\(\s*"(\w+)"', source("entity")))
    assert used == set(strings()["exceptions"])


def test_repair_issues_are_translated() -> None:
    issues = strings()["issues"]
    assert set(issues) == {ISSUE_UNSUPPORTED_DEVICE, ISSUE_NO_CONNECTABLE_ADAPTER}
    for issue in issues.values():
        assert issue["title"] and issue["description"]


def test_config_flow_texts_exist() -> None:
    """Every step, menu option, error and abort reason of the config flow needs text."""
    flow = source("config_flow")
    config = strings()["config"]
    steps = set(re.findall(r'step_id="(\w+)"', flow))
    # The options form lives under "options"; everything else under "config".
    assert steps - {"init"} == set(config["step"])
    for step_id, options in re.findall(r'step_id="(\w+)",\s*menu_options=\[([^\]]*)\]', flow):
        menu = set(re.findall(r'"(\w+)"', options))
        assert menu == set(config["step"][step_id]["menu_options"]), step_id
        assert menu <= steps, f"{step_id} offers a step that does not exist"
    reasons = set(re.findall(r'reason="(\w+)"', flow))
    # Raised by Home Assistant's helpers for unique ids.
    reasons |= {"already_configured", "already_in_progress"}
    assert reasons == set(config["abort"])
    errors = set(re.findall(r'errors\[[^\]]+\] = "(\w+)"', flow))
    assert errors == set(config["error"])


def test_services_are_described_and_have_icons() -> None:
    """services.yaml, strings.json and icons.json must agree on the services."""
    import yaml  # noqa: PLC0415 - only needed in this test

    services = set(yaml.safe_load((COMPONENT / "services.yaml").read_text()))
    strings = load_json(COMPONENT / "strings.json")["services"]
    icons = load_json(COMPONENT / "icons.json")["services"]
    assert services == set(strings) == set(icons)


def test_manifest_version_matches_changelog() -> None:
    """The release workflow checks the tag against the manifest; keep the changelog in step."""
    manifest = load_json(COMPONENT / "manifest.json")
    changelog = (ROOT / "CHANGELOG.md").read_text()
    released = re.findall(r"^## \[(\d+\.\d+\.\d+)\]", changelog, flags=re.MULTILINE)
    assert released, "CHANGELOG.md has no released version section"
    assert manifest["version"] == released[0], "bump manifest.json and CHANGELOG.md together"
    assert re.fullmatch(r"\d+\.\d+\.\d+", manifest["version"])


def test_manifest_has_what_hacs_needs() -> None:
    manifest = load_json(COMPONENT / "manifest.json")
    for key in ("domain", "name", "documentation", "issue_tracker", "codeowners", "version"):
        assert manifest.get(key), f"manifest.json is missing {key}"
    assert manifest["domain"] == DOMAIN == COMPONENT.name
    assert "bluetooth_adapters" in manifest["dependencies"]
    assert manifest["requirements"] == [], "bleak comes from Home Assistant; do not pin it here"
    hacs = load_json(ROOT / "hacs.json")
    assert hacs["name"]
    assert re.fullmatch(r"\d{4}\.\d+\.\d+", hacs["homeassistant"])


def test_experimental_commands_are_labelled() -> None:
    """Anything not seen on hardware must say so, so the UI can hide it by default."""
    smoke = next(spec for spec in COMMANDS if spec.key == "smoke")
    assert smoke.confidence is Confidence.EXPERIMENTAL
    for spec in COMMANDS:
        assert spec.source, f"{spec.key} has no source recorded"
        assert spec.description and spec.arguments


def test_documentation_mentions_every_command() -> None:
    """docs/protocol.md must list every opcode in the registry."""
    protocol_doc = (ROOT / "docs" / "protocol.md").read_text()
    for spec in COMMANDS:
        assert f"`{spec.opcode:02X}`" in protocol_doc, f"opcode {spec.opcode:02X} missing from docs"
