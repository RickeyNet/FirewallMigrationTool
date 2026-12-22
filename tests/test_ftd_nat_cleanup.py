"""NAT in the FTD cleanup and in --validate-only (docs/design/nat-conversion.md, 9.1 and 9.2)."""
import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

import pytest
import requests
from requests.adapters import BaseAdapter

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "FortiGateToFTDTool"))

import concurrency_utils  # noqa: E402
import ftd_api_base  # noqa: E402
import ftd_api_cleanup as cln  # noqa: E402

BASE = "https://fw/api/fdm/latest"


@pytest.fixture(autouse=True)
def _reset_verbosity() -> Iterator[None]:
    cln.set_verbosity(cln.NORMAL)
    yield
    cln.set_verbosity(cln.NORMAL)


class _FakeFirewall(BaseAdapter):
    """Serves the lists in `lists` (path -> items, or an HTTP error code) and records every call."""

    def __init__(self, lists: Dict[str, Any], refuse: Optional[List[str]] = None) -> None:
        super().__init__()
        self.lists = lists
        self.refuse = refuse or []
        self.calls: List[str] = []

    def send(self, request: Any, **_kwargs: Any) -> requests.Response:
        response = requests.Response()
        response.request = request
        response.url = request.url
        path = request.url[len(BASE):].split("?")[0]
        self.calls.append(f"{request.method} {path}")
        body: Dict[str, Any] = {}
        if request.method == "GET":
            items = self.lists.get(path, [])
            if isinstance(items, int):
                response.status_code = items
            else:
                response.status_code = 200
                body = {"items": items if "offset=0" in request.url else []}
        elif request.method == "DELETE" and path.rsplit("/", 1)[1] in self.refuse:
            response.status_code = 400
            body = {"error": {"messages": [{"description": "in use"}]}}
        elif request.method == "DELETE":
            response.status_code = 204
        else:
            response.status_code = 405
        response._content = json.dumps(body).encode()
        return response

    def close(self) -> None:
        pass


OBJ = "/policy/objectnatpolicies"
MAN = "/policy/manualnatpolicies"
DEVICE = {
    OBJ: [{"id": "oc", "name": "NGFW-Object-NAT-Policy"}],
    f"{OBJ}/oc/objectnatrules": [{"id": "o1", "name": "vip_web"}],
    MAN: [{"id": "before", "name": "NGFW-Before-Auto-NAT-Policy"},
          {"id": "after", "name": "NGFW-After-Auto-NAT-Policy"}],
    f"{MAN}/before/manualnatrules": [{"id": "m1", "name": "InsideOutsideNatRule"}],
    f"{MAN}/after/manualnatrules": [{"id": "m2", "name": "snat_1"}, {"id": "m3", "name": "snat_2"}],
    "/policy/accesspolicies/default/accessrules": [{"id": "a1", "name": "allow_web"}],
    "/object/networks": [{"id": "n1", "name": "web_real"}],
}


def _run_main(monkeypatch: Any, lists: Dict[str, Any], flags: List[str],
              refuse: Optional[List[str]] = None) -> Any:
    firewall = _FakeFirewall(lists, refuse)
    monkeypatch.setattr(concurrency_utils.time, "sleep", lambda _s: None)

    def _login(self: Any) -> bool:
        self.session.mount("https://", firewall)
        return True

    monkeypatch.setattr(cln.FTDBulkDelete, "authenticate", _login)
    code = cln.main(["--host", "fw", "-u", "admin", "-p", "pw", "--yes",
                     "--workers", "1", "--max-attempts", "1", *flags])
    return code, firewall.calls


def _deletes(calls: List[str]) -> List[str]:
    return [c for c in calls if c.startswith("DELETE ")]


def test_validate_only_probes_both_nat_containers() -> None:
    paths = [path for path, _label in ftd_api_base._FDM_ENDPOINTS]
    assert OBJ in paths and MAN in paths
    assert len(paths) == len(set(paths))


