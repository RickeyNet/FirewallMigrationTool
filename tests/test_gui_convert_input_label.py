"""Tests for the Convert tab input-field label in gui_app.py (display-free)."""
import re
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import gui_app  # noqa: E402

FILE_LABELS = [
    ("FortiGate", "FortiGate Config (YAML):"),
    ("Cisco ASA", "Cisco ASA Config (Text):"),
    ("Palo Alto", "Palo Alto Config (XML):"),
]
FTD_FILE_LABEL = "Cisco FTD Config (JSON):"
FTD_API_LABEL = "FTD Host / IP:"
OLD_LABELS = ["Input YAML", "Input Config:", "Input Config -", "Input XML",
              "FTD Config JSON:"]


def _shown_label(app):
    """Text of the last configure() call on the fake input label."""
    return app.conv_input_label.configure.call_args.kwargs["text"]


@pytest.mark.parametrize("source, expected", FILE_LABELS)
def test_file_source_label(source, expected):
    assert gui_app._convert_input_label(source) == expected
    # The FTD file-mode flag is ignored for every other source.
    assert gui_app._convert_input_label(source, ftd_file_mode=True) == expected


def test_ftd_file_mode_label():
    assert gui_app._convert_input_label("Cisco FTD", ftd_file_mode=True) == FTD_FILE_LABEL


def test_ftd_api_mode_label():
    assert gui_app._convert_input_label("Cisco FTD") == FTD_API_LABEL
    assert gui_app._convert_input_label("Cisco FTD", ftd_file_mode=False) == FTD_API_LABEL


def test_every_file_label_follows_one_pattern():
    for source, label in gui_app.CONVERT_INPUT_LABELS.items():
        if source == gui_app.FTD_API_INPUT:
            continue
        assert re.fullmatch(re.escape(source) + r" Config \([A-Za-z]+\):", label), label


def test_every_selectable_source_has_a_label():
    for source in gui_app.SOURCE_PLATFORM_LIST:
        assert source in gui_app.CONVERT_INPUT_LABELS, source


def test_unknown_source_falls_back_without_error():
    assert gui_app._convert_input_label("Some Vendor") == "Some Vendor Config:"


@pytest.mark.parametrize(
    "source, expected", FILE_LABELS + [("Cisco FTD", FTD_API_LABEL)],
)
def test_source_change_sets_label(source, expected):
    """Picking a source in the Convert tab shows that source's label."""
    app = MagicMock()
    app.source_var.get.return_value = source
    gui_app.App._on_source_change(app)
    assert _shown_label(app) == expected


@pytest.mark.parametrize(
    "file_mode, expected", [(True, FTD_FILE_LABEL), (False, FTD_API_LABEL)],
)
def test_ftd_mode_toggle_sets_label(file_mode, expected):
    app = MagicMock()
    app.conv_ftd_file_var.get.return_value = file_mode
    gui_app.App._on_ftd_mode_change(app)
    assert _shown_label(app) == expected


def test_old_labels_are_gone_from_app_and_readme():
    for name in ("gui_app.py", "README.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        for old in OLD_LABELS:
            assert old not in text, f"{name} still quotes {old!r}"
