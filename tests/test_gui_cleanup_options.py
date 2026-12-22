"""Tests for the Cleanup tab's per-target "What to Delete" checkboxes,
plus credential redaction and the cleanup password.

Covers, in gui_app.py:
  - the checkbox catalog of each target stays in lock-step with the delete
    flags its cleanup CLI really defines (FTD / PAN-OS)
  - the command line built for each cleanup carries only that target's flags,
    and the confirmation text names exactly the types that will be deleted
  - the checkboxes are rebuilt on a target change and each target keeps its
    own ticks (widget test on a withdrawn Tk root; skipped without a display)
  - a restricted build without the cleanup feature still imports
  - argv redaction / secret extraction handle both the two-token and the
    --flag=value credential forms
"""
import json
import os
import re
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import gui_app  # noqa: E402
import cleanup_auth  # noqa: E402

FTD = "Cisco FTD"
PA = "Palo Alto PAN-OS"
FTD_CLEANUP = ROOT / "FortiGateToFTDTool" / "ftd_api_cleanup.py"
PA_CLEANUP = ROOT / "FortiGateToPaloAltoTool" / "panos_api_cleanup.py"
CLEANUPS = ((FTD, FTD_CLEANUP), (PA, PA_CLEANUP))

# Delete flags that are deliberately not individual checkboxes: --delete-all
# is the "Delete ALL" box, --delete-all-interfaces is CLI-only (FTD).
NOT_A_CHECKBOX = {"--delete-all", "--delete-all-interfaces"}


def _defined_flags(source_path: Path) -> set:
    """All --flag strings registered via add_argument in a CLI module
    (including ones listed after a short form, e.g. '-u', '--username')."""
    text = source_path.read_text(encoding="utf-8")
    return set(re.findall(
        r"add_argument\(\s*(?:['\"]-\w['\"]\s*,\s*)?['\"](--[\w-]+)['\"]", text,
    ))


def _delete_type_flags(source_path: Path) -> set:
    return {
        f for f in _defined_flags(source_path)
        if f.startswith(("--delete-", "--reset-"))
    } - NOT_A_CHECKBOX


def _labels(target):
    return [label for _k, label, _f in gui_app.cleanup_delete_options(target)]


# ---------------------------------------------------------------------------
# The list, per target
# ---------------------------------------------------------------------------
def test_ftd_list_is_the_ftd_cleanups_delete_types():
    assert _labels(FTD) == [
        "Access Rules", "NAT Rules", "Static Routes", "Subinterfaces",
        "EtherChannels",
        "Security Zones", "Bridge Groups", "Service Groups", "Service Objects",
        "Address Groups", "Address Objects", "SNMP Hosts & Users",
        "Physical Interfaces (reset)",
    ]
    # Every checkbox maps to a real flag, and no cleanup flag lacks a checkbox.
    flags = {f for _k, _l, f in gui_app.cleanup_delete_options(FTD)}
    assert flags == _delete_type_flags(FTD_CLEANUP)


def test_panos_list_is_only_what_the_panos_cleanup_can_delete():
    assert _labels(PA) == [
        "Security Rules", "Static Routes", "Zones", "Service Groups",
        "Service Objects", "Address Groups", "Address Objects",
        "Interfaces (delete VLAN & aggregate, reset ethernet)",
    ]
    flags = {f for _k, _l, f in gui_app.cleanup_delete_options(PA)}
    assert flags == _delete_type_flags(PA_CLEANUP)
    # None of the FTD-only types is offered for PAN-OS.
    for ftd_only in ("Physical Interfaces (reset)", "Subinterfaces",
                     "EtherChannels", "Bridge Groups", "SNMP Hosts & Users",
                     "Access Rules", "Security Zones"):
        assert ftd_only not in _labels(PA)


def test_keys_and_flags_are_unique_per_target():
    for target, options in gui_app.CLEANUP_DELETE_OPTIONS.items():
        keys = [k for k, _l, _f in options]
        flags = [f for _k, _l, f in options]
        assert len(set(keys)) == len(keys), target
        assert len(set(flags)) == len(flags), target


@pytest.mark.parametrize("target", ["FortiGate", "Something Else"])
def test_target_without_api_cleanup_has_no_list_and_no_command(target):
    assert gui_app.cleanup_delete_options(target) == []
    all_ticked = {target: {"rules": True}, FTD: {"rules": True}}
    assert gui_app.cleanup_delete_flags(target, all_ticked) == []
    for delete_all in (False, True):
        with pytest.raises(ValueError):
            gui_app.build_cleanup_argv(
                target, host="h", username="u", password="p",
                delete_all=delete_all, ticks=all_ticked,
            )


