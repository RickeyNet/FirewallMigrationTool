"""Tests for the report of FortiGate sections the tool does not convert."""
import json
from pathlib import Path

import yaml

from unsupported_report import find_unsupported_sections

ROOT = Path(__file__).resolve().parents[1]

# Written as YAML, in the shape the converter loads: section keys are the
# FortiGate config path joined with underscores, hyphens kept.
FULL_CONFIG_YAML = """
firewall_address:
  - web1: {subnet: [10.0.0.10, 255.255.255.255]}
firewall_vip:
  - vip_web: {extip: 203.0.113.10, mappedip: 10.0.0.10}
  - vip_mail: {extip: 203.0.113.11, mappedip: 10.0.0.11}
firewall_vipgrp:
  - vips: {member: [vip_web, vip_mail]}
firewall_ippool:
  - pool1: {startip: 203.0.113.20, endip: 203.0.113.30}
firewall_central-snat-map:
  - 1: {srcintf: lan, dstintf: wan, nat-ippool: pool1}
vpn_ipsec_phase1-interface:
  - to_branch: {interface: wan1, remote-gw: 198.51.100.1}
  - to_dc: {interface: wan1, remote-gw: 198.51.100.2}
vpn_ipsec_phase2-interface:
  - to_branch_p2: {phase1name: to_branch}
  - to_dc_p2a: {phase1name: to_dc}
  - to_dc_p2b: {phase1name: to_dc}
vpn_ipsec_phase1:
  - legacy: {interface: wan1, remote-gw: 198.51.100.3}
vpn_ipsec_phase2:
  - legacy_p2: {phase1name: legacy}
vpn_ssl_settings:
  servercert: Fortinet_Factory
  port: 10443
  source-interface: [wan1]
vpn_ssl_web_portal:
  - full-access: {tunnel-mode: enable}
router_static:
  - 1: {gateway: 203.0.113.1, device: wan1}
router_ospf:
  router-id: 1.1.1.1
  area:
    - 0.0.0.0: {}
router_bgp:
  as: 65001
  neighbor:
    - 198.51.100.9: {remote-as: 65002}
router_rip:
  network:
    - 1: {prefix: [10.0.0.0, 255.0.0.0]}
firewall_schedule_onetime:
  - maintenance: {start: "00:00 2026/01/01", end: "06:00 2026/01/01"}
firewall_schedule_recurring:
  - workhours: {start: "08:00", end: "17:00", day: monday tuesday}
  - weekend: {day: saturday sunday}
firewall_schedule_group:
  - all_hours: {member: [workhours, weekend]}
firewall_policy6:
  - 1: {srcintf: lan, dstintf: wan, action: accept}
firewall_address6:
  - v6net: {ip6: "2001:db8::/32"}
  - v6host: {ip6: "2001:db8::1/128"}
firewall_addrgrp6:
  - v6grp: {member: [v6net, v6host]}
firewall_policy:
  - 1:
      name: outbound
      srcintf: lan
      dstintf: wan
      srcaddr: all
      dstaddr: all
      service: ALL
      action: accept
      nat: enable
      av-profile: default
      ips-sensor: default
  - 2:
      name: inbound_web
      srcintf: wan
      dstintf: lan
      srcaddr: all
      dstaddr: vip_web
      service: HTTPS
      action: accept
      nat: disable
      profile-group: strict
      schedule: workhours
  - 3:
      name: dual_stack
      srcintf: lan
      dstintf: wan
      srcaddr: all
      dstaddr: all
      srcaddr6: all
      dstaddr6: v6net
      service: ALL
      action: accept
      nat: enable
      schedule: all_hours
  - 4:
      name: plain
      srcintf: lan
      dstintf: dmz
      srcaddr: all
      dstaddr: all
      service: ALL
      action: accept
      av-profile: ""
      schedule: always
"""

EXPECTED_COUNTS = {
    "firewall vip": 2,
    "firewall vipgrp": 1,
    "firewall ippool": 1,
    "firewall central-snat-map": 1,
    "vpn ipsec phase1-interface": 2,
    "vpn ipsec phase2-interface": 3,
    "vpn ipsec phase1": 1,
    "vpn ipsec phase2": 1,
    "vpn ssl settings": 1,
    "vpn ssl web portal": 1,
    "router ospf": 1,
    "router bgp": 1,
    "router rip": 1,
    "firewall schedule onetime": 1,
    "firewall schedule recurring": 2,
    "firewall schedule group": 1,
    "firewall policy6": 1,
    "firewall address6": 2,
    "firewall addrgrp6": 1,
    "firewall policy (nat enable)": 2,
    "firewall policy (UTM profiles)": 2,
    "firewall policy (IPv6)": 1,
    "firewall policy (schedule)": 2,
}


