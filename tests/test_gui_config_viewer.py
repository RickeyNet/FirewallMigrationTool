"""Tests for the Config Viewer tab: one per row of docs/config-viewer-audit.md.

Each test writes a small sample of a file kind into a temporary folder and
loads it through the viewer's own functions (`_load_viewer_files`,
`_open_viewer_file`, `_on_viewer_select`), with hidden Tk widgets and the
message boxes and file dialog recorded instead of shown.
"""
import json
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import gui_app  # noqa: E402

tk = gui_app.tk


@pytest.fixture
def viewer(tk_root, tmp_path, monkeypatch):
    """The viewer's widgets and methods, without the rest of the app."""
    frame = gui_app.ttk.Frame(tk_root)
    app = types.SimpleNamespace(
        viewer_dir_var=tk.StringVar(tk_root, value=str(tmp_path)),
        viewer_base_var=tk.StringVar(tk_root, value="ftd_config"),
        viewer_listbox=tk.Listbox(frame),
        viewer_text=tk.Text(frame, state=tk.DISABLED),
        _viewer_match_label=gui_app.ttk.Label(frame),
        _viewer_files=[],
        _viewer_search_idx="1.0",
        boxes=[],
        dir=tmp_path,
    )
    for name in ("_load_viewer_files", "_open_viewer_file", "_on_viewer_select",
                 "_show_viewer_file", "_set_viewer_text", "_clear_viewer_text",
                 "_viewer_clear_highlights"):
        setattr(app, name, types.MethodType(getattr(gui_app.App, name), app))

    for kind in ("showerror", "showinfo", "showwarning"):
        monkeypatch.setattr(
            gui_app.messagebox, kind,
            lambda title, message="", _k=kind, **kw: app.boxes.append((_k, title, message)),
        )

    def listed():
        return list(app.viewer_listbox.get(0, tk.END))

    def shown():
        return app.viewer_text.get("1.0", "end-1c")

    def click(name):
        app.viewer_listbox.selection_clear(0, tk.END)
        app.viewer_listbox.selection_set(listed().index(name))
        app._on_viewer_select(None)
        return shown()

    def open_file(path):
        monkeypatch.setattr(gui_app.filedialog, "askopenfilename", lambda **kw: str(path))
        app._open_viewer_file()
        return shown()

    app.listed, app.shown, app.click, app.open_file = listed, shown, click, open_file
    yield app
    frame.destroy()


def _write(folder, name, text, encoding="utf-8"):
    path = folder / name
    path.write_bytes(text.encode(encoding))
    return path


# Row 1: FortiGate .conf output ---------------------------------------------

def test_fortigate_conf_output_is_listed_and_shown(viewer):
    conf = "config firewall address\n    edit \"web\"\n        set subnet 10.0.0.5/32\n    next\nend\n"
    _write(viewer.dir, "fg_config.conf", conf)
    viewer.viewer_base_var.set("fg_config")

    viewer._load_viewer_files()

    assert viewer.listed() == ["fg_config.conf"]
    assert viewer.boxes == []
    assert viewer.click("fg_config.conf") == conf


def test_help_no_longer_says_conf_is_not_displayed():
    source = (ROOT / "gui_app.py").read_text(encoding="utf-8")
    assert "is not displayed here" not in source
    assert "Open File..." in source


# Row 2: source inputs ------------------------------------------------------

@pytest.mark.parametrize("name, text", [
    ("fortigate.yaml", "firewall_address:\n  - web:\n      subnet: [10.0.0.5, 255.255.255.255]\n"),
    ("panos.xml", "<config><devices><entry name=\"fw\"/></devices></config>\n"),
    ("asa.txt", "hostname asa1\nobject network web\n host 10.0.0.5\n"),
])
def test_source_inputs_open_as_they_are(viewer, name, text):
    path = _write(viewer.dir, name, text)

    assert viewer.open_file(path) == text
    assert viewer.listed() == [name]
    assert viewer.boxes == []


