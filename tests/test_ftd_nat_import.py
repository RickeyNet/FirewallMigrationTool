"""NAT rule import step of the FTD importer (mocked session, no device)."""
import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT / "FortiGateToFTDTool"))

import ftd_api_importer as imp  # noqa: E402

BASE = "https://ftd.example/api/fdm/latest"
OBJECT_RULES = f"{BASE}/policy/objectnatpolicies/obj-cont/objectnatrules"
MANUAL_RULES = f"{BASE}/policy/manualnatpolicies/after-cont/manualnatrules"

# The static VIP example of docs/design/nat-conversion.md, section 5.3.
STATIC_RULE: Dict[str, Any] = {
    "name": "web-vip",
    "description": "FortiGate VIP web-vip",
    "sourceInterface": {"name": "dmz", "type": "physicalinterface"},
    "destinationInterface": {"name": "outside", "type": "physicalinterface"},
    "natType": "STATIC",
    "originalNetwork": {"name": "web-vip_real", "type": "networkobject"},
    "translatedNetwork": {"name": "web-vip_ext", "type": "networkobject"},
    "interfaceInTranslatedNetwork": False,
    "netToNet": False, "interfaceIPv6": False, "noProxyArp": False,
    "dns": False, "routeLookup": False,
    "enabled": True,
    "type": "objectnatrule",
}

MANUAL_RULE: Dict[str, Any] = {
    "name": "NAT_5_lan-out",
    "sourceInterface": {"name": "dmz", "type": "physicalinterface"},
    "destinationInterface": {"name": "outside", "type": "physicalinterface"},
    "natType": "DYNAMIC",
    "originalSource": {"name": "LAN_GROUP", "type": "networkobjectgroup"},
    "interfaceInTranslatedSource": True,
    "enabled": True,
    "type": "manualnatrule",
}

INTERFACES = [
    {"id": "if-dmz", "version": "v1", "name": "dmz", "hardwareName": "Ethernet1/2", "type": "physicalinterface"},
    {"id": "if-out", "version": "v2", "name": "outside", "hardwareName": "Ethernet1/1", "type": "physicalinterface"},
]
NETWORKS = [
    {"id": "net-real", "version": "v3", "name": "web-vip_real", "type": "networkobject", "subType": "HOST"},
    {"id": "net-ext", "version": "v4", "name": "web-vip_ext", "type": "networkobject", "subType": "HOST"},
]


class _Response:
    def __init__(self, status_code: int, body: Any) -> None:
        self.status_code = status_code
        self._body = body
        self.text = json.dumps(body)

    def json(self) -> Any:
        return self._body


def _page(items: List[Dict[str, Any]]) -> _Response:
    return _Response(200, {"items": items, "paging": {"count": len(items)}})


class _Session:
    """Stands in for requests.Session: a small FDM with two NAT containers."""

    def __init__(self) -> None:
        self.hooks: Dict[str, List[Any]] = {"response": []}
        self.posts: List[Dict[str, Any]] = []
        self.puts: List[Dict[str, Any]] = []
        self.existing_rules: Dict[str, List[Dict[str, Any]]] = {OBJECT_RULES: [], MANUAL_RULES: []}
        self.lists: Dict[str, List[Dict[str, Any]]] = {
            f"{BASE}/devices/default/interfaces": INTERFACES,
            f"{BASE}/devices/default/etherchannelinterfaces": [],
            f"{BASE}/devices/default/bridgegroupinterfaces": [],
            f"{BASE}/object/networks": NETWORKS,
            f"{BASE}/object/networkgroups": [
                {"id": "grp-lan", "version": "v5", "name": "LAN_GROUP", "type": "networkobjectgroup"},
            ],
            f"{BASE}/policy/objectnatpolicies": [
                {"id": "obj-cont", "name": "NGFW-Object-NAT-Policy"},
            ],
            f"{BASE}/policy/manualnatpolicies": [
                {"id": "before-cont", "name": "NGFW-Before-Auto-NAT-Policy"},
                {"id": "after-cont", "name": "NGFW-After-Auto-NAT-Policy"},
            ],
        }

    def get(self, url: str, params: Optional[Dict[str, Any]] = None, timeout: int = 0) -> _Response:
        if url in self.existing_rules:
            return _page(self.existing_rules[url])
        if url in self.lists:
            items = self.lists[url]
            if (params or {}).get("offset"):
                items = []
            return _page(items)
        return _Response(404, {})

    def post(self, url: str, json: Any = None, timeout: int = 0) -> _Response:
        self.posts.append({"url": url, "json": json})
        rules = self.existing_rules.get(url)
        if rules is None:
            return _Response(404, {})
        if any(r["name"] == json["name"] for r in rules):
            return _Response(422, {"error": {"messages": [
                {"description": f"An object with the name {json['name']} already exists"}]}})
        created = dict(json, id=f"rule-{len(rules) + 1}", version="rv1")
        rules.append(created)
        return _Response(200, created)

    def put(self, url: str, json: Any = None, timeout: int = 0) -> _Response:
        self.puts.append({"url": url, "json": json})
        return _Response(200, json)


