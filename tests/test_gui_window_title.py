"""Tests for the main window title helper in gui_app.py (display-free)."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import gui_app  # noqa: E402

FULL_PROFILE_TITLE = "Firewall Migration Tool v{version}"
RESTRICTED_PROFILE_TITLE = "FortiGate to Cisco FTD Tool v{version}"


@pytest.mark.parametrize(
    "source, target",
    [
        ("FortiGate", "Cisco FTD"),
        ("Cisco ASA", "Palo Alto PAN-OS"),
        ("Palo Alto", "FortiGate"),
        ("Cisco FTD", "FortiGate"),
    ],
)
@pytest.mark.parametrize("profile_title", ["", FULL_PROFILE_TITLE])
def test_title_names_source_target_and_version(source, target, profile_title):
    title = gui_app._build_window_title(
        source, target, version="9.8.7", profile_title=profile_title
    )
    assert title == f"Firewall Migration Tool - {source} → {target} v9.8.7"


def test_restricted_profile_keeps_its_own_product_name():
    title = gui_app._build_window_title(
        "FortiGate", "Cisco FTD", version="9.8.7",
        profile_title=RESTRICTED_PROFILE_TITLE,
    )
    assert title == "FortiGate to Cisco FTD Tool v9.8.7"


def test_restricted_profile_title_without_version_placeholder():
    title = gui_app._build_window_title(
        "FortiGate", "Cisco FTD", version="9.8.7",
        profile_title="Branch Office Migrator",
    )
    assert title == "Branch Office Migrator"


def test_title_before_a_pair_is_selected():
    assert (
        gui_app._build_window_title(version="9.8.7", profile_title="")
        == "Firewall Migration Tool v9.8.7"
    )


def test_defaults_use_running_build_version_and_profile(monkeypatch):
    monkeypatch.setattr(gui_app, "APP_TITLE_OVERRIDE", "")
    assert gui_app._build_window_title("FortiGate", "Cisco FTD") == (
        f"Firewall Migration Tool - FortiGate → Cisco FTD v{gui_app.APP_VERSION}"
    )
    monkeypatch.setattr(gui_app, "APP_TITLE_OVERRIDE", RESTRICTED_PROFILE_TITLE)
    assert gui_app._build_window_title("FortiGate", "Cisco FTD") == (
        f"FortiGate to Cisco FTD Tool v{gui_app.APP_VERSION}"
    )


def test_shipped_profiles_resolve_to_expected_titles():
    """Every app_title in build_profiles.json still yields a sensible title."""
    import json

    profiles = json.loads((ROOT / "build_profiles.json").read_text(encoding="utf-8"))
    for name, profile in profiles.items():
        if not isinstance(profile, dict) or "app_title" not in profile:
            continue
        title = gui_app._build_window_title(
            "FortiGate", "Cisco FTD", version="9.8.7",
            profile_title=profile["app_title"],
        )
        assert "{" not in title, name
        assert title.endswith("v9.8.7"), name
        assert title.startswith(profile["product_name"]), name


# Missing Palo Alto converter: fall back to Cisco FTD and redraw -------------

def _app_with_missing_pa(monkeypatch, source):
    """A stand-in App whose target is PAN-OS while its converter is missing."""
    from unittest.mock import MagicMock

    monkeypatch.setattr(gui_app, "_PA_AVAILABLE", False)
    monkeypatch.setattr(gui_app, "APP_TITLE_OVERRIDE", "")
    monkeypatch.setattr(gui_app.messagebox, "showwarning", MagicMock())

    app = MagicMock()
    state = {"platform": "Palo Alto PAN-OS", "source": source}
    app.platform_var.get.side_effect = lambda: state["platform"]
    app.platform_var.set.side_effect = lambda v: state.__setitem__("platform", v)
    app.source_var.get.side_effect = lambda: state["source"]
    app.source_var.set.side_effect = lambda v: state.__setitem__("source", v)
    app._current_source = source
    app._targets_for_source = lambda s: gui_app.App._targets_for_source(app, s)
    app._set_window_title = lambda s="", t="": app.title(
        gui_app._build_window_title(s, t, version="9.8.7"))
    app._on_platform_change = lambda: gui_app.App._on_platform_change(app)
    app._on_source_change = lambda: gui_app.App._on_source_change(app)
    return app, state


def test_missing_pa_converter_falls_back_and_refreshes_title_and_screen(monkeypatch):
    app, state = _app_with_missing_pa(monkeypatch, "FortiGate")

    gui_app.App._on_platform_change(app)

    gui_app.messagebox.showwarning.assert_called_once()
    assert state["platform"] == "Cisco FTD"
    assert app._current_platform == "Cisco FTD"
    app.title.assert_called_with(
        "Firewall Migration Tool - FortiGate → Cisco FTD v9.8.7")
    # The rest of the screen is redrawn for Cisco FTD, not left as it was.
    app._retitle_import_cleanup_tabs.assert_called_once_with("FTD")
    app.imp_host_label.configure.assert_called_with(text="FTD Host / IP:")
    app._update_selective_import_options.assert_called_once_with("Cisco FTD")
    app._update_aggregation_visibility.assert_called_once()


def test_missing_pa_converter_from_a_pan_os_only_source(monkeypatch):
    """Cisco ASA only converts to PAN-OS, so the source falls back as well."""
    app, state = _app_with_missing_pa(monkeypatch, "Cisco ASA")

    gui_app.App._on_source_change(app)

    gui_app.messagebox.showwarning.assert_called_once()
    assert (state["source"], state["platform"]) == ("FortiGate", "Cisco FTD")
    assert (app._current_source, app._current_platform) == ("FortiGate", "Cisco FTD")
    app.title.assert_called_with(
        "Firewall Migration Tool - FortiGate → Cisco FTD v9.8.7")
    app.conv_input_label.configure.assert_called_with(
        text=gui_app._convert_input_label("FortiGate"))
    app._set_fortinet_help_visible.assert_called_once_with(True)