def _counts(report):
    return {row["section"]: row["count"] for row in report}


def test_config_with_every_section_reports_each_with_its_count():
    report = find_unsupported_sections(yaml.safe_load(FULL_CONFIG_YAML))
    assert _counts(report) == EXPECTED_COUNTS
    assert len(report) == len(EXPECTED_COUNTS)  # no section listed twice


def test_every_row_has_a_one_line_consequence():
    report = find_unsupported_sections(yaml.safe_load(FULL_CONFIG_YAML))
    for row in report:
        assert set(row) == {"section", "count", "consequence"}
        assert isinstance(row["count"], int) and row["count"] > 0
        text = row["consequence"]
        assert text.strip() == text and len(text) > 20
        assert "\n" not in text


def test_consequences_use_no_target_specific_wording():
    """The report is shown for every target firewall, so no sentence may use
    one vendor's terms (Cisco FTD calls addresses "network objects")."""
    report = find_unsupported_sections(yaml.safe_load(FULL_CONFIG_YAML))
    assert len(report) == len(EXPECTED_COUNTS)
    for row in report:
        text = row["consequence"].lower()
        for term in ("network object", "network group", "ftd", "cisco",
                     "pan-os", "palo alto"):
            assert term not in text, (row["section"], term)


def test_empty_config_reports_nothing():
    assert find_unsupported_sections({}) == []


def test_missing_or_non_mapping_config_reports_nothing():
    assert find_unsupported_sections(None) == []
    assert find_unsupported_sections([]) == []
    assert find_unsupported_sections("firewall_vip") == []


def test_config_with_only_converted_sections_reports_nothing():
    config = {
        "firewall_address": [{"web1": {"subnet": ["10.0.0.10", "255.255.255.255"]}}],
        "firewall_service_custom": [{"HTTPS": {"tcp-portrange": 443}}],
        "router_static": [{1: {"gateway": "203.0.113.1", "device": "wan1"}}],
        "system_interface": [{"port1": {"ip": ["10.0.0.1", "255.255.255.0"]}}],
        "firewall_policy": [
            {1: {"name": "plain", "action": "accept", "nat": "disable",
                 "schedule": "always"}},
        ],
    }
    assert find_unsupported_sections(config) == []


def test_empty_and_malformed_sections_are_not_counted():
    config = {
        "firewall_vip": [],
        "firewall_ippool": None,
        "router_ospf": {},
        "router_bgp": "enable",
        "vpn_ipsec_phase1-interface": [None, {}, {"t1": {"remote-gw": "1.2.3.4"}}],
        "firewall_policy": [None, {}, {5: "broken"}, {6: {"nat": "enable"}}],
    }
    assert _counts(find_unsupported_sections(config)) == {
        "vpn ipsec phase1-interface": 1,
        "firewall policy (nat enable)": 1,
    }


def test_underscore_spelling_of_hyphenated_keys_is_recognized():
    config = {
        "vpn_ipsec_phase1_interface": [{"t1": {"remote-gw": "1.2.3.4"}}],
        "firewall_policy": [{1: {"av_profile": "default", "NAT": "Enable"}}],
    }
    assert _counts(find_unsupported_sections(config)) == {
        "vpn ipsec phase1-interface": 1,
        "firewall policy (nat enable)": 1,
        "firewall policy (UTM profiles)": 1,
    }


def test_policies_with_a_schedule_other_than_always_are_counted():
    config = {
        "firewall_policy": [
            {1: {"schedule": "always"}},
            {2: {"schedule": '"Always"'}},
            {3: {"name": "no schedule field"}},
            {4: {"schedule": ""}},
            {5: {"schedule": None}},
            {6: {"schedule": "workhours"}},
            {7: {"Schedule": '"lunch break"'}},
            {8: {"schedule": "none"}},
            {9: {"schedule": ["after_hours"]}},
        ],
    }
    report = find_unsupported_sections(config)
    assert _counts(report) == {"firewall policy (schedule)": 4}
    assert "apply at all times" in report[0]["consequence"]