def test_open_file_cancelled_changes_nothing(viewer, monkeypatch):
    _write(viewer.dir, "ftd_config_address_objects.json", "[]")
    viewer._load_viewer_files()
    before = viewer.click("ftd_config_address_objects.json")
    monkeypatch.setattr(gui_app.filedialog, "askopenfilename", lambda **kw: "")

    viewer._open_viewer_file()

    assert viewer.listed() == ["ftd_config_address_objects.json"]
    assert viewer.shown() == before


# Row 3: FTD JSON export under any name ---------------------------------------

def test_ftd_export_opens_whatever_its_name(viewer):
    path = _write(viewer.dir, "export.json", '{"network_objects":[{"name":"web"}]}')

    assert viewer.open_file(path) == json.dumps(
        {"network_objects": [{"name": "web"}]}, indent=2)


# Row 4: encodings ----------------------------------------------------------

def test_file_that_is_not_utf8_replaces_the_previous_file(viewer):
    _write(viewer.dir, "ftd_config_address_objects.json", '[{"name": "first"}]')
    _write(viewer.dir, "ftd_config_summary.json", '{"site": "büro"}', encoding="cp1252")
    viewer._load_viewer_files()
    viewer.click("ftd_config_address_objects.json")

    shown = viewer.click("ftd_config_summary.json")

    assert "first" not in shown
    assert '"site"' in shown and "b\ufffdro" in shown


def test_file_with_a_byte_order_mark_is_formatted_as_json(viewer):
    _write(viewer.dir, "ftd_config_summary.json", '{"a":1}', encoding="utf-8-sig")
    viewer._load_viewer_files()

    assert viewer.click("ftd_config_summary.json") == '{\n  "a": 1\n}'


def test_utf16_file_is_read(viewer):
    _write(viewer.dir, "ftd_config_summary.json", '{"a":"büro"}', encoding="utf-16")
    viewer._load_viewer_files()

    assert viewer.click("ftd_config_summary.json") == '{\n  "a": "büro"\n}'


@pytest.mark.parametrize("encoding", ["utf-16-le", "utf-16-be"])
def test_utf16_file_without_a_byte_order_mark_is_read(viewer, encoding):
    _write(viewer.dir, "ftd_config_summary.json", '{"a":"büro"}', encoding=encoding)
    viewer._load_viewer_files()

    assert viewer.click("ftd_config_summary.json") == '{\n  "a": "büro"\n}'


def test_utf16_text_without_a_byte_order_mark_is_shown_as_it_is(viewer):
    text = "config system global\r\n    set hostname \"Büro-FW\"\r\nend\r\n"
    path = viewer.dir / "fg_config.conf"
    path.write_bytes(text.encode("utf-16-le"))

    assert gui_app.read_viewer_file(str(path)) == text


@pytest.mark.parametrize("data", [
    b"PK\x03\x04\x00\x00\x00\x08\x00rest!",           # even length, zeros both sides
    b"\x01\x00\x02\x00\x03\x00\x04\x00\x05\x00\x06\x00",  # 16-bit numbers, not text
])
def test_binary_file_of_even_length_is_still_not_text(viewer, data):
    path = viewer.dir / "backup.bin"
    path.write_bytes(data)

    assert gui_app.read_viewer_file(str(path)) == gui_app.VIEWER_NOT_TEXT_MESSAGE


def test_file_that_is_not_text_gives_a_plain_message(viewer):
    path = viewer.dir / "backup.zip"
    path.write_bytes(b"PK\x03\x04\x00\x00\x00\x08\x00rest")

    assert viewer.open_file(path) == gui_app.VIEWER_NOT_TEXT_MESSAGE


def test_file_that_cannot_be_read_gives_a_plain_message(viewer):
    shown = gui_app.read_viewer_file(str(viewer.dir / "gone.json"))

    assert shown.startswith("Could not read this file:")


# Row 5: follows the Convert tab ----------------------------------------------

