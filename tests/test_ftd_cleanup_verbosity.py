"""Output levels of the FTD cleanup script: -q/--quiet, default, -v/--verbose."""
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest
import requests
from requests.adapters import BaseAdapter

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT / "FortiGateToFTDTool"))

import common  # noqa: E402
import concurrency_utils  # noqa: E402
import ftd_api_cleanup as cln  # noqa: E402
import ftd_api_importer as imp  # noqa: E402

RULE = "=" * 60
HEADING = f"\n{RULE}\nProcessing Static Routes\n{RULE}\n"
ROUTES_URL = "https://fw/api/fdm/latest/devices/default/routing/virtualrouters/vr1/staticrouteentries"


@pytest.fixture(autouse=True)
def _reset_verbosity() -> Iterator[None]:
    cln.set_verbosity(cln.NORMAL)
    yield
    cln.set_verbosity(cln.NORMAL)


class _FakeFirewall(BaseAdapter):
    """Lists two static routes; deleting 'good' works, deleting 'bad' is refused."""

    def send(self, request: Any, **_kwargs: Any) -> requests.Response:
        response = requests.Response()
        response.request = request
        response.url = request.url
        body: Dict[str, Any] = {}
        if request.method == "GET":
            first_page = "offset=0" in request.url
            response.status_code = 200
            body = {"items": [{"name": "good", "id": "r1"}, {"name": "bad", "id": "r2"}] if first_page else []}
        elif request.url.endswith("/r1"):
            response.status_code = 204
        else:
            response.status_code = 400
            body = {"error": {"messages": [{"description": "route is in use"}]}}
        response._content = json.dumps(body).encode()
        return response

    def close(self) -> None:
        pass


def _plain_status(action: str, outcome: str, subject: str = "", detail: Any = None) -> str:
    """The real status text picks a random phrase; the tag and the facts are what matter."""
    return f"[{outcome}] {action} {subject}" + (f": {detail}" if detail else "")


def _run_routes(monkeypatch: Any, capsys: Any, level: int) -> str:
    monkeypatch.setattr(cln, "flair", _plain_status)
    monkeypatch.setattr(concurrency_utils.time, "sleep", lambda _s: None)
    client = cln.FTDBulkDelete("fw", "admin", "pw")
    client.session.mount("https://", _FakeFirewall())
    monkeypatch.setattr(client, "get_default_virtual_router_id", lambda: (True, "vr1"))
    cln.set_verbosity(level)
    ok = client.delete_all_static_routes(max_workers=1, max_attempts=1)
    assert ok is False
    assert (client.stats["deleted"], client.stats["failed"]) == (1, 1)
    # The time each request took varies from run to run.
    return re.sub(r"\(\d+\.\d\ds\)", "(0.00s)", capsys.readouterr().out)


LISTING = (
    "  Fetching from /devices/default/routing/virtualrouters/vr1/staticrouteentries...\n"
    "  Total retrieved: 2 objects\n"
    "\n  Found 2 static routes\n"
    "\n  Static routes to delete:\n"
    "    - good (id=r1)\n"
    "    - bad (id=r2)\n"
    "\n  Deleting 2 static routes with up to 1 workers.\n"
)
OK_LINE = "  [1/2] [OK] delete good\n"
FAIL_LINE = "  [2/2] [FAIL] delete bad: route is in use\n"
SUMMARY = "\n  Summary: 1 deleted, 1 failed\n\n  Failed routes:\n    - bad: route is in use\n"


def test_default_level_prints_what_it_always_printed(monkeypatch: Any, capsys: Any) -> None:
    assert _run_routes(monkeypatch, capsys, cln.NORMAL) == HEADING + LISTING + OK_LINE + FAIL_LINE + SUMMARY


def test_quiet_level_keeps_failures_and_the_deleted_summary(monkeypatch: Any, capsys: Any) -> None:
    assert _run_routes(monkeypatch, capsys, cln.QUIET) == HEADING + FAIL_LINE + SUMMARY


def test_verbose_level_adds_each_request(monkeypatch: Any, capsys: Any) -> None:
    def http(method: str, url: str, status: int) -> str:
        return f"      [HTTP] {method} {url} -> {status} (0.00s)\n"

    listing = LISTING.split("\n", 1)
    assert _run_routes(monkeypatch, capsys, cln.VERBOSE) == (
        HEADING
        + listing[0] + "\n"
        + http("GET", f"{ROUTES_URL}?offset=0&limit=100", 200)
        + listing[1]
        + http("DELETE", f"{ROUTES_URL}/r1", 204)
        + OK_LINE
        + http("DELETE", f"{ROUTES_URL}/r2", 400)
        + FAIL_LINE
        + SUMMARY
    )


def test_importer_and_cleanup_share_one_level_helper() -> None:
    assert cln._out is common.out is imp._out
    assert cln.set_verbosity is common.set_verbosity is imp.set_verbosity
    cln.set_verbosity(cln.QUIET)
    assert imp.get_verbosity() == common.get_verbosity() == common.QUIET


@pytest.mark.parametrize(
    "flags, level, debug",
    [
        ([], cln.NORMAL, False),
        (["-q"], cln.QUIET, False),
        (["--quiet"], cln.QUIET, False),
        (["-v"], cln.VERBOSE, False),
        (["--verbose"], cln.VERBOSE, False),
        (["-vv"], cln.DEBUG, True),
        (["-vvvv"], cln.DEBUG, True),
        (["--debug"], cln.NORMAL, True),
    ],
)
def test_main_flags_set_the_level(monkeypatch: Any, capsys: Any, flags: List[str], level: int, debug: bool) -> None:
    seen: Dict[str, Any] = {}

    def fake_auth(self: Any) -> bool:
        seen["debug"] = self.debug
        return False

    monkeypatch.setattr(cln.FTDBulkDelete, "authenticate", fake_auth)
    # A level left over from an earlier run must not carry into this one.
    cln.set_verbosity(cln.VERBOSE if level != cln.VERBOSE else cln.QUIET)
    code = cln.main(["--host", "fw", "-u", "admin", "-p", "pw", "--yes", "--delete-routes",
                     "--appliance-model", "ftd-3120", *flags])
    out = capsys.readouterr().out

    assert code == 1
    assert cln.get_verbosity() == level
    assert bool(seen["debug"]) is debug
    assert ("[INFO] Target firewall model: ftd-3120" in out) is (level >= cln.NORMAL)


def test_quiet_still_asks_before_deleting(monkeypatch: Any, capsys: Any) -> None:
    monkeypatch.setattr("builtins.input", lambda: "no")
    code = cln.main(["--host", "fw", "-u", "admin", "-p", "pw", "--delete-routes", "-q"])
    out = capsys.readouterr().out
    assert code == 1
    assert "Have you backed up your FTD? (yes/no): " in out
    assert "[ERROR] Please backup first!" in out


def test_quiet_and_verbose_together_are_refused(capsys: Any) -> None:
    with pytest.raises(SystemExit):
        cln.main(["--host", "fw", "-u", "admin", "-p", "pw", "--delete-routes", "-q", "-v"])
    capsys.readouterr()
