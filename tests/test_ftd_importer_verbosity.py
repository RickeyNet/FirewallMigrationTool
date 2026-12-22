"""Output levels of the FTD importer: -q/--quiet, default, -v/--verbose."""
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Iterator, List, Optional, Tuple, cast

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT / "FortiGateToFTDTool"))

import concurrency_utils  # noqa: E402
import ftd_api_importer as imp  # noqa: E402

RULE = "-" * 60
HEADING = f"\n{RULE}\nImporting Address Groups from groups.json\n{RULE}\n"


@pytest.fixture(autouse=True)
def _reset_verbosity() -> Iterator[None]:
    imp.set_verbosity(imp.NORMAL)
    yield
    imp.set_verbosity(imp.NORMAL)


class _FakeClient:
    """Answers one group each way: created, skipped, updated, failed."""

    RESULTS: Dict[str, Tuple[bool, Optional[str]]] = {
        "new": (True, "id-new"),
        "same": (True, "SKIPPED: identical to existing 'same'"),
        "changed": (True, "UPDATED:id-changed"),
        "bad": (False, "HTTP 400 Bad Request"),
    }

    def __init__(self) -> None:
        self.stats: Dict[str, int] = {
            f"address_objects_{k}": 0 for k in ("created", "updated", "skipped", "failed")
        }
        self.failed_items: List[Dict[str, str]] = []

    def record_stat(self, key: str) -> None:
        self.stats[key] += 1

    def record_failure(self, object_type: str, name: str, error: Any) -> None:
        self.failed_items.append({"object_type": object_type, "name": name, "error": str(error)})

    def create_network_group(self, group: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
        return self.RESULTS[group["name"]]

    def create_network_object(self, obj: Dict[str, Any], track_stats: bool = False) -> Tuple[bool, Optional[str]]:
        return self.RESULTS[obj["name"]]


def _run_groups(monkeypatch: Any, capsys: Any, level: int) -> str:
    monkeypatch.setattr(
        imp, "load_json_file",
        lambda _f: [{"name": n, "objects": []} for n in ("new", "same", "changed", "bad")],
    )
    imp.set_verbosity(level)
    ok = imp.import_address_groups(cast(imp.FTDAPIClient, _FakeClient()), "groups.json", delay=0)
    assert ok is False
    return capsys.readouterr().out


def test_default_level_prints_what_it_always_printed(monkeypatch: Any, capsys: Any) -> None:
    assert _run_groups(monkeypatch, capsys, imp.NORMAL) == HEADING + (
        "  [1/4] Creating: new... [OK]\n"
        "  [2/4] Creating: same... [SKIP]\n"
        "  [3/4] Creating: changed... [UPDATED]\n"
        "  [4/4] Creating: bad... [FAIL HTTP 400 Bad Request]\n"
    )


def test_quiet_level_prints_only_heading_and_failures(monkeypatch: Any, capsys: Any) -> None:
    assert _run_groups(monkeypatch, capsys, imp.QUIET) == HEADING + (
        "  [4/4] Creating: bad... [FAIL HTTP 400 Bad Request]\n"
    )


def test_verbose_level_adds_each_items_result(monkeypatch: Any, capsys: Any) -> None:
    assert _run_groups(monkeypatch, capsys, imp.VERBOSE) == HEADING + (
        "  [1/4] Creating: new... [OK]\n"
        "      result: id-new\n"
        "  [2/4] Creating: same... [SKIP]\n"
        "      result: SKIPPED: identical to existing 'same'\n"
        "  [3/4] Creating: changed... [UPDATED]\n"
        "      result: UPDATED:id-changed\n"
        "  [4/4] Creating: bad... [FAIL HTTP 400 Bad Request]\n"
    )


def _run_objects(monkeypatch: Any, capsys: Any, level: int) -> str:
    """The threaded importer, on one worker so the order is fixed."""
    monkeypatch.setattr(concurrency_utils.time, "sleep", lambda _s: None)
    monkeypatch.setattr(imp, "load_json_file", lambda _f: [{"name": "new"}, {"name": "bad"}])
    imp.set_verbosity(level)
    imp.import_address_objects(cast(imp.FTDAPIClient, _FakeClient()), "objs.json", max_workers=1, max_attempts=1)
    return capsys.readouterr().out


def test_threaded_import_at_each_level(monkeypatch: Any, capsys: Any) -> None:
    heading = f"\n{RULE}\nImporting Address Objects from objs.json\n{RULE}\n"
    ok_line = "  [1/2] Creating: new... OK\n"
    fail_line = "  [2/2] Creating: bad... FAIL HTTP 400 Bad Request\n"
    assert _run_objects(monkeypatch, capsys, imp.QUIET) == heading + fail_line
    assert _run_objects(monkeypatch, capsys, imp.NORMAL) == heading + ok_line + fail_line
    assert _run_objects(monkeypatch, capsys, imp.VERBOSE) == (
        heading + ok_line + "      result: id-new\n" + fail_line
    )


def test_request_line_only_at_verbose(capsys: Any) -> None:
    response = SimpleNamespace(
        request=SimpleNamespace(method="POST"),
        url="https://fw/api/object/networks",
        status_code=201,
        elapsed=SimpleNamespace(total_seconds=lambda: 0.125),
    )
    imp.FTDAPIClient._log_request_hook(response)
    assert capsys.readouterr().out == ""

    imp.set_verbosity(imp.VERBOSE)
    imp._out(imp.NORMAL, "  [1/1] Creating: x...", end=" ")
    imp.FTDAPIClient._log_request_hook(response)
    imp._out(imp.NORMAL, "[OK]")
    assert capsys.readouterr().out == (
        "  [1/1] Creating: x... \n"
        "      [HTTP] POST https://fw/api/object/networks -> 201 (0.12s)\n"
        "[OK]\n"
    )


def test_client_reports_requests_through_its_session() -> None:
    client = imp.FTDAPIClient("fw", "admin", "pw")
    assert imp.FTDAPIClient._log_request_hook in client.session.hooks["response"]


@pytest.mark.parametrize(
    "flags, level, debug",
    [
        ([], imp.NORMAL, False),
        (["-q"], imp.QUIET, False),
        (["--quiet"], imp.QUIET, False),
        (["-v"], imp.VERBOSE, False),
        (["--verbose"], imp.VERBOSE, False),
        (["-vv"], imp.DEBUG, True),
        (["-vvvv"], imp.DEBUG, True),
        (["--debug"], imp.NORMAL, True),
    ],
)
def test_main_flags_set_the_level(monkeypatch: Any, capsys: Any, tmp_path: Path, flags: List[str], level: int, debug: bool) -> None:
    seen: Dict[str, Any] = {}

    def fake_auth(self: Any) -> bool:
        seen["debug"] = self.debug
        return False

    monkeypatch.setattr(imp.FTDAPIClient, "authenticate", fake_auth)
    # A level left over from an earlier run must not carry into this one.
    imp.set_verbosity(imp.VERBOSE if level != imp.VERBOSE else imp.QUIET)
    code = imp.main(["--host", "fw", "-u", "admin", "-p", "pw", "--base", str(tmp_path / "none"), *flags])
    out = capsys.readouterr().out

    assert code == 1
    assert imp.get_verbosity() == level
    assert bool(seen["debug"]) is debug
    assert "[FAIL] Authentication failed. Exiting." in out
    assert ("[INFO] Update mode" in out) is (level >= imp.NORMAL)


def test_quiet_and_verbose_together_are_refused(capsys: Any) -> None:
    with pytest.raises(SystemExit):
        imp.main(["--host", "fw", "-u", "admin", "-p", "pw", "-q", "-v"])
    capsys.readouterr()