def test_validate_only_fails_when_a_nat_container_is_unreachable(monkeypatch: Any, capsys: Any) -> None:
    code, calls = _run_main(monkeypatch, {MAN: 404}, ["--validate-only"])
    assert code == 1
    assert f"GET {OBJ}" in calls and f"GET {MAN}" in calls
    out = capsys.readouterr().out
    assert "Manual NAT Policies" in out and "HTTP 404" in out
    assert not _deletes(calls)


def test_delete_nat_rules_empties_every_container_and_nothing_else(monkeypatch: Any) -> None:
    code, calls = _run_main(monkeypatch, DEVICE, ["--delete-nat-rules"])
    assert code == 0
    assert _deletes(calls) == [
        f"DELETE {OBJ}/oc/objectnatrules/o1",
        f"DELETE {MAN}/before/manualnatrules/m1",
        f"DELETE {MAN}/after/manualnatrules/m2",
        f"DELETE {MAN}/after/manualnatrules/m3",
    ]


def test_delete_all_removes_nat_after_access_rules_and_before_objects(monkeypatch: Any) -> None:
    _code, calls = _run_main(monkeypatch, DEVICE, ["--delete-all"])
    deletes = _deletes(calls)
    rule = deletes.index("DELETE /policy/accesspolicies/default/accessrules/a1")
    nat = [i for i, c in enumerate(deletes) if "natrules/" in c]
    network = deletes.index("DELETE /object/networks/n1")
    assert len(nat) == 4
    assert rule < min(nat) and max(nat) < network


def test_other_delete_flags_leave_nat_rules_alone(monkeypatch: Any) -> None:
    _code, calls = _run_main(monkeypatch, DEVICE, ["--delete-rules"])
    assert not [c for c in calls if "nat" in c]


def test_dry_run_deletes_no_nat_rule(monkeypatch: Any, capsys: Any) -> None:
    code, calls = _run_main(monkeypatch, DEVICE, ["--delete-nat-rules", "--dry-run"])
    assert code == 0 and not _deletes(calls)
    out = capsys.readouterr().out
    assert "Would delete: vip_web" in out and "Would delete: snat_2" in out


def test_second_run_after_an_interrupted_one_finds_nothing_and_succeeds(monkeypatch: Any) -> None:
    # A run stopped partway leaves some rules gone; the next run lists what is left.
    left = dict(DEVICE)
    left[f"{OBJ}/oc/objectnatrules"] = []
    left[f"{MAN}/after/manualnatrules"] = [{"id": "m3", "name": "snat_2"}]
    left[f"{MAN}/before/manualnatrules"] = []
    code, calls = _run_main(monkeypatch, left, ["--delete-nat-rules"])
    assert code == 0
    assert _deletes(calls) == [f"DELETE {MAN}/after/manualnatrules/m3"]


def test_unlisted_nat_containers_fail_the_run(monkeypatch: Any, capsys: Any, tmp_path: Path) -> None:
    report = tmp_path / "r.json"
    lists = dict(DEVICE)
    lists[OBJ] = 500
    code, calls = _run_main(monkeypatch, lists, ["--delete-nat-rules", "--json-report", str(report)])
    assert code != 0
    assert "Object NAT Rules listing" in capsys.readouterr().out
    # The manual rules are still removed.
    assert len(_deletes(calls)) == 3
    payload = json.loads(report.read_text(encoding="utf-8"))
    assert payload["selected_actions"]["delete_nat_rules"] is True
    assert "Object NAT Rules" in payload["phase_failures"]
    statuses = {p["label"]: p["status"] for p in payload["phase_timings"]}
    assert statuses == {"Object NAT Rules": "FAIL", "Manual NAT Rules": "OK"}


def test_refused_nat_rule_is_reported_as_a_failure(monkeypatch: Any, capsys: Any) -> None:
    code, _calls = _run_main(monkeypatch, DEVICE, ["--delete-nat-rules"], refuse=["m2"])
    assert code != 0
    assert "snat_1: in use" in capsys.readouterr().out


def test_device_without_nat_containers_is_not_a_failure(monkeypatch: Any) -> None:
    code, calls = _run_main(monkeypatch, {}, ["--delete-nat-rules"])
    assert code == 0 and not _deletes(calls)