# ---------------------------------------------------------------------------
# Flags sent to each cleanup
# ---------------------------------------------------------------------------
# Every FTD box ticked (as if the user ticked them, then switched target),
# plus two PAN-OS boxes and a key the PAN-OS cleanup doesn't know.
TICKS = {
    FTD: {k: True for k, _l, _f in gui_app.CLEANUP_DELETE_OPTIONS[FTD]},
    PA: {"zones": True, "interfaces": True, "address-objects": False,
         "reset-physical-interfaces": True, "snmp": True},
}


def _argv(target, **overrides):
    kwargs = dict(
        host="10.0.0.1", username="admin", password="-pw",
        model="ftd-3120", workers="6", ticks=TICKS,
    )
    kwargs.update(overrides)
    return gui_app.build_cleanup_argv(target, **kwargs)


def test_panos_cleanup_gets_only_its_own_ticked_flags():
    argv = _argv(PA, deploy=True)
    assert argv == [
        "--host=10.0.0.1", "--username=admin", "--password=-pw",
        "--commit", "--delete-zones", "--delete-interfaces",
    ]
    # Nothing the FTD list ticked reaches PAN-OS.
    for ftd_flag in ("--reset-physical-interfaces", "--delete-snmp",
                     "--delete-rules", "--delete-routes",
                     "--delete-security-zones", "--delete-subinterfaces",
                     "--delete-etherchannels", "--delete-bridge-groups",
                     "--delete-address-objects", "--appliance-model",
                     "--workers", "--yes", "--deploy"):
        assert ftd_flag not in argv


def test_ftd_cleanup_gets_only_its_own_ticked_flags():
    ticks = {FTD: {"rules": True, "reset-physical-interfaces": True},
             PA: {"zones": True, "interfaces": True}}
    argv = _argv(FTD, ticks=ticks, dry_run=True, deploy=True)
    assert argv == [
        "--host=10.0.0.1", "--username=admin", "--password=-pw",
        "--appliance-model", "ftd-3120", "--workers", "6", "--yes",
        "--dry-run", "--deploy",
        "--delete-rules", "--reset-physical-interfaces",
    ]
    assert "--delete-zones" not in argv and "--delete-interfaces" not in argv


def test_delete_all_sends_only_delete_all():
    for target in (FTD, PA):
        argv = _argv(target, delete_all=True)
        assert [a for a in argv if a.startswith(("--delete-", "--reset-"))] == [
            "--delete-all",
        ], target


def test_nothing_ticked_for_the_target_builds_no_command():
    # Only the other target has ticks: nothing may be deleted.
    with pytest.raises(ValueError):
        _argv(PA, ticks={FTD: TICKS[FTD]})
    with pytest.raises(ValueError):
        _argv(FTD, ticks={PA: TICKS[PA]})
    with pytest.raises(ValueError):
        _argv(PA, ticks=None)


def test_every_flag_sent_is_defined_by_its_cleanup():
    all_ticked = {
        t: {k: True for k, _l, _f in opts}
        for t, opts in gui_app.CLEANUP_DELETE_OPTIONS.items()
    }
    for target, cleanup in CLEANUPS:
        for delete_all in (False, True):
            argv = _argv(target, ticks=all_ticked, dry_run=True, deploy=True,
                         delete_all=delete_all)
            sent = {a.split("=", 1)[0] for a in argv if a.startswith("--")}
            assert sent <= _defined_flags(cleanup), target
        # All of the target's boxes ticked sends all of its type flags.
        assert set(gui_app.cleanup_delete_flags(target, all_ticked)) == (
            _delete_type_flags(cleanup)
        )


def test_cleanups_parse_the_built_command_line(monkeypatch):
    """The real argparse parsers accept what the GUI builds (no stray flags)."""
    import argparse

    class _Parsed(Exception):
        pass

    def _stop_after_parse(self, args=None, namespace=None):
        ns, extra = self.parse_known_args(args, namespace)
        assert not extra, f"unrecognized arguments: {extra}"
        raise _Parsed(ns)

    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", _stop_after_parse)

    if gui_app.cleanup_main is None:
        pytest.skip("cleanup modules not present in this build")
    with pytest.raises(_Parsed) as ftd:
        gui_app.cleanup_main(_argv(FTD, ticks={FTD: {"rules": True}}))
    ns = ftd.value.args[0]
    assert ns.delete_rules and ns.yes and not ns.delete_all
    assert not ns.reset_physical_interfaces and not ns.delete_snmp

    if gui_app.pa_cleanup_main is None:
        pytest.skip("PAN-OS cleanup not present in this build")
    with pytest.raises(_Parsed) as pa:
        gui_app.pa_cleanup_main(_argv(PA, deploy=True))
    ns = pa.value.args[0]
    assert ns.delete_zones and ns.delete_interfaces and ns.commit
    assert not ns.delete_all and not ns.delete_address_objects
    assert not ns.delete_security_rules