@pytest.fixture(autouse=True)
def _quiet_and_fast(monkeypatch: Any) -> Iterator[None]:
    imp.set_verbosity(imp.NORMAL)
    monkeypatch.setattr(imp.time, "sleep", lambda _s: None)
    yield
    imp.set_verbosity(imp.NORMAL)


def _client(update_existing: bool = True) -> Any:
    client = imp.FTDAPIClient("ftd.example", "admin", "pw", update_existing=update_existing)
    client.base_url = BASE
    client.session = _Session()
    return client


def _write(tmp_path: Path, name: str, rules: List[Dict[str, Any]]) -> str:
    path = tmp_path / name
    path.write_text(json.dumps(rules), encoding="utf-8")
    return str(path)


def _nat_stats(client: Any) -> Dict[str, int]:
    return {k[len("nat_rules_"):]: v for k, v in client.stats.items() if k.startswith("nat_rules_")}


# ---------------------------------------------------------------------------
# One static NAT rule: endpoint and payload
# ---------------------------------------------------------------------------
def test_static_rule_is_posted_to_the_object_nat_container_with_resolved_references(tmp_path: Path) -> None:
    client = _client()
    filename = _write(tmp_path, "cfg_object_nat_rules.json", [STATIC_RULE])

    assert imp.import_object_nat_rules(client, filename) is True

    assert [p["url"] for p in client.session.posts] == [OBJECT_RULES]
    payload = client.session.posts[0]["json"]
    # References gain id and version; the converter wrote name and type only.
    assert payload["sourceInterface"] == {
        "id": "if-dmz", "version": "v1", "name": "dmz",
        "hardwareName": "Ethernet1/2", "type": "physicalinterface",
    }
    assert payload["destinationInterface"]["id"] == "if-out"
    assert payload["originalNetwork"] == {
        "id": "net-real", "version": "v3", "name": "web-vip_real", "type": "networkobject",
    }
    assert payload["translatedNetwork"] == {
        "id": "net-ext", "version": "v4", "name": "web-vip_ext", "type": "networkobject",
    }
    # Everything that is not a reference goes through unchanged.
    references = ("sourceInterface", "destinationInterface", "originalNetwork", "translatedNetwork")
    assert {k: v for k, v in payload.items() if k not in references} == {
        k: v for k, v in STATIC_RULE.items() if k not in references
    }
    # The file's own dict is not modified.
    assert STATIC_RULE["originalNetwork"] == {"name": "web-vip_real", "type": "networkobject"}
    assert _nat_stats(client) == {"created": 1, "updated": 0, "failed": 0, "skipped": 0}
    assert client.failed_items == []


def test_manual_rule_goes_to_the_after_auto_container(tmp_path: Path) -> None:
    client = _client()
    filename = _write(tmp_path, "cfg_manual_nat_rules.json", [MANUAL_RULE])

    assert imp.import_manual_nat_rules(client, filename) is True

    assert [p["url"] for p in client.session.posts] == [MANUAL_RULES]
    assert client.session.posts[0]["json"]["originalSource"] == {
        "id": "grp-lan", "version": "v5", "name": "LAN_GROUP", "type": "networkobjectgroup",
    }


def _manual_container(client: Any, containers: List[Dict[str, Any]]) -> Any:
    client.session.lists[f"{BASE}/policy/manualnatpolicies"] = containers
    return client.get_nat_container_id("manual")


def test_after_auto_container_is_found_by_name_whatever_the_order(capsys: Any) -> None:
    client = _client()
    imp.set_verbosity(imp.QUIET)

    assert _manual_container(client, [
        {"id": "after-cont", "name": "NGFW-After-Auto-NAT-Policy"},
        {"id": "before-cont", "name": "NGFW-Before-Auto-NAT-Policy"},
    ]) == (True, "after-cont")
    # A choice made by name is not a guess: no warning.
    assert "Warning" not in capsys.readouterr().out


