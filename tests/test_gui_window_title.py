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