# ---------------------------------------------------------------------------
# The confirmation names exactly what will be deleted
# ---------------------------------------------------------------------------
def _named(message):
    return [line.strip()[2:] for line in message.splitlines()
            if line.strip().startswith("\u2022 ")]


def test_confirmation_names_only_the_types_whose_flags_are_sent():
    for target in (FTD, PA):
        options = gui_app.cleanup_delete_options(target)
        sent = gui_app.cleanup_delete_flags(target, TICKS)
        expected = [label for _k, label, flag in options if flag in sent]
        assert _named(gui_app.cleanup_confirm_message(target, TICKS)) == expected

    message = gui_app.cleanup_confirm_message(PA, TICKS)
    assert _named(message) == [
        "Zones", "Interfaces (delete VLAN & aggregate, reset ethernet)",
    ]
    assert "PAN-OS device" in message and "FTD" not in message
    assert "Physical Interfaces" not in message and "SNMP" not in message


def test_confirmation_for_delete_all_names_every_type_of_that_target():
    for target, device in ((FTD, "FTD"), (PA, "PAN-OS")):
        message = gui_app.cleanup_confirm_message(target, {}, delete_all=True)
        assert _named(message) == _labels(target)
        assert f"DELETE ALL custom objects from the {device} device" in message
    assert "Physical Interfaces" not in gui_app.cleanup_confirm_message(
        PA, TICKS, delete_all=True,
    )


# ---------------------------------------------------------------------------
# The checkboxes: rebuilt on a target change, ticks kept per target
# ---------------------------------------------------------------------------
@pytest.fixture
def cleanup_tab(tk_root):
    frame = gui_app.ttk.Frame(tk_root)
    app = types.SimpleNamespace(
        _cln_del_frame=frame, _cln_del_vars_by_target={}, cln_del_vars={},
    )
    app.update = lambda target: gui_app.App._update_cleanup_delete_options(app, target)
    app.ticks = lambda: gui_app.App._cleanup_delete_ticks(app)
    app.labels = lambda: [w.cget("text") for w in frame.winfo_children()]
    yield app
    frame.destroy()


def test_checkboxes_are_rebuilt_for_each_target(cleanup_tab):
    cleanup_tab.update(FTD)
    assert cleanup_tab.labels() == _labels(FTD)
    assert "Physical Interfaces (reset)" in cleanup_tab.labels()

    cleanup_tab.update(PA)
    assert cleanup_tab.labels() == _labels(PA)
    assert "Physical Interfaces (reset)" not in cleanup_tab.labels()
    assert set(cleanup_tab.cln_del_vars) == {
        k for k, _l, _f in gui_app.cleanup_delete_options(PA)
    }

    # Rebuilding the same target twice doesn't duplicate the checkboxes.
    cleanup_tab.update(PA)
    assert cleanup_tab.labels() == _labels(PA)

    # FortiGate has no API cleanup: its tab is locked, the list is left alone.
    cleanup_tab.update("FortiGate")
    assert cleanup_tab.labels() == _labels(PA)


def test_ticks_stay_with_their_target(cleanup_tab):
    cleanup_tab.update(FTD)
    cleanup_tab.cln_del_vars["reset-physical-interfaces"].set(True)
    cleanup_tab.cln_del_vars["service-groups"].set(True)

    cleanup_tab.update(PA)
    # Every PAN-OS box starts unticked, even the types FTD shares by name.
    assert not any(v.get() for v in cleanup_tab.cln_del_vars.values())
    assert gui_app.cleanup_delete_flags(PA, cleanup_tab.ticks()) == []
    assert gui_app.cleanup_delete_labels(PA, cleanup_tab.ticks()) == []
    with pytest.raises(ValueError):
        _argv(PA, ticks=cleanup_tab.ticks())

    cleanup_tab.cln_del_vars["zones"].set(True)
    assert gui_app.cleanup_delete_flags(PA, cleanup_tab.ticks()) == ["--delete-zones"]

    cleanup_tab.update(FTD)
    assert gui_app.cleanup_delete_flags(FTD, cleanup_tab.ticks()) == [
        "--delete-service-groups", "--reset-physical-interfaces",
    ]


# ---------------------------------------------------------------------------
# 'Delete ALL custom objects': one shared box, unticked on a target change
# ---------------------------------------------------------------------------
class _Box:
    def __init__(self, value=False):
        self.value = value

    def set(self, value):
        self.value = value

    def get(self):
        return self.value


def _delete_all_app(target):
    app = types.SimpleNamespace(cln_all_var=_Box(), _cln_all_target=target)
    app.switch = lambda t: gui_app.App._reset_delete_all_for_target(app, t)
    return app