def test_scheduled_policies_are_counted_without_the_schedule_tables():
    # A policy can name a schedule whose table was not exported.
    config = {"firewall_policy": {10: {"schedule": "workhours"}}}
    assert _counts(find_unsupported_sections(config)) == {
        "firewall policy (schedule)": 1,
    }


def test_name_keyed_table_counts_each_name():
    config = {"firewall_vip": {"a": {"extip": "1.1.1.1"}, "b": {"extip": "2.2.2.2"}}}
    assert _counts(find_unsupported_sections(config)) == {"firewall vip": 2}


def test_settings_block_of_only_nested_blocks_counts_as_one():
    config = yaml.safe_load("""
router_ospf:
  area:
    - 0.0.0.0: {}
  ospf-interface:
    - wan: {interface: wan1}
  network:
    - 1: {prefix: [10.0.0.0, 255.255.255.0]}
router_bgp:
  neighbor: {192.0.2.1: {remote-as: 65002}}
  network: {1: {prefix: [10.0.0.0, 255.255.255.0]}}
router_rip:
  - network: {1: {prefix: [10.0.0.0, 255.255.255.0]}}
  - interface: {wan1: {receive-version: 2}}
vpn_ssl_settings:
  authentication-rule: {1: {groups: [vpn-users]}}
  tunnel-ip-pools: {pool1: {}}
""")
    assert _counts(find_unsupported_sections(config)) == {
        "vpn ssl settings": 1,
        "router ospf": 1,
        "router bgp": 1,
        "router rip": 1,
    }


# What ``show full-configuration`` writes for features nobody configured.
DEFAULTS_ONLY_YAML = """
vpn_ssl_settings:
  status: enable
  reqclientcert: disable
  servercert: Fortinet_Factory
  port: 10443
  idle-timeout: 300
  tunnel-ip-pools: [SSLVPN_TUNNEL_ADDR1]
  source-interface: ''
router_ospf:
  abr-type: standard
  router-id: 0.0.0.0
  default-metric: 10
  distance: 110
  area: []
  redistribute:
    - connected: {status: disable, metric: 0}
    - static: {status: disable, metric: 0}
router_bgp:
  as: 0
  router-id: 0.0.0.0
  keepalive-timer: 60
  holdtime-timer: 180
  neighbor: []
  redistribute:
    - connected: {status: disable}
router_rip:
  default-metric: 1
  version: 2
  redistribute:
    - connected: {status: disable}
"""


def test_settings_sections_with_only_default_values_are_not_reported():
    assert find_unsupported_sections(yaml.safe_load(DEFAULTS_ONLY_YAML)) == []


def test_each_settings_section_is_reported_once_a_feature_field_is_set():
    cases = {
        "vpn ssl settings": ("vpn_ssl_settings", {"source-interface": "wan1"}),
        "router ospf": ("router_ospf", {"area": [{"0.0.0.0": {}}]}),
        "router bgp": ("router_bgp", {"as": 65001}),
        "router rip": ("router_rip", {"network": [{1: {"prefix": "10.0.0.0/8"}}]}),
    }
    for section, (key, extra) in cases.items():
        config = yaml.safe_load(DEFAULTS_ONLY_YAML)
        config[key].update(extra)
        assert _counts(find_unsupported_sections(config)) == {section: 1}, section


def test_router_id_or_string_as_number_alone_counts_as_in_use():
    config = {"router_ospf": {"router_id": "1.1.1.1"}, "router_bgp": {"as": "65001"}}
    assert _counts(find_unsupported_sections(config)) == {
        "router ospf": 1, "router bgp": 1}


def test_switched_off_ssl_vpn_is_not_reported():
    config = {"vpn_ssl_settings": {"status": "disable", "source-interface": "wan1",
                                   "authentication-rule": [{1: {"groups": "g"}}]}}
    assert find_unsupported_sections(config) == []


def test_report_does_not_change_the_config():
    config = yaml.safe_load(FULL_CONFIG_YAML)
    before = json.dumps(config, sort_keys=True, default=str)
    find_unsupported_sections(config)
    assert json.dumps(config, sort_keys=True, default=str) == before


def test_build_profiles_bundle_the_module_wherever_the_converter_is():
    profiles = json.loads((ROOT / "build_profiles.json").read_text(encoding="utf-8"))
    with_converter = [
        name for name, profile in profiles.items()
        if "fortigate_converter" in profile.get("hidden_imports", [])
    ]
    assert with_converter, "expected at least one profile with fortigate_converter"
    for name in with_converter:
        assert "unsupported_report" in profiles[name]["hidden_imports"], name
