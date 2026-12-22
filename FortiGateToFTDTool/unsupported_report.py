"""Report the parts of a FortiGate configuration this tool does not convert.

The converter reads only addresses, address groups, services, service
groups, policies, static routes and interfaces. Anything else in the parsed
YAML (NAT, VPN, dynamic routing, schedules, UTM profiles, IPv6) is dropped
without a word. :func:`find_unsupported_sections` lists what was dropped so
a caller can tell the person before they trust the converted result.

Key names follow the parsed YAML the converters read: the FortiGate
``config`` path joined with underscores, hyphens kept
(``config vpn ipsec phase1-interface`` -> ``vpn_ipsec_phase1-interface``).
Table sections are lists of ``{NAME: {props}}`` entries; settings sections
(``router_ospf``, ``vpn_ssl_settings``) are a single mapping, reported only
when it configures the feature and not when it holds just the default values
a full export writes.
"""
from typing import Any, Dict, List, Tuple

from common import first_item

# (parsed YAML key, section name as shown to the person, consequence)
_SECTIONS: Tuple[Tuple[str, str, str], ...] = (
    ("firewall_vip", "firewall vip",
     "Virtual IPs (destination NAT / port forwards) are not converted; "
     "inbound services published through them will not be reachable."),
    ("firewall_vipgrp", "firewall vipgrp",
     "Virtual IP groups are not converted; policies that use them lose "
     "their destination NAT."),
    ("firewall_ippool", "firewall ippool",
     "IP pools (source NAT address pools) are not converted; traffic that "
     "used them will not be translated to the pool addresses."),
    ("firewall_central-snat-map", "firewall central-snat-map",
     "Central source NAT rules are not converted; no NAT rules are created "
     "for them."),
    ("vpn_ipsec_phase1-interface", "vpn ipsec phase1-interface",
     "IPsec tunnels (phase 1) are not converted; these site-to-site or "
     "dial-up VPNs will not come up."),
    ("vpn_ipsec_phase2-interface", "vpn ipsec phase2-interface",
     "IPsec phase 2 selectors are not converted; the protected networks of "
     "these tunnels are not carried over."),
    ("vpn_ipsec_phase1", "vpn ipsec phase1",
     "Policy-based IPsec tunnels (phase 1) are not converted; these VPNs "
     "will not come up."),
    ("vpn_ipsec_phase2", "vpn ipsec phase2",
     "Policy-based IPsec phase 2 selectors are not converted; the protected "
     "networks of these tunnels are not carried over."),
    ("vpn_ssl_settings", "vpn ssl settings",
     "SSL VPN settings are not converted; remote-access users will not be "
     "able to connect."),
    ("vpn_ssl_web_portal", "vpn ssl web portal",
     "SSL VPN portals are not converted; remote-access portals and their "
     "tunnel settings are not carried over."),
    ("router_ospf", "router ospf",
     "OSPF is not converted; routes learned or advertised through OSPF "
     "will be missing."),
    ("router_bgp", "router bgp",
     "BGP is not converted; BGP neighbors and the routes exchanged with "
     "them will be missing."),
    ("router_rip", "router rip",
     "RIP is not converted; routes learned or advertised through RIP will "
     "be missing."),
    ("firewall_schedule_onetime", "firewall schedule onetime",
     "One-time schedules are not converted; rules that used them apply at "
     "all times."),
    ("firewall_schedule_recurring", "firewall schedule recurring",
     "Recurring schedules are not converted; rules that used them apply at "
     "all times."),
    ("firewall_schedule_group", "firewall schedule group",
     "Schedule groups are not converted; rules that used them apply at "
     "all times."),
    ("firewall_policy6", "firewall policy6",
     "IPv6 policies are not converted; IPv6 traffic they allowed has no "
     "matching rule."),
    ("firewall_address6", "firewall address6",
     "IPv6 addresses are not converted; no network objects are created "
     "for them."),
    ("firewall_addrgrp6", "firewall addrgrp6",
     "IPv6 address groups are not converted; no network groups are created "
     "for them."),
)

# Sections that are one settings block, not a table of named entries. A full
# export (``show full-configuration``) writes these blocks for every firewall,
# filled with default values, so the block being present says nothing. Each
# maps to the fields that are only set when the feature is really in use;
# the section is reported, as one entry, when any of them is set. Nested
# blocks a full export always writes (``config redistribute``) are left out.
_SETTINGS_SECTIONS: Dict[str, Tuple[str, ...]] = {
    "vpn_ssl_settings": ("source-interface", "authentication-rule"),
    "router_ospf": ("router-id", "area", "network", "ospf-interface",
                    "neighbor", "summary-address"),
    "router_bgp": ("as", "router-id", "neighbor", "neighbor-group",
                   "neighbor-range", "network", "aggregate-address"),
    "router_rip": ("network", "interface", "neighbor"),
}

# What a full export writes for a field nobody set.
_UNSET_VALUES = frozenset({"", "0", "0.0.0.0", "none", "null"})

# Policy fields that attach a UTM (security) profile to a rule.
_UTM_PROFILE_FIELDS: Tuple[str, ...] = (
    "av-profile",
    "webfilter-profile",
    "dnsfilter-profile",
    "emailfilter-profile",
    "spamfilter-profile",
    "dlp-sensor",
    "dlp-profile",
    "file-filter-profile",
    "ips-sensor",
    "application-list",
    "voip-profile",
    "waf-profile",
    "icap-profile",
    "videofilter-profile",
    "ssl-ssh-profile",
    "profile-group",
)

# Policy fields that make an entry of the unified policy table match IPv6.
_IPV6_POLICY_FIELDS: Tuple[str, ...] = ("srcaddr6", "dstaddr6")