def test_container_used_is_named_in_verbose_output(capsys: Any) -> None:
    client = _client()
    imp.set_verbosity(imp.VERBOSE)

    assert client.get_nat_container_id("manual") == (True, "after-cont")
    assert "source NAT rules: NGFW-After-Auto-NAT-Policy" in capsys.readouterr().out


def test_guessed_container_is_reported_even_in_quiet_mode(capsys: Any) -> None:
    client = _client()
    imp.set_verbosity(imp.QUIET)

    # No name says "after": the one not named "before" is used, wherever it is listed.
    assert _manual_container(client, [
        {"id": "late-cont", "name": "Section-2"},
        {"id": "before-cont", "name": "NGFW-Before-Auto-NAT-Policy"},
    ]) == (True, "late-cont")
    out = capsys.readouterr().out
    assert "Warning" in out
    assert "found: Section-2, NGFW-Before-Auto-NAT-Policy" in out
    assert 'Source NAT rules go to "Section-2"' in out

    # The choice is cached: no second listing, no second warning.
    assert client.get_nat_container_id("manual") == (True, "late-cont")
    assert capsys.readouterr().out == ""


def test_unnamed_containers_fall_back_to_the_last_listed(capsys: Any) -> None:
    client = _client()

    assert _manual_container(client, [{"id": "c1"}, {"id": "c2"}]) == (True, "c2")
    out = capsys.readouterr().out
    assert "found: c1, c2" in out
    assert 'Source NAT rules go to "c2"' in out


def test_single_file_import_picks_the_container_from_each_rules_type(tmp_path: Path) -> None:
    client = _client()
    filename = _write(tmp_path, "mixed.json", [STATIC_RULE, MANUAL_RULE])

    assert imp.import_nat_rules(client, filename) is True

    assert [p["url"] for p in client.session.posts] == [OBJECT_RULES, MANUAL_RULES]


def test_unresolved_reference_fails_that_rule_only(tmp_path: Path) -> None:
    client = _client()
    broken = dict(STATIC_RULE, name="lost-vip", originalNetwork={"name": "missing_real", "type": "networkobject"})
    filename = _write(tmp_path, "cfg_object_nat_rules.json", [broken, STATIC_RULE])

    assert imp.import_object_nat_rules(client, filename) is False

    assert [p["json"]["name"] for p in client.session.posts] == ["web-vip"]
    assert _nat_stats(client) == {"created": 1, "updated": 0, "failed": 1, "skipped": 0}
    assert client.failed_items[0]["object_type"] == "NAT Rule"
    assert "missing_real" in client.failed_items[0]["error"]


# ---------------------------------------------------------------------------
# Subinterface referenced by logical name only (no hardwareName)
# ---------------------------------------------------------------------------
PHYSICAL_SUBS = f"{BASE}/devices/default/interfaces/if-dmz/subinterfaces"
CHANNEL_SUBS = f"{BASE}/devices/default/etherchannelinterfaces/ec-1/subinterfaces"
SUB_PHYSICAL = {"id": "sub-10", "version": "v8", "name": "dmz_vlan10",
                "hardwareName": "Ethernet1/2.10", "type": "subinterface"}
SUB_CHANNEL = {"id": "sub-108", "version": "v9", "name": "users_vlan108",
               "hardwareName": "Port-channel1.108", "type": "subinterface"}


def _with_subinterfaces(client: Any) -> None:
    lists = client.session.lists
    lists[f"{BASE}/devices/default/etherchannelinterfaces"] = [
        {"id": "ec-1", "version": "v7", "name": "uplink", "hardwareName": "Port-channel1",
         "type": "etherchannelinterface"},
    ]
    lists[PHYSICAL_SUBS] = [SUB_PHYSICAL]
    lists[f"{BASE}/devices/default/interfaces/if-out/subinterfaces"] = []
    lists[CHANNEL_SUBS] = [SUB_CHANNEL]


def test_subinterface_named_without_hardware_name_is_resolved(tmp_path: Path) -> None:
    client = _client()
    _with_subinterfaces(client)
    rule = dict(
        STATIC_RULE,
        sourceInterface={"name": "dmz_vlan10", "type": "subinterface"},
        destinationInterface={"name": "users_vlan108", "type": "subinterface"},
    )
    filename = _write(tmp_path, "cfg_object_nat_rules.json", [rule])

    assert imp.import_object_nat_rules(client, filename) is True

    payload = client.session.posts[0]["json"]
    assert payload["sourceInterface"] == {
        "version": "v8", "name": "dmz_vlan10", "id": "sub-10",
        "hardwareName": "Ethernet1/2.10", "type": "subinterface",
    }
    assert payload["destinationInterface"] == {
        "version": "v9", "name": "users_vlan108", "id": "sub-108",
        "hardwareName": "Port-channel1.108", "type": "subinterface",
    }
    assert _nat_stats(client) == {"created": 1, "updated": 0, "failed": 0, "skipped": 0}


