"""The FortiGate -> Palo Alto converter reports what it does not convert.

pa_converter.main() prints a 'NOT CONVERTED' block after the normal output
and writes the same list to the ``not_converted`` key of the summary file.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pa_converter  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

FG_YAML = """\
system_interface:
  - port1:
      type: physical
      alias: wan1
      ip: [203.0.113.1, 255.255.255.0]
  - port2:
      type: physical
      alias: lan1
      ip: [192.168.1.1, 255.255.255.0]
firewall_address:
  - HOST_A:
      subnet: [10.0.0.5, 255.255.255.255]
firewall_service_custom:
  - HTTP:
      tcp-portrange: 80
firewall_policy:
  - 1:
      name: Allow_Out
      srcintf: port2
      dstintf: port1
      srcaddr: HOST_A
      dstaddr: all
      service: HTTP
      action: accept
router_static:
  - 1:
      dst: [10.50.0.0, 255.255.255.0]
      gateway: 203.0.113.254
      device: port1
"""

UNSUPPORTED_YAML = """\
firewall_vip:
  - WEB_VIP:
      extip: 203.0.113.10
      mappedip: 192.168.1.10
  - MAIL_VIP:
      extip: 203.0.113.11
      mappedip: 192.168.1.11
vpn_ipsec_phase1-interface:
  - TO_BRANCH:
      interface: port1
      remote-gw: 198.51.100.1
"""


def _summary(base):
    with open(f"{base}_summary.json", encoding="utf-8") as fh:
        return json.load(fh)


def _run_main(tmp_path, capsys, yaml_text):
    input_file = tmp_path / "fg.yaml"
    input_file.write_text(yaml_text, encoding="utf-8")
    base = tmp_path / "out"
    rc = pa_converter.main([str(input_file), "-o", str(base)])
    return rc, capsys.readouterr().out, _summary(base)


def test_not_converted_block_and_summary_for_vip_and_ipsec(tmp_path, capsys):
    rc, out, summary = _run_main(tmp_path, capsys, FG_YAML + UNSUPPORTED_YAML)
    assert rc == 0

    by_section = {i["section"]: i for i in summary["not_converted"]}
    assert set(by_section) == {"firewall vip", "vpn ipsec phase1-interface"}
    assert by_section["firewall vip"]["count"] == 2
    assert by_section["vpn ipsec phase1-interface"]["count"] == 1

    assert out.count("NOT CONVERTED") == 1
    # The block comes after the normal completion output.
    assert out.index("CONVERSION COMPLETE") < out.index("NOT CONVERTED")
    block = out[out.index("NOT CONVERTED"):]
    assert "to PAN-OS" in block
    assert "  - firewall vip: 2" in block
    assert "  - vpn ipsec phase1-interface: 1" in block
    for item in summary["not_converted"]:
        assert item["consequence"]
        assert item["consequence"] in block
    # The rest of the summary is unchanged by the new key.
    assert summary["conversion_summary"]["security_rules"]["total"] == 1
    assert "conversion_failures" in summary


def test_no_not_converted_block_when_nothing_unsupported(tmp_path, capsys):
    rc, out, summary = _run_main(tmp_path, capsys, FG_YAML)
    assert rc == 0
    assert summary["not_converted"] == []
    assert "NOT CONVERTED" not in out
    assert "unsupported" not in out.lower()


def test_unsupported_check_failure_does_not_change_exit_code(
        tmp_path, capsys, monkeypatch):
    def boom(_config):
        raise RuntimeError("bad section")

    monkeypatch.setattr(pa_converter, "find_unsupported_sections", boom)
    rc, out, summary = _run_main(tmp_path, capsys, FG_YAML + UNSUPPORTED_YAML)
    assert rc == 0
    assert summary["not_converted"] == []
    assert "NOT CONVERTED" not in out
    assert "[WARNING] Could not check for unsupported sections: bad section" in out


def test_missing_shared_module_warns_and_still_converts(
        tmp_path, capsys, monkeypatch):
    """A build without the shared report module converts, with a warning."""
    monkeypatch.setattr(pa_converter, "find_unsupported_sections", None)
    monkeypatch.setattr(pa_converter, "_UNSUPPORTED_IMPORT_ERROR",
                        "No module named 'unsupported_report'")
    rc, out, summary = _run_main(tmp_path, capsys, FG_YAML + UNSUPPORTED_YAML)
    assert rc == 0
    assert summary["not_converted"] == []
    assert "NOT CONVERTED" not in out
    assert ("[WARNING] Could not check for unsupported sections: "
            "No module named 'unsupported_report'") in out


def test_script_run_finds_shared_module_without_path_help(tmp_path):
    """Run as a plain script (no conftest, no PYTHONPATH) from another folder.

    Proves pa_converter.py itself locates the shared module in the sibling
    FortiGateToFTDTool folder.
    """
    input_file = tmp_path / "fg.yaml"
    input_file.write_text(FG_YAML + UNSUPPORTED_YAML, encoding="utf-8")
    base = tmp_path / "out"
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONIOENCODING"] = "utf-8"
    result = subprocess.run(
        [sys.executable,
         str(ROOT / "FortiGateToPaloAltoTool" / "pa_converter.py"),
         str(input_file), "-o", str(base)],
        cwd=str(tmp_path), env=env, capture_output=True, text=True,
        encoding="utf-8", timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Could not check for unsupported sections" not in result.stdout
    assert "  - firewall vip: 2" in result.stdout
    sections = {i["section"] for i in _summary(base)["not_converted"]}
    assert sections == {"firewall vip", "vpn ipsec phase1-interface"}


def test_full_build_profile_bundles_the_shared_module():
    """Every build profile that ships pa_converter also ships the report."""
    profiles = json.loads(
        (ROOT / "build_profiles.json").read_text(encoding="utf-8"))
    with_pa = [n for n, p in profiles.items()
               if "pa_converter" in p["hidden_imports"]]
    assert with_pa  # the full profile
    for name in with_pa:
        hidden = profiles[name]["hidden_imports"]
        assert "unsupported_report" in hidden, name
        assert "common" in hidden, name
        assert "FortiGateToFTDTool" in profiles[name]["tool_dirs"], name