def test_default_base_follows_the_target_but_a_typed_name_stays(tk_root):
    var = tk.StringVar(tk_root, value="ftd_config")
    gui_app.follow_default_base(var, "pa_config")
    assert var.get() == "pa_config"

    var.set("site_a")
    gui_app.follow_default_base(var, "fg_config")
    assert var.get() == "site_a"

    gui_app.follow_default_base(None, "fg_config")  # viewer tab not built yet


@pytest.mark.parametrize("platform, base", [
    ("Palo Alto PAN-OS", "pa_config"),
    ("FortiGate", "fg_config"),
    ("Cisco FTD", "ftd_config"),
])
def test_choosing_a_target_sets_the_viewer_base(tk_root, monkeypatch, platform, base):
    from unittest.mock import MagicMock
    for flag in ("_PA_AVAILABLE", "_PA_TO_FG_AVAILABLE", "_FTD_TO_FG_AVAILABLE"):
        monkeypatch.setattr(gui_app, flag, True)
    app = MagicMock()
    app.platform_var.get.return_value = platform
    app._current_source = "Palo Alto" if platform == "FortiGate" else "FortiGate"
    app.viewer_base_var = tk.StringVar(tk_root, value="xx_unset")
    app.viewer_base_var.set("pa_config" if base != "pa_config" else "ftd_config")

    gui_app.App._on_platform_change(app)

    assert app.viewer_base_var.get() == base


def test_starting_a_conversion_points_the_viewer_at_its_output(tk_root, tmp_path):
    app = types.SimpleNamespace(
        viewer_dir_var=tk.StringVar(tk_root, value="somewhere"),
        viewer_base_var=tk.StringVar(tk_root, value="ftd_config"),
        conv_outdir_var=tk.StringVar(tk_root, value=str(tmp_path)),
        conv_output_var=tk.StringVar(tk_root, value="site_a"),
    )

    gui_app.App._sync_viewer_to_convert(app)

    assert app.viewer_dir_var.get() == str(tmp_path)
    assert app.viewer_base_var.get() == "site_a"

    # Blank Convert fields leave the viewer as it was.
    app.conv_outdir_var.set("")
    app.conv_output_var.set("")
    gui_app.App._sync_viewer_to_convert(app)
    assert app.viewer_dir_var.get() == str(tmp_path)
    assert app.viewer_base_var.get() == "site_a"

    gui_app.App._sync_viewer_to_convert(types.SimpleNamespace())  # no viewer tab


def test_run_convert_syncs_the_viewer_first():
    source = (ROOT / "gui_app.py").read_text(encoding="utf-8")
    body = source.split("    def _run_convert(self) -> None:\n", 1)[1]
    assert body.lstrip().startswith("self._sync_viewer_to_convert()")


def test_pa_config_files_list_once_the_base_is_set(viewer):
    _write(viewer.dir, "pa_config_address_objects.json", '[{"name":"web"}]')
    viewer.viewer_base_var.set("pa_config")

    viewer._load_viewer_files()

    assert viewer.listed() == ["pa_config_address_objects.json"]


# Row 6: base name is plain text ----------------------------------------------

def test_base_name_with_brackets_is_found(viewer):
    _write(viewer.dir, "site[1]_address_objects.json", "[]")
    _write(viewer.dir, "site1_address_objects.json", "[]")
    viewer.viewer_base_var.set("site[1]")

    viewer._load_viewer_files()

    assert viewer.listed() == ["site[1]_address_objects.json"]


def test_base_name_star_does_not_list_everything(viewer):
    _write(viewer.dir, "ftd_config_address_objects.json", "[]")
    viewer.viewer_base_var.set("*")

    viewer._load_viewer_files()

    assert viewer.listed() == []
    assert viewer.boxes and viewer.boxes[0][1] == "No Files"


def test_folder_name_with_brackets_is_found(viewer):
    folder = viewer.dir / "run[2]"
    folder.mkdir()
    _write(folder, "ftd_config_summary.json", "{}")
    viewer.viewer_dir_var.set(str(folder))

    viewer._load_viewer_files()

    assert viewer.listed() == ["ftd_config_summary.json"]


