"""Tests for the 'NOT CONVERTED' warning shown after a FortiGate conversion
in gui_app.py (display-free)."""
import json
import os
import queue
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import gui_app  # noqa: E402

SAMPLE = [
    {"section": "VPN IPsec phase 1", "count": 3,
     "consequence": "Site-to-site tunnels will not exist on the target."},
    {"section": "Traffic shapers", "count": 1,
     "consequence": "No bandwidth limits are applied."},
]


def _write_summary(tmp_path, payload, name="ftd_config_summary.json"):
    path = tmp_path / name
    text = payload if isinstance(payload, str) else json.dumps(payload)
    path.write_text(text, encoding="utf-8")
    return str(path)


def _notify(path, stamp_before=None):
    """Run the notice on a fake app; return the fake _show_message."""
    app = MagicMock()
    gui_app.App._notify_not_converted(app, path, stamp_before)
    return app._show_message


# ── Dialog text from a sample summary ───────────────────────────────────
def test_dialog_text_from_sample_summary(tmp_path):
    path = _write_summary(tmp_path, {"not_converted": SAMPLE})
    message = gui_app._build_not_converted_message(
        gui_app._read_not_converted(path),
    )
    assert message == (
        "The conversion finished, but these FortiGate sections were "
        "NOT CONVERTED:\n"
        "\n"
        "• VPN IPsec phase 1 - 3 entries\n"
        "    Site-to-site tunnels will not exist on the target.\n"
        "• Traffic shapers - 1 entry\n"
        "    No bandwidth limits are applied.\n"
        "\n"
        "The import will not include them. Configure them by hand on the "
        "target firewall."
    )


def test_notice_shows_themed_warning(tmp_path):
    path = _write_summary(tmp_path, {"not_converted": SAMPLE})
    show = _notify(path)
    show.assert_called_once()
    args, kwargs = show.call_args
    assert kwargs == {"kind": "warning"}
    assert args[1] == gui_app._build_not_converted_message(SAMPLE)
    assert "The import will not include them" in args[1]


# ── The three silent cases ──────────────────────────────────────────────
@pytest.mark.parametrize("payload", [
    {"not_converted": []},
    {"statistics": {}},                 # summary from an older converter
    {"not_converted": None},
])
def test_silent_when_key_empty_or_absent(tmp_path, payload):
    path = _write_summary(tmp_path, payload)
    assert gui_app._read_not_converted(path) == []
    _notify(path).assert_not_called()


def test_silent_when_summary_missing(tmp_path):
    path = str(tmp_path / "nope_summary.json")
    assert gui_app._read_not_converted(path) == []
    _notify(path).assert_not_called()


@pytest.mark.parametrize("payload", [
    "{not json",
    "",
    "[1, 2, 3]",
    '{"not_converted": "lots"}',
])
def test_silent_when_summary_unreadable(tmp_path, payload):
    path = _write_summary(tmp_path, payload)
    assert gui_app._read_not_converted(path) == []
    _notify(path).assert_not_called()


def test_silent_when_summary_is_not_a_file(tmp_path):
    """A folder where the file should be cannot be opened."""
    path = tmp_path / "dir_summary.json"
    path.mkdir()
    assert gui_app._read_not_converted(str(path)) == []
    _notify(str(path)).assert_not_called()


# ── Old data and bad entries ────────────────────────────────────────────
def test_silent_for_summary_left_by_an_earlier_run(tmp_path):
    """The conversion failed before writing: the old file is unchanged."""
    path = _write_summary(tmp_path, {"not_converted": SAMPLE})
    _notify(path, gui_app._file_stamp(path)).assert_not_called()


def test_shown_when_summary_rewritten_since_the_stamp(tmp_path):
    path = _write_summary(tmp_path, {"not_converted": []})
    before = gui_app._file_stamp(path)
    _write_summary(tmp_path, {"not_converted": SAMPLE})
    os.utime(path, ns=(before[0] + 10**9, before[0] + 10**9))
    _notify(path, before).assert_called_once()


def test_malformed_entries_are_skipped(tmp_path):
    path = _write_summary(tmp_path, {"not_converted": [
        "junk", {"section": "", "count": 2}, {"section": "A", "count": 0},
        {"section": "B", "count": "4"}, {"section": "C", "count": True},
        {"section": "Kept", "count": 2},
    ]})
    assert gui_app._read_not_converted(path) == [
        {"section": "Kept", "count": 2, "consequence": ""},
    ]
    assert "• Kept - 2 entries\n\n" in gui_app._build_not_converted_message(
        gui_app._read_not_converted(path),
    )


def test_empty_list_builds_no_message():
    assert gui_app._build_not_converted_message([]) == ""


# ── Never blocks or breaks a conversion ─────────────────────────────────
def test_notice_swallows_dialog_errors(tmp_path):
    path = _write_summary(tmp_path, {"not_converted": SAMPLE})
    app = MagicMock()
    app._show_message.side_effect = RuntimeError("no display")
    gui_app.App._notify_not_converted(app, path)  # must not raise


def _convert_app(tmp_path, source):
    app = MagicMock()
    app._current_source = source
    app._current_platform = "Cisco FTD"
    app.conv_input_var.get.return_value = "in.yaml"
    app.conv_outdir_var.get.return_value = str(tmp_path)
    app.conv_output_var.get.return_value = "out"
    app.conv_model_var.get.return_value = ""
    app.conv_ha_var.get.return_value = ""
    app.conv_module_var.get.return_value = ""
    app._agg_rows = []
    return app


def test_fortigate_convert_checks_its_own_summary_when_done(tmp_path):
    app = _convert_app(tmp_path, "FortiGate")
    gui_app.App._run_convert(app)
    on_done = app._run_in_thread.call_args.kwargs["on_done"]
    on_done()
    app._notify_not_converted.assert_called_once_with(
        os.path.join(str(tmp_path), "out_summary.json"), None,
    )


def test_other_sources_get_no_notice(tmp_path, monkeypatch):
    monkeypatch.setattr(gui_app, "_ASA_AVAILABLE", True)
    monkeypatch.setattr(gui_app, "asa_convert_main", MagicMock(), raising=False)
    app = _convert_app(tmp_path, "Cisco ASA")
    gui_app.App._run_convert(app)
    assert app._run_in_thread.call_args.kwargs["on_done"] is None


def test_finished_run_calls_on_done_once_and_survives_its_failure():
    app = MagicMock()
    app._output_queue = queue.Queue()
    app._output_queue.put((MagicMock(), None))
    on_done = MagicMock(side_effect=RuntimeError("boom"))
    app._on_done = on_done
    gui_app.App._poll_output(app)  # must not raise
    on_done.assert_called_once_with()
    assert app._on_done is None
    assert app._running is False
