"""The Help tab's general lines follow the build profile's pairs.

Renders the whole Help tab (App._build_help_tab) into a fake text widget, so
no display is needed, and checks what a restricted FortiGate -> Cisco FTD
build reads against what the full build reads.
"""
import json
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import gui_app  # noqa: E402

PROFILES = json.loads((ROOT / "build_profiles.json").read_text(encoding="utf-8"))
RESTRICTED = [name for name in PROFILES if name != "full"]


def _render(monkeypatch, sources, targets, cleanup=True):
    """Text the Help tab shows for a build with these platforms."""
    pieces = []
    text_widget = MagicMock()
    text_widget.insert.side_effect = lambda _where, text, _tags=(): pieces.append(text)
    fake_tk = MagicMock()
    fake_tk.Text.return_value = text_widget
    monkeypatch.setattr(gui_app, "tk", fake_tk)
    monkeypatch.setattr(gui_app, "ttk", MagicMock())
    monkeypatch.setattr(gui_app, "SOURCE_PLATFORM_LIST", list(sources))
    monkeypatch.setattr(gui_app, "PLATFORM_LIST", list(targets))
    app = types.SimpleNamespace(
        _tk_widgets=[], _cleanup_enabled=cleanup,
        _help_find_next=lambda: None, _help_find_prev=lambda: None,
    )
    gui_app.App._build_help_tab(app, MagicMock())
    return "".join(pieces)


def _render_profile(monkeypatch, name):
    p = PROFILES[name]
    return _render(
        monkeypatch, p["source_platforms"], p["target_platforms"],
        cleanup=p.get("features", {}).get("cleanup", True),
    )


@pytest.mark.parametrize("profile", RESTRICTED)
def test_restricted_build_help_never_mentions_other_targets(monkeypatch, profile):
    text = _render_profile(monkeypatch, profile)
    for phrase in (
        "PAN-OS", "Palo Alto", "Cisco ASA", "FortiGate target",
        "target is FortiGate", "on the FortiGate", ".conf", "fg_config",
        "pa_config", "direction's section",
    ):
        assert phrase not in text, phrase


@pytest.mark.parametrize("profile", RESTRICTED)
def test_restricted_build_help_still_explains_its_own_pair(monkeypatch, profile):
    text = _render_profile(monkeypatch, profile)
    assert "then Import via API (FTD). Each phase has its own tab." in text
    assert "This build converts FortiGate \u2192 Cisco FTD only." in text
    assert "Run the Convert tab to produce JSON files.\n" in text
    assert "FTD target: use the Import tab to push via API.\n" in text
    assert "Defaults:" not in text
    assert "Prefix for output files. Default: ftd_config.\n" in text
    assert "FTD target: multiple JSON files" in text
    assert ("Pushes the converted JSON files to a Cisco FTD appliance via its "
            "management API.\n") in text
    assert "Concurrent API threads (1-32, default 6).\n" in text
    assert "Interface Aggregation Scale-Up (FortiGate \u2192 FTD)\n" in text
    assert "application: FTD JSON output. Open File..." in text
    assert "such as a FortiGate YAML source file." in text
    assert "Enter the JSON Base Name (e.g., ftd_config).\n" in text


def test_cleanup_help_follows_the_profile(monkeypatch):
    with_cleanup = _render_profile(monkeypatch, "fortigate_to_ftd")
    assert "tab to delete imported objects from FTD.\n" in with_cleanup
    assert "Deletes imported objects from a Cisco FTD appliance.\n" in with_cleanup
    without = _render_profile(monkeypatch, "fortigate_to_ftd_no_cleanup")
    assert "Rollback if Needed" not in without
    assert "Deletes imported objects" not in without


def test_full_build_help_keeps_the_general_lines(monkeypatch):
    text = _render_profile(monkeypatch, "full")
    for phrase in (
        "then either Import via API (FTD / PAN-OS) or apply the generated "
        "CLI file (FortiGate). Each phase has its own tab.",
        "choosing Palo Alto as source locks Target to FortiGate",
        "JSON files (FTD / PAN-OS targets) or a .conf file (FortiGate target).",
        "FTD or PAN-OS target: use the Import tab to push via API.\n",
        "FortiGate target: apply the generated .conf on the FortiGate yourself",
        "from FTD or PAN-OS. (Not available when the target is FortiGate.)",
        "Defaults: ftd_config (FTD target), pa_config (PAN-OS target), "
        "fg_config (FortiGate target).\n",
        "Not applicable when the target is FortiGate.",
        "FTD or PAN-OS target: multiple JSON files",
        "FortiGate target: a single {base}.conf CLI file",
        "to a Cisco FTD or Palo Alto PAN-OS appliance via its management API. "
        "Disabled when the target is FortiGate - apply",
        "FTD only; disabled for PAN-OS.",
        "Palo Alto PAN-OS target: the XML API set action",
        "(FTD) or merged (PAN-OS)",
        "from a Cisco FTD or PAN-OS appliance. Disabled when the target is "
        "FortiGate.\n",
        "application: FTD / PAN-OS JSON output and FortiGate .conf output. "
        "Open File... shows any single text file, such as a FortiGate YAML, "
        "Palo Alto XML, Cisco ASA or FTD JSON source file.",
        "(e.g., ftd_config or pa_config or fg_config).\n",
        "    PAN-OS: Security Rules",
    ):
        assert phrase in text, phrase


def test_fortigate_only_target_build_drops_the_api_lines(monkeypatch):
    text = _render(monkeypatch, ["Palo Alto"], ["FortiGate"], cleanup=False)
    assert "then apply the generated CLI file on the FortiGate. Each" in text
    assert "Run the Convert tab to produce a .conf file.\n" in text
    assert "FTD or PAN-OS" not in text and "FTD / PAN-OS" not in text
    assert "Prefix for output files. Default: fg_config.\n" in text
    assert "FortiGate target: a single {base}.conf CLI file" in text
    assert "application: FortiGate .conf output. Open File..." in text
    assert "such as a Palo Alto XML source file." in text