def test_unknown_interface_name_still_fails_that_rule_only(tmp_path: Path) -> None:
    client = _client()
    _with_subinterfaces(client)
    lost = dict(STATIC_RULE, name="lost-if", sourceInterface={"name": "no_such_vlan", "type": "subinterface"})
    filename = _write(tmp_path, "cfg_object_nat_rules.json", [lost, STATIC_RULE])

    assert imp.import_object_nat_rules(client, filename) is False

    assert [p["json"]["name"] for p in client.session.posts] == ["web-vip"]
    assert "no_such_vlan" in client.failed_items[0]["error"]


def test_subinterface_lists_are_fetched_once_per_run() -> None:
    client = _client()
    _with_subinterfaces(client)
    seen: List[str] = []
    original_get = client.session.get

    def counting_get(url: str, params: Any = None, timeout: int = 0) -> Any:
        seen.append(url)
        return original_get(url, params=params, timeout=timeout)

    client.session.get = counting_get

    for _ in range(3):
        assert client.get_interface_by_name("dmz_vlan10")[0] is True
        assert client.get_interface_by_name("no_such_vlan")[0] is False

    assert seen.count(PHYSICAL_SUBS) == 1
    assert seen.count(CHANNEL_SUBS) == 1


def test_unreadable_subinterface_list_is_retried_on_the_next_lookup() -> None:
    client = _client()
    _with_subinterfaces(client)
    del client.session.lists[CHANNEL_SUBS]          # answers 404 for now

    assert client.get_interface_by_name("users_vlan108")[0] is False
    assert client.get_interface_by_name("dmz_vlan10")[0] is True

    client.session.lists[CHANNEL_SUBS] = [SUB_CHANNEL]
    found, intf = client.get_interface_by_name("users_vlan108")
    assert found is True and intf["id"] == "sub-108"


# ---------------------------------------------------------------------------
# Duplicates (a second run, or a run restarted partway)
# ---------------------------------------------------------------------------
def test_second_run_skips_the_identical_rule_instead_of_failing(tmp_path: Path) -> None:
    client = _client()
    filename = _write(tmp_path, "cfg_object_nat_rules.json", [STATIC_RULE])
    assert imp.import_object_nat_rules(client, filename) is True

    assert imp.import_object_nat_rules(client, filename) is True

    assert len(client.session.existing_rules[OBJECT_RULES]) == 1
    assert client.session.puts == []
    assert _nat_stats(client) == {"created": 1, "updated": 0, "failed": 0, "skipped": 1}


def test_duplicate_with_a_changed_field_is_updated_in_place(tmp_path: Path) -> None:
    client = _client()
    client.session.existing_rules[OBJECT_RULES].append(
        dict(STATIC_RULE, id="rule-old", version="rv0", description="old text"))
    filename = _write(tmp_path, "cfg_object_nat_rules.json", [STATIC_RULE])

    assert imp.import_object_nat_rules(client, filename) is True

    assert [p["url"] for p in client.session.puts] == [f"{OBJECT_RULES}/rule-old"]
    put = client.session.puts[0]["json"]
    assert (put["id"], put["version"], put["description"]) == ("rule-old", "rv0", "FortiGate VIP web-vip")
    assert _nat_stats(client) == {"created": 0, "updated": 1, "failed": 0, "skipped": 0}


def test_duplicate_is_skipped_with_skip_existing(tmp_path: Path) -> None:
    client = _client(update_existing=False)
    client.session.existing_rules[OBJECT_RULES].append(
        dict(STATIC_RULE, id="rule-old", version="rv0", description="old text"))
    filename = _write(tmp_path, "cfg_object_nat_rules.json", [STATIC_RULE])

    assert imp.import_object_nat_rules(client, filename) is True

    assert client.session.puts == []
    assert _nat_stats(client) == {"created": 0, "updated": 0, "failed": 0, "skipped": 1}