_POLICY_NAT = (
    "firewall policy (nat enable)",
    "Policies with source NAT enabled are converted as plain access rules; "
    "no NAT rules are created, so their traffic leaves untranslated.",
)
_POLICY_UTM = (
    "firewall policy (UTM profiles)",
    "Antivirus, web filter, IPS, application control and other security "
    "profiles on policies are not converted; those rules pass traffic "
    "uninspected.",
)
_POLICY_IPV6 = (
    "firewall policy (IPv6)",
    "IPv6 sources and destinations on policies are not converted; the "
    "IPv6 side of those rules is lost.",
)
_POLICY_SCHEDULE = (
    "firewall policy (schedule)",
    "Policies limited to a schedule other than 'always' are converted "
    "without it; those rules apply at all times.",
)


def _normalize_key(key: Any) -> str:
    """Compare keys with hyphens and underscores treated alike."""
    return str(key).strip().lower().replace("-", "_")


def _has_value(value: Any) -> bool:
    """True when a policy field is actually set (not empty or blank)."""
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, dict, set)):
        return any(_has_value(v) for v in value)
    return True


def _is_set(value: Any) -> bool:
    """True when a settings field holds something other than its default."""
    if isinstance(value, (list, tuple, dict, set)):
        return _has_value(value)
    if value is None:
        return False
    return str(value).strip().lower() not in _UNSET_VALUES


def _has_time_limit(value: Any) -> bool:
    """True when a policy's schedule is anything other than ``always``.

    ``always`` is the built-in schedule that never restricts a rule. Every
    other name, including the built-in ``none`` (never active), is a time
    restriction the converted rule loses. A policy with no schedule field
    is not counted.
    """
    if isinstance(value, (list, tuple, set)):
        return any(_has_time_limit(v) for v in value)
    if value is None or isinstance(value, dict):
        return False
    name = str(value).strip().strip("'\"").strip().lower()
    return bool(name) and name != "always"


def _settings_in_use(section: Any, fields: Tuple[str, ...]) -> bool:
    """True when a settings block configures its feature, not just defaults.

    The block is a mapping, or a list of mappings that together make one
    block. It is in use when any of ``fields`` is set, unless the block
    itself is switched off (``status: disable``).
    """
    if isinstance(section, dict):
        parts: List[Any] = [section]
    elif isinstance(section, list):
        parts = section
    else:
        return False
    block: Dict[str, Any] = {}
    for part in parts:
        if isinstance(part, dict):
            block.update({_normalize_key(k): v for k, v in part.items()})
    if str(block.get("status", "")).strip().lower() == "disable":
        return False
    return any(_is_set(block.get(_normalize_key(f))) for f in fields)


def _count_entries(section: Any) -> int:
    """Count the entries of one parsed table section.

    A list is a table: each non-empty item is one entry. A mapping whose
    values are all mappings is a table keyed by name. Any other non-empty
    mapping counts as one. Settings sections (``_SETTINGS_SECTIONS``) are
    not counted here; see :func:`_settings_in_use`.
    """
    if isinstance(section, list):
        return sum(1 for entry in section if entry)
    if isinstance(section, dict):
        if not section:
            return 0
        if all(isinstance(v, dict) for v in section.values()):
            return len(section)
        return 1
    return 0


def _policy_properties(section: Any) -> List[Dict[str, Any]]:
    """Return the normalized property dict of every policy in a section."""
    if isinstance(section, dict):
        entries: List[Any] = [{k: v} for k, v in section.items()]
    elif isinstance(section, list):
        entries = section
    else:
        return []
    result = []
    for entry in entries:
        item = first_item(entry)
        if item is None:
            continue
        result.append({_normalize_key(k): v for k, v in item[1].items()})
    return result


def find_unsupported_sections(fg_config: Any) -> List[Dict[str, Any]]:
    """List the sections of a parsed FortiGate config the tool does not convert.

    Args:
        fg_config: The parsed FortiGate YAML (the dict the converters read).
            Anything that is not a mapping yields an empty report.

    Returns:
        One dict per unsupported section that has at least one entry, in a
        fixed order: ``{"section": str, "count": int, "consequence": str}``.
        An empty list means nothing was found that the tool drops.
    """
    if not isinstance(fg_config, dict):
        return []

    config = {_normalize_key(k): v for k, v in fg_config.items()}
    report: List[Dict[str, Any]] = []

    def add(section: str, count: int, consequence: str) -> None:
        if count > 0:
            report.append(
                {"section": section, "count": count, "consequence": consequence}
            )

    for key, section, consequence in _SECTIONS:
        value = config.get(_normalize_key(key))
        if key in _SETTINGS_SECTIONS:
            count = int(_settings_in_use(value, _SETTINGS_SECTIONS[key]))
        else:
            count = _count_entries(value)
        add(section, count, consequence)

    policies = _policy_properties(config.get("firewall_policy"))
    utm_fields = [_normalize_key(f) for f in _UTM_PROFILE_FIELDS]

    add(_POLICY_NAT[0],
        sum(1 for p in policies
            if str(p.get("nat", "")).strip().lower() == "enable"),
        _POLICY_NAT[1])
    add(_POLICY_UTM[0],
        sum(1 for p in policies if any(_has_value(p.get(f)) for f in utm_fields)),
        _POLICY_UTM[1])
    add(_POLICY_IPV6[0],
        sum(1 for p in policies
            if any(_has_value(p.get(f)) for f in _IPV6_POLICY_FIELDS)),
        _POLICY_IPV6[1])
    add(_POLICY_SCHEDULE[0],
        sum(1 for p in policies if _has_time_limit(p.get("schedule"))),
        _POLICY_SCHEDULE[1])

    return report
