"""Tests for the Import tab's per-target "Selective Import" checkboxes.

Covers, in gui_app.py:
  - the checkbox catalog of each target stays in lock-step with the selective
    flags its API importer really defines (FTD: --only-*; PAN-OS: none)
  - the command line built for each importer carries only that target's flags
  - the frame is rebuilt / hidden on a target change and keeps each target's
    ticks (widget test on a withdrawn Tk root; skipped without a display)
"""
import re
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import gui_app  # noqa: E402

FTD = "Cisco FTD"
PA = "Palo Alto PAN-OS"
FTD_IMPORTER = ROOT / "FortiGateToFTDTool" / "ftd_api_importer.py"
PA_IMPORTER = ROOT / "FortiGateToPaloAltoTool" / "panos_api_importer.py"


def _defined_flags(source_path: Path) -> set:
    """All --flag strings registered via add_argument in a CLI module
    (including ones listed after a short form, e.g. '-u', '--username')."""
    text = source_path.read_text(encoding="utf-8")
    return set(re.findall(
        r"add_argument\(\s*(?:['\"]-\w['\"]\s*,\s*)?['\"](--[\w-]+)['\"]", text,
    ))


def _selective_flags(source_path: Path) -> set:
    return {f for f in _defined_flags(source_path) if f.startswith("--only-")}


# ---------------------------------------------------------------------------
# The list, per target
# ---------------------------------------------------------------------------
def test_ftd_list_is_the_ftd_importers_selective_flags():
    options = gui_app.selective_import_options(FTD)
    assert [label for _k, label, _f in options] == [
        "Physical Interfaces", "EtherChannels", "Subinterfaces",
        "Bridge Groups", "Security Zones", "Address Objects",
        "Address Groups", "Service Objects", "Service Groups",
        "Static Routes", "Access Rules",
    ]
    # Every checkbox maps to a real flag, and no importer flag lacks a checkbox.
    assert {flag for _k, _l, flag in options} == _selective_flags(FTD_IMPORTER)


def test_panos_list_is_the_panos_importers_selective_flags():
    # panos_api_importer.py always imports everything: it defines no per-type
    # flags, so PAN-OS offers no checkboxes (and none of the FTD-only types).
    # If the importer ever grows --only-* flags this fails until the list
    # in gui_app.SELECTIVE_IMPORT_OPTIONS is extended to match.
    options = gui_app.selective_import_options(PA)
    assert {flag for _k, _l, flag in options} == _selective_flags(PA_IMPORTER)
    assert options == []


def test_keys_and_flags_are_unique_per_target():
    for target, options in gui_app.SELECTIVE_IMPORT_OPTIONS.items():
        keys = [k for k, _l, _f in options]
        flags = [f for _k, _l, f in options]
        assert len(set(keys)) == len(keys), target
        assert len(set(flags)) == len(flags), target


@pytest.mark.parametrize("target", ["FortiGate", "Something Else"])
def test_target_without_selective_import_has_no_list(target):
    assert gui_app.selective_import_options(target) == []


# ---------------------------------------------------------------------------
# Flags sent to each importer
# ---------------------------------------------------------------------------
TICKS = {
    FTD: {"etherchannels": True, "rules": True, "routes": False},
    PA: {"zones": True},
}


def _argv(target, **overrides):
    kwargs = dict(
        host="10.0.0.1", username="admin", password="-pw", base="out/cfg",
        workers="6", ticks=TICKS,
    )
    kwargs.update(overrides)
    return gui_app.build_import_argv(target, **kwargs)


def test_ftd_importer_gets_only_its_ticked_flags():
    argv = _argv(FTD)
    assert argv == [
        "--host=10.0.0.1", "--username=admin", "--password=-pw",
        "--base", "out/cfg", "--workers", "6",
        "--only-etherchannels", "--only-rules",
    ]
    assert set(argv) & _defined_flags(FTD_IMPORTER) >= {
        "--base", "--workers", "--only-etherchannels", "--only-rules",
    }


def test_ftd_importer_gets_no_selective_flags_when_nothing_ticked():
    argv = _argv(FTD, ticks={FTD: {"rules": False}})
    assert not [a for a in argv if a.startswith("--only-")]


def test_panos_importer_never_gets_ftd_flags():
    # FTD ticks are still set (the user switched target); none may reach PAN-OS.
    argv = _argv(PA, deploy=True, debug=True, update_existing=False)
    assert argv == [
        "--host=10.0.0.1", "--username=admin", "--password=-pw",
        "--input", "out/cfg", "--commit", "--debug",
    ]


