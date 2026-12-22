"""Tests for the hint under the Convert tab's FTD "Use JSON config file" toggle.

Display-free: the hint's wording is checked against what
CiscoFTDToFortiGateTool/ftd_file_reader.py really parses.
"""
import json
import re
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / "CiscoFTDToFortiGateTool"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import gui_app  # noqa: E402
import ftd_file_reader  # noqa: E402
import ftd_reader  # noqa: E402

GUI_SOURCE = (ROOT / "gui_app.py").read_text(encoding="utf-8")


def test_sections_match_the_file_reader():
    assert list(gui_app.FTD_FILE_SECTIONS) == ftd_file_reader._SECTIONS


def test_hint_is_one_line_and_names_real_sections():
    hint = gui_app.FTD_FILE_HINT
    assert "\n" not in hint
    assert "JSON object" in hint
    listed = re.search(r"\(([^)]*…)\)", hint).group(1)
    named = re.findall(r"[a-z0-9]+_[a-z0-9_]+", listed)
    assert named, "hint should name at least one section key"
    for key in named:
        assert key in ftd_file_reader._SECTIONS, key


def test_hint_names_a_real_way_to_produce_the_file():
    assert "FTDReader.read_all()" in gui_app.FTD_FILE_HINT
    assert callable(ftd_reader.FTDReader.read_all)


def test_file_built_as_the_hint_says_is_read(tmp_path):
    """One object keyed by section: plain lists and FDM pages both load."""
    data = {key: [{"name": key}] for key in gui_app.FTD_FILE_SECTIONS}
    data["network_objects"] = {"items": [{"name": "paged"}]}
    del data["access_rules"]  # a missing section is read as empty
    path = tmp_path / "ftd_snapshot.json"
    path.write_text(json.dumps(data), encoding="utf-8")

    result = ftd_file_reader.FTDFileReader(str(path)).read_all()

    assert list(result) == list(gui_app.FTD_FILE_SECTIONS)
    assert result["network_objects"] == [{"name": "paged"}]
    assert result["tcp_ports"] == [{"name": "tcp_ports"}]
    assert result["access_rules"] == []


def test_file_that_is_not_an_object_is_refused(tmp_path):
    path = tmp_path / "list.json"
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError):
        ftd_file_reader.FTDFileReader(str(path)).read_all()


def test_hint_shows_with_ftd_source():
    app = MagicMock()
    app.source_var.get.return_value = "Cisco FTD"
    gui_app.App._on_source_change(app)
    app.conv_ftd_file_check.grid.assert_called()
    app.conv_ftd_file_hint.grid.assert_called()
    app.conv_ftd_file_hint.grid_remove.assert_not_called()


@pytest.mark.parametrize("source", ["FortiGate", "Cisco ASA", "Palo Alto"])
def test_hint_hides_with_any_other_source(source):
    app = MagicMock()
    app.source_var.get.return_value = source
    gui_app.App._on_source_change(app)
    app.conv_ftd_file_check.grid_remove.assert_called()
    app.conv_ftd_file_hint.grid_remove.assert_called()
    app.conv_ftd_file_hint.grid.assert_not_called()


def test_hint_label_is_dim_and_starts_hidden():
    block = GUI_SOURCE.split("self.conv_ftd_file_hint = ttk.Label(", 1)[1]
    block = block.split("# Row 16", 1)[0]
    assert "text=FTD_FILE_HINT" in block
    assert "foreground=_FG_DIM" in block
    assert "self.conv_ftd_file_hint.grid_remove()" in block


def test_help_tab_explains_the_file():
    assert "Where the FTD JSON file comes from" in GUI_SOURCE
    block = GUI_SOURCE.split("Where the FTD JSON file comes from", 1)[1][:1200]
    assert "FTDReader.read_all()" in block
    assert "FTD_FILE_SECTIONS" in block
    assert '{"items": [...]}' in block
