"""Tests for the Help tab's conversion directions in gui_app.py.

The Help tab must name every source -> target pair the build includes (five
in the full profile), describe the two FortiGate-target conversions from what
their converters really do, and show a restricted build only its own pairs.
"""
import json
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / "CiscoFTDToFortiGateTool", ROOT / "PaloAltoToFortiGateTool"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import gui_app  # noqa: E402

PROFILES = json.loads((ROOT / "build_profiles.json").read_text(encoding="utf-8"))

FIVE = [
    "FortiGate → Cisco FTD",
    "FortiGate → Palo Alto PAN-OS",
    "Cisco ASA → Palo Alto PAN-OS",
    "Palo Alto → FortiGate",
    "Cisco FTD → FortiGate",
]
PA_FG = ("Palo Alto", "FortiGate")
FTD_FG = ("Cisco FTD", "FortiGate")


def _directions(profile):
    p = PROFILES[profile]
    return gui_app.help_directions(p["source_platforms"], p["target_platforms"])


def _plain(segments):
    return "".join(text for text, _tags in segments)


def _help_text(directions):
    return (
        _plain(gui_app.help_overview_segments(directions))
        + _plain(gui_app.help_shared_field_segments(directions))
        + _plain(gui_app.help_direction_segments(directions))
    )


# ---------------------------------------------------------------------------
# Which directions a profile gets
# ---------------------------------------------------------------------------
def test_full_profile_help_names_all_five_directions():
    directions = _directions("full")
    assert [gui_app.help_direction_title(*d) for d in directions] == FIVE
    text = _help_text(directions)
    for title in FIVE:
        assert title in text, title


def test_every_direction_has_an_overview_line():
    assert set(gui_app.HELP_DIRECTION_SUMMARIES) == set(gui_app.CONVERSION_DIRECTIONS)


def test_directions_match_the_target_selector():
    """Help lists exactly the pairs the toolbar lets you pick."""
    app = types.SimpleNamespace()
    picked = [
        (source, target)
        for source in gui_app.SOURCE_PLATFORM_LIST
        for target in gui_app.App._targets_for_source(app, source)
    ]
    assert sorted(picked) == sorted(gui_app.help_directions())


@pytest.mark.parametrize(
    "profile", [name for name in PROFILES if name != "full"]
)
def test_restricted_profile_help_shows_only_its_pairs(profile):
    directions = _directions(profile)
    assert directions == [("FortiGate", "Cisco FTD")]
    text = _help_text(directions)
    assert "FortiGate → Cisco FTD" in text
    for other in FIVE[1:]:
        assert other not in text, other
    for word in ("Palo Alto", "PAN-OS", "Cisco ASA", "FTD Username", "JSON config file"):
        assert word not in text, word
    assert gui_app.help_direction_segments(directions) == []


def test_default_directions_follow_the_running_profile(monkeypatch):
    monkeypatch.setattr(gui_app, "SOURCE_PLATFORM_LIST", ["Palo Alto"])
    monkeypatch.setattr(gui_app, "PLATFORM_LIST", ["FortiGate"])
    assert gui_app.help_directions() == [PA_FG]


# ---------------------------------------------------------------------------
# The shared HA Port / FTD Username field
# ---------------------------------------------------------------------------
def test_field_help_covers_both_jobs_in_the_full_profile():
    text = _plain(gui_app.help_shared_field_segments(_directions("full")))
    assert "HA Port (optional)" in text and "FTD Username" in text
    assert "target" in text and "source" in text
    assert "admin" in text


def test_field_help_is_ha_port_only_without_an_ftd_source():
    text = _plain(gui_app.help_shared_field_segments([("FortiGate", "Cisco FTD")]))
    assert text.startswith("\u2022  HA Port (optional): ")
    assert "Username" not in text


def test_field_help_is_username_only_without_an_ftd_target():
    text = _plain(gui_app.help_shared_field_segments([FTD_FG]))
    assert text.startswith("\u2022  FTD Username: ")
    assert "HA Port" not in text


def test_field_help_is_absent_without_ftd():
    assert gui_app.help_shared_field_segments([PA_FG]) == []