def test_every_flag_sent_is_defined_by_its_importer():
    all_ticked = {
        t: {k: True for k, _l, _f in opts}
        for t, opts in gui_app.SELECTIVE_IMPORT_OPTIONS.items()
    }
    for target, importer in ((FTD, FTD_IMPORTER), (PA, PA_IMPORTER)):
        argv = _argv(
            target, ticks=all_ticked, deploy=True, debug=True,
            update_existing=False,
        )
        sent = {a.split("=", 1)[0] for a in argv if a.startswith("--")}
        assert sent <= _defined_flags(importer), target


def test_importers_parse_the_built_command_line(monkeypatch):
    """The real argparse parsers accept what the GUI builds (no stray flags)."""
    import argparse

    class _Parsed(Exception):
        pass

    def _stop_after_parse(self, args=None, namespace=None):
        ns, extra = self.parse_known_args(args, namespace)
        assert not extra, f"unrecognized arguments: {extra}"
        raise _Parsed(ns)

    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", _stop_after_parse)

    with pytest.raises(_Parsed) as ftd:
        gui_app.import_main(_argv(FTD))
    ns = ftd.value.args[0]
    assert ns.only_etherchannels and ns.only_rules and not ns.only_routes

    if not gui_app._PA_AVAILABLE:
        pytest.skip("PAN-OS modules not present in this build")
    with pytest.raises(_Parsed) as pa:
        gui_app.pa_import_main(_argv(PA, deploy=True))
    assert pa.value.args[0].commit is True


def test_stale_or_unknown_ticks_are_ignored():
    ticks = {FTD: {"no-such-type": True, "rules": True}, "FortiGate": {"rules": True}}
    assert gui_app.selective_import_flags(FTD, ticks) == ["--only-rules"]
    assert gui_app.selective_import_flags("FortiGate", ticks) == []
    assert gui_app.selective_import_flags(PA, {}) == []


# ---------------------------------------------------------------------------
# The frame itself: rebuilt on a target change, hidden when empty, ticks kept
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def tk_root():
    # One root for the module: creating several Tk interpreters in a single
    # process is unreliable on some Python/Tcl builds.
    tk = gui_app.tk
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display available for Tk")
    root.withdraw()  # never shown: no focus, no window on the desktop
    yield root
    root.destroy()


@pytest.fixture
def import_tab(tk_root):
    holder = gui_app.ttk.Frame(tk_root)
    sel = gui_app.ttk.LabelFrame(holder, text="Selective Import")
    sel.pack()
    btn = gui_app.ttk.Frame(holder)
    btn.pack()
    app = types.SimpleNamespace(
        _imp_sel_frame=sel, _imp_btn_frame=btn,
        _imp_only_vars_by_target={}, imp_only_vars={},
    )
    app.update = lambda target: gui_app.App._update_selective_import_options(app, target)
    app.ticks = lambda: gui_app.App._selective_import_ticks(app)
    app.labels = lambda: [w.cget("text") for w in sel.winfo_children()]
    yield app
    holder.destroy()


def test_frame_lists_ftd_types_and_hides_for_other_targets(import_tab):
    ftd_labels = [label for _k, label, _f in gui_app.selective_import_options(FTD)]

    import_tab.update(FTD)
    assert import_tab.labels() == ftd_labels
    assert import_tab._imp_sel_frame.winfo_manager() == "pack"

    import_tab.update(PA)
    assert import_tab.labels() == []
    assert import_tab._imp_sel_frame.winfo_manager() == ""  # hidden
    assert import_tab.imp_only_vars == {}

    import_tab.update("FortiGate")
    assert import_tab._imp_sel_frame.winfo_manager() == ""

    import_tab.update(FTD)
    assert import_tab.labels() == ftd_labels
    assert import_tab._imp_sel_frame.winfo_manager() == "pack"
    # Re-shown above the buttons, where it was built.
    order = import_tab._imp_sel_frame.master.pack_slaves()
    assert order.index(import_tab._imp_sel_frame) < order.index(import_tab._imp_btn_frame)


def test_ticks_survive_switching_targets_and_stay_with_their_target(import_tab):
    import_tab.update(FTD)
    import_tab.imp_only_vars["rules"].set(True)
    import_tab.imp_only_vars["etherchannels"].set(True)

    import_tab.update(PA)
    # While PAN-OS is the target, the kept FTD ticks send nothing to PAN-OS.
    assert gui_app.selective_import_flags(PA, import_tab.ticks()) == []

    import_tab.update(FTD)
    assert import_tab.imp_only_vars["rules"].get() is True
    assert import_tab.imp_only_vars["etherchannels"].get() is True
    assert import_tab.imp_only_vars["routes"].get() is False
    assert gui_app.selective_import_flags(FTD, import_tab.ticks()) == [
        "--only-etherchannels", "--only-rules",
    ]
    # Rebuilding the same target twice doesn't duplicate the checkboxes.
    import_tab.update(FTD)
    assert len(import_tab.labels()) == len(gui_app.selective_import_options(FTD))