def test_delete_all_tick_is_cleared_when_the_target_changes():
    app = _delete_all_app(FTD)
    app.cln_all_var.set(True)
    app.switch(PA)
    assert app.cln_all_var.get() is False

    # ...and in every direction, including through the locked FortiGate tab.
    app.cln_all_var.set(True)
    app.switch("FortiGate")
    assert app.cln_all_var.get() is False
    app.cln_all_var.set(True)
    app.switch(FTD)
    assert app.cln_all_var.get() is False


def test_delete_all_tick_survives_a_redraw_for_the_same_target():
    app = _delete_all_app(FTD)
    app.cln_all_var.set(True)
    app.switch(FTD)  # e.g. the source changed, the target did not
    assert app.cln_all_var.get() is True


def test_delete_all_reset_is_a_no_op_when_the_cleanup_tab_was_never_built():
    app = types.SimpleNamespace()
    gui_app.App._reset_delete_all_for_target(app, PA)
    assert not hasattr(app, "_cln_all_target")


def test_platform_change_resets_delete_all_for_the_new_target():
    from unittest.mock import MagicMock

    app = MagicMock()
    app.platform_var.get.return_value = FTD
    app._current_source = "FortiGate"
    gui_app.App._on_platform_change(app)
    app._reset_delete_all_for_target.assert_called_once_with(FTD)


# ---------------------------------------------------------------------------
# Restricted builds without the cleanup feature
# ---------------------------------------------------------------------------
def test_update_is_a_no_op_when_the_cleanup_tab_was_never_built():
    app = types.SimpleNamespace()  # no Cleanup tab widgets at all
    gui_app.App._update_cleanup_delete_options(app, PA)
    gui_app.App._update_cleanup_delete_options(app, FTD)


def test_build_without_the_cleanup_feature_still_starts(tmp_path):
    profile = tmp_path / "build_profile_runtime.json"
    profile.write_text(json.dumps({"features": {"cleanup": False}}), encoding="utf-8")
    code = (
        "import gui_app\n"
        "assert gui_app._CLEANUP_ENABLED is False\n"
        "assert gui_app.cleanup_main is None and gui_app.pa_cleanup_main is None\n"
        "assert gui_app.verify_password is None\n"
        "assert gui_app.cleanup_delete_options('Cisco FTD')\n"
        "assert gui_app.cleanup_delete_options('Palo Alto PAN-OS')\n"
        "print('started')\n"
    )
    env = dict(os.environ, FMT_BUILD_PROFILE_FILE=str(profile))
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=str(ROOT), env=env,
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert "started" in result.stdout


def test_redact_argv_two_token_and_equals_forms():
    argv = [
        "--host=10.0.0.1", "--username=admin", "--password=s3cret",
        "-p", "other", "--auth-password=aaa", "--dry-run",
    ]
    redacted = gui_app._redact_argv(argv)
    joined = " ".join(redacted)
    assert "s3cret" not in joined
    assert "other" not in joined
    assert "aaa" not in joined
    assert "--password=***REDACTED***" in redacted
    assert "--auth-password=***REDACTED***" in redacted
    assert "***REDACTED***" in redacted  # the value after -p
    assert "--host=10.0.0.1" in redacted  # host is not a secret
    assert "--dry-run" in redacted


def test_argv_secret_values_extraction():
    argv = [
        "--host=10.0.0.1", "--password=s3cret", "-p", "two-token",
        "--auth-password=aaa", "--deploy",
    ]
    secrets = gui_app._argv_secret_values(argv)
    assert secrets == ["s3cret", "two-token", "aaa"]


def test_scrub_secrets_uses_plain_string_snapshot():
    scrubbed = gui_app.App._scrub_secrets(
        "error at https://admin:hunter2@fw/api", ["hunter2"],
    )
    assert "hunter2" not in scrubbed
    assert "***REDACTED***" in scrubbed


def test_cleanup_auth_roundtrip(tmp_path, monkeypatch):
    auth_file = tmp_path / "cleanup_auth.json"
    monkeypatch.setattr(cleanup_auth, "_AUTH_FILE", str(auth_file))
    # Speed the test up - the iteration count doesn't change the logic.
    monkeypatch.setattr(cleanup_auth, "_ITERATIONS", 10)

    assert not cleanup_auth.has_custom_password()
    cleanup_auth.set_password("correct horse")
    assert cleanup_auth.has_custom_password()
    assert cleanup_auth.verify_password("correct horse")
    assert not cleanup_auth.verify_password("battery staple")

    cleanup_auth.reset_to_default()
    assert not cleanup_auth.has_custom_password()


def test_cleanup_auth_corrupt_override_falls_back(tmp_path, monkeypatch):
    auth_file = tmp_path / "cleanup_auth.json"
    auth_file.write_text('{"salt": 123, "hash": 456}', encoding="utf-8")
    monkeypatch.setattr(cleanup_auth, "_AUTH_FILE", str(auth_file))
    # Corrupt override must not raise (falls back / returns False).
    assert cleanup_auth.verify_password("anything") in (True, False)