# ---------------------------------------------------------------------------
# The two FortiGate-target sections
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("direction", [PA_FG, FTD_FG])
def test_section_has_input_converted_and_not_converted(direction):
    headings = [h for h, _bullets in gui_app.HELP_DIRECTION_DETAILS[direction]]
    assert headings[:3] == [
        "Input needed", "What is converted", "What is not converted",
    ]
    for _heading, bullets in gui_app.HELP_DIRECTION_DETAILS[direction]:
        assert bullets and all(b.strip() for b in bullets)
    text = _plain(gui_app.help_direction_segments([direction]))
    assert text.startswith(gui_app.help_direction_title(*direction) + "\n")


def test_pa_section_matches_the_converter(tmp_path, monkeypatch, capsys):
    """Claims in the Palo Alto -> FortiGate section, checked on a real run."""
    import fg_converter

    xml = """<config><devices><entry name="localhost.localdomain">
      <network>
        <interface>
          <ethernet><entry name="ethernet1/1"><layer3>
            <ip><entry name="10.0.0.1/24"/></ip>
            <units><entry name="ethernet1/1.10"><tag>10</tag>
              <ip><entry name="10.0.10.1/24"/></ip></entry></units>
          </layer3></entry></ethernet>
          <aggregate-ethernet><entry name="ae1"/></aggregate-ethernet>
        </interface>
        <virtual-router><entry name="default"><routing-table><ip><static-route>
          <entry name="def"><destination>0.0.0.0/0</destination>
            <nexthop><ip-address>10.0.0.254</ip-address></nexthop></entry>
        </static-route></ip></routing-table></entry></virtual-router>
      </network>
      <vsys><entry name="vsys1">
        <zone><entry name="inside"><network><layer3>
          <member>ethernet1/1.10</member></layer3></network></entry></zone>
        <address>
          <entry name="web"><ip-netmask>10.0.10.5/32</ip-netmask></entry>
          <entry name="odd"><ip-wildcard>10.0.0.0/0.0.255.0</ip-wildcard></entry>
        </address>
        <address-group><entry name="tagged"><dynamic><filter>'x'</filter></dynamic></entry></address-group>
        <service><entry name="svc-8080"><protocol><tcp><port>8080</port></tcp></protocol></entry></service>
        <rulebase><security><rules>
          <entry name="app-only"><from><member>inside</member></from><to><member>any</member></to>
            <source><member>any</member></source><destination><member>web</member></destination>
            <application><member>ssl</member></application>
            <service><member>application-default</member></service><action>allow</action></entry>
          <entry name="plain"><from><member>inside</member></from><to><member>any</member></to>
            <source><member>any</member></source><destination><member>web</member></destination>
            <application><member>any</member></application>
            <service><member>svc-8080</member></service><action>allow</action></entry>
        </rules></security></rulebase>
      </entry></vsys>
    </entry></devices></config>"""
    src = tmp_path / "pa.xml"
    src.write_text(xml, encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    assert fg_converter.main([str(src), "-o", "out"]) == 0
    conf = (tmp_path / "out.conf").read_text(encoding="utf-8")
    console = capsys.readouterr().out
    help_text = _plain(gui_app.help_direction_segments([PA_FG]))

    # physical interfaces are commented guidance; VLAN subinterfaces are real
    assert "# MANUAL:" in help_text and "# MANUAL:" in conf
    assert 'edit "ethernet1_1.10"' in conf or "set vlanid 10" in conf
    # aggregate interfaces, odd address types and dynamic groups are skipped
    assert "ae1 (aggregate-ethernet)" in console
    assert '"odd"' not in conf and '"tagged"' not in conf
    # an app-only rule is written disabled; a plain one is not
    policy = conf[conf.index("config firewall policy"):conf.index("config router static")]
    app_only, plain = policy.split("    next\n")[:2]
    assert "app-only" in app_only and "set status disable" in app_only
    assert "plain" in plain and "set status disable" not in plain
    assert 'set schedule "always"' in plain
    # no #config-version= header, so Restore is ruled out in the help
    assert "#config-version=" in help_text
    assert not conf.startswith("#config-version=")
    assert "set gateway 10.0.0.254" in conf


def test_ftd_section_matches_the_converter(tmp_path, monkeypatch, capsys):
    """Claims in the Cisco FTD -> FortiGate section, checked on a real run."""
    import fg_ftd_converter

    data = {
        "interfaces": [
            {"hardwareName": "Ethernet1/1", "ifname": "inside",
             "ipv4": {"ipAddress": {"ipAddress": "10.0.0.1", "netmask": "255.255.255.0"}},
             "securityZone": {"name": "inside_zone"}},
            {"hardwareName": "Ethernet1/2", "enabled": False},
        ],
        "etherchannel_interfaces": [
            {"hardwareName": "Port-channel1", "ifname": "uplink",
             "memberInterfaces": [{"hardwareName": "Ethernet1/2"}]},
        ],
        "security_zones": [{"name": "inside_zone"}],
        "network_objects": [
            {"name": "web", "subType": "HOST", "value": "10.0.0.5"},
            {"name": "gw", "subType": "HOST", "value": "10.0.0.254"},
            {"name": "weird", "subType": "OTHER", "value": "x"},
        ],
        "tcp_ports": [{"name": "DNS_TCP", "port": "53"}, {"name": "HTTPS", "port": "443"}],
        "udp_ports": [{"name": "DNS_UDP", "port": "53"}],
        "access_rules": [
            {"name": "ok", "ruleAction": "TRUST",
             "sourceZones": [{"name": "inside_zone"}],
             "destinationNetworks": {"objects": [{"name": "web"}]},
             "destinationPorts": {"objects": [{"name": "HTTPS"}]},
             "sourcePorts": {"objects": [{"name": "HTTPS"}]}},
            {"name": "broken", "ruleAction": "PERMIT",
             "destinationNetworks": {"objects": [{"name": "weird"}]}},
        ],
        "static_routes": [
            {"name": "def", "networks": [{"name": "any-ipv4"}],
             "gateway": {"name": "gw"}, "iface": {"hardwareName": "Ethernet1/1"}},
        ],
    }
    src = tmp_path / "ftd.json"
    src.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    assert fg_ftd_converter.main(["--input-file", str(src), "-o", "out"]) == 0
    conf = (tmp_path / "out.conf").read_text(encoding="utf-8")
    console = capsys.readouterr().out
    help_text = _plain(gui_app.help_direction_segments([FTD_FG]))

    # interfaces take the logical name, else the hardware name with _ for /
    assert 'edit "inside"' in conf and 'edit "Ethernet1_2"' in conf
    assert "Ethernet1_1" in help_text
    assert "set type aggregate" in conf and "set status down" in conf
    # TRUST becomes accept; source ports are ignored with a warning
    assert "set action accept" in conf
    assert "sourcePorts are not supported" in console
    # an unresolvable rule is written disabled with the comment the help names
    assert "MIGRATION-REVIEW" in help_text and "MIGRATION-REVIEW" in conf
    broken = conf[conf.index('set name "broken"'):]
    assert "set status disable" in broken[:broken.index("    next")]
    assert "Skipped: weird" in console
    # the header offers both ways to apply, as the help says
    assert "Restore" in help_text and "Restore" in conf
    assert "set gateway 10.0.0.254" in conf


# ---------------------------------------------------------------------------
# The Help tab itself, built on a hidden window
# ---------------------------------------------------------------------------
def _built_help(tk_root, cleanup_enabled=True):
    notebook = gui_app.ttk.Notebook(tk_root)
    app = MagicMock()
    app._cleanup_enabled = cleanup_enabled
    app._tk_widgets = []
    gui_app.App._build_help_tab(app, notebook)
    text = app._help_text.get("1.0", "end")
    notebook.destroy()
    return text


def test_help_tab_names_all_five_directions(tk_root):
    text = _built_help(tk_root)
    for title in FIVE:
        assert title in text, title
    # each FortiGate-target direction has its own section, after the overview
    for title in FIVE[3:]:
        assert text.count(title + "\n") == 1, title
    for heading in ("Input needed", "What is converted", "What is not converted"):
        assert text.count(heading + "\n") == 2, heading
    assert "HA Port (optional) / FTD Username" in text


def test_help_tab_of_a_restricted_build(tk_root, monkeypatch):
    profile = PROFILES["fortigate_to_ftd_no_cleanup"]
    monkeypatch.setattr(gui_app, "SOURCE_PLATFORM_LIST", profile["source_platforms"])
    monkeypatch.setattr(gui_app, "PLATFORM_LIST", profile["target_platforms"])
    text = _built_help(tk_root, cleanup_enabled=False)
    assert "FortiGate → Cisco FTD" in text
    for gone in FIVE[1:] + ["Input needed", "FTD Username", "Cisco ASA:",
                           "Palo Alto:", "Where the FTD JSON file comes from"]:
        assert gone not in text, gone
    assert "HA Port (optional): " in text