# ---------------------------------------------------------------------------
# Missing file (output converted before NAT conversion existed)
# ---------------------------------------------------------------------------
def test_missing_file_is_skipped_without_any_request(tmp_path: Path, capsys: Any) -> None:
    client = _client()
    missing = str(tmp_path / "old_object_nat_rules.json")

    assert imp.import_object_nat_rules(client, missing, skip_missing=True) is True
    assert imp.import_manual_nat_rules(client, missing, skip_missing=True) is True

    assert client.session.posts == []
    assert sum(_nat_stats(client).values()) == 0
    out = capsys.readouterr().out
    assert "Skipped: file not found" in out
    assert "FAIL" not in out


def test_missing_file_fails_when_nat_rules_were_asked_for(tmp_path: Path, capsys: Any) -> None:
    client = _client()

    assert imp.import_object_nat_rules(client, str(tmp_path / "nope.json")) is False

    assert "FAIL File not found" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# main(): step order, step list, flag and --json-report
# ---------------------------------------------------------------------------
def _run_main(monkeypatch: Any, tmp_path: Path, extra: List[str]) -> Dict[str, Any]:
    client = _client()
    monkeypatch.setattr(imp, "FTDAPIClient", lambda **_kw: client)
    monkeypatch.setattr(client, "authenticate", lambda: True)
    monkeypatch.setattr(client, "populate_physical_interface_cache", lambda: None)
    for name in ("import_physical_interfaces", "import_subinterfaces", "import_etherchannels",
                 "import_bridge_groups", "import_security_zones", "import_address_objects",
                 "import_address_groups", "import_service_objects", "import_service_groups",
                 "import_static_routes", "import_access_rules"):
        monkeypatch.setattr(imp, name, lambda *_a, **_kw: True)
    report = tmp_path / "report.json"
    code = imp.main(["--host", "ftd.example", "-u", "admin", "-p", "pw",
                     "--base", str(tmp_path / "cfg"), "--json-report", str(report)] + extra)
    data = json.loads(report.read_text(encoding="utf-8"))
    data["returned"] = code
    data["client"] = client
    return data


def test_full_import_runs_nat_between_routes_and_access_rules(monkeypatch: Any, tmp_path: Path, capsys: Any) -> None:
    _write(tmp_path, "cfg_object_nat_rules.json", [STATIC_RULE])
    _write(tmp_path, "cfg_manual_nat_rules.json", [MANUAL_RULE])

    report = _run_main(monkeypatch, tmp_path, [])

    labels = [p["label"] for p in report["phase_timings"]]
    assert labels[-4:] == ["Static Routes", "Object NAT Rules", "Manual NAT Rules", "Access Rules"]
    assert report["mode"] == "full"
    assert report["stats"]["nat_rules_created"] == 2
    assert (report["returned"], report["outcome"]) == (0, "SUCCESS")
    out = capsys.readouterr().out
    assert "  11. Static Routes\n  12. Object NAT Rules\n  13. Manual NAT Rules\n  14. Access Rules\n" in out
    assert "NAT Rules:\n  Created: 2\n" in out


def test_full_import_of_a_folder_without_nat_files_still_succeeds(monkeypatch: Any, tmp_path: Path) -> None:
    report = _run_main(monkeypatch, tmp_path, [])

    nat = [p for p in report["phase_timings"] if "NAT" in p["label"]]
    assert [(p["label"], p["status"], p["ok_count"]) for p in nat] == [
        ("Object NAT Rules", "OK", 0), ("Manual NAT Rules", "OK", 0),
    ]
    assert report["phase_failures"] == []
    assert (report["returned"], report["outcome"]) == (0, "SUCCESS")
    assert report["client"].session.posts == []


def test_only_nat_rules_runs_just_the_two_nat_steps(monkeypatch: Any, tmp_path: Path) -> None:
    _write(tmp_path, "cfg_object_nat_rules.json", [STATIC_RULE])
    _write(tmp_path, "cfg_manual_nat_rules.json", [])

    report = _run_main(monkeypatch, tmp_path, ["--only-nat-rules"])

    assert [p["label"] for p in report["phase_timings"]] == ["Object NAT Rules", "Manual NAT Rules"]
    assert report["mode"] == "selective"
    assert report["stats"]["nat_rules_created"] == 1
    assert report["returned"] == 0


def test_only_nat_rules_on_a_missing_file_fails(monkeypatch: Any, tmp_path: Path) -> None:
    report = _run_main(monkeypatch, tmp_path, ["--only-nat-rules"])

    assert report["phase_failures"] == ["Object NAT Rules", "Manual NAT Rules"]
    assert report["returned"] != 0