# Row 7: non-English characters -------------------------------------------------

def test_non_english_names_stay_readable(viewer):
    _write(viewer.dir, "ftd_config_address_objects.json", '[{"name":"büro-netz"}]')
    viewer._load_viewer_files()

    shown = viewer.click("ftd_config_address_objects.json")

    assert "büro-netz" in shown
    assert "\\u00fc" not in shown


# Row 9: what already worked still does ----------------------------------------

def test_ftd_output_lists_and_reindents_as_before(viewer):
    for part in ("address_objects", "summary", "metadata", "failed_imports"):
        _write(viewer.dir, f"ftd_config_{part}.json", '{"k":[1,2]}')
    _write(viewer.dir, "other_summary.json", "{}")
    viewer.viewer_base_var.set("")  # empty falls back to ftd_config

    viewer._load_viewer_files()

    assert viewer.listed() == [
        "ftd_config_address_objects.json", "ftd_config_failed_imports.json",
        "ftd_config_metadata.json", "ftd_config_summary.json",
    ]
    assert viewer.click("ftd_config_summary.json") == json.dumps({"k": [1, 2]}, indent=2)


def test_missing_folder_gives_the_invalid_directory_message(viewer):
    viewer.viewer_dir_var.set(str(viewer.dir / "nope"))

    viewer._load_viewer_files()

    assert viewer.boxes == [("showerror", "Invalid Directory",
                             "Please select a valid config directory.")]


# Load Files and the right pane ----------------------------------------------

def test_loading_another_base_empties_the_right_pane(viewer):
    _write(viewer.dir, "ftd_config_address_objects.json", '[{"name": "first"}]')
    _write(viewer.dir, "pa_config_address_objects.json", '[{"name": "second"}]')
    viewer._load_viewer_files()
    assert "first" in viewer.click("ftd_config_address_objects.json")
    viewer._viewer_search_idx = "2.0"
    viewer._viewer_match_label.configure(text="1 of 1")
    viewer.viewer_text.tag_add("search_hit", "1.0", "1.3")

    viewer.viewer_base_var.set("pa_config")
    viewer._load_viewer_files()

    assert viewer.listed() == ["pa_config_address_objects.json"]
    assert viewer.shown() == ""
    assert viewer._viewer_search_idx == "1.0"
    assert str(viewer._viewer_match_label.cget("text")) == ""
    assert viewer.viewer_text.tag_ranges("search_hit") == ()
    assert str(viewer.viewer_text.cget("state")) == tk.DISABLED
    assert "second" in viewer.click("pa_config_address_objects.json")


def test_loading_a_base_with_no_files_empties_the_right_pane(viewer):
    _write(viewer.dir, "ftd_config_address_objects.json", '[{"name": "first"}]')
    viewer._load_viewer_files()
    viewer.click("ftd_config_address_objects.json")

    viewer.viewer_base_var.set("nothing_here")
    viewer._load_viewer_files()

    assert viewer.listed() == []
    assert viewer.shown() == ""
    assert [b[:2] for b in viewer.boxes] == [("showinfo", "No Files")]


def test_invalid_folder_keeps_the_list_and_the_file_shown(viewer):
    _write(viewer.dir, "ftd_config_address_objects.json", '[{"name": "first"}]')
    viewer._load_viewer_files()
    before = viewer.click("ftd_config_address_objects.json")

    viewer.viewer_dir_var.set(str(viewer.dir / "nope"))
    viewer._load_viewer_files()

    assert viewer.listed() == ["ftd_config_address_objects.json"]
    assert viewer.shown() == before


def test_viewer_box_is_labelled_base_name_not_json():
    source = (ROOT / "gui_app.py").read_text(encoding="utf-8")
    build = source[source.index("def _build_viewer_tab"):source.index("def _browse_viewer_dir")]
    assert 'text="Base Name:"' in build
    assert "JSON Base Name" not in build
    assert "Enter the JSON Base Name" not in source
