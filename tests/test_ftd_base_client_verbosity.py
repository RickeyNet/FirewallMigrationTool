"""Output levels of the shared FTD client: login, deployment polling, --validate-only."""
import sys
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(ROOT / "FortiGateToFTDTool"))

import common  # noqa: E402
import ftd_api_base  # noqa: E402
import ftd_api_cleanup  # noqa: E402
import ftd_api_importer  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_verbosity() -> Iterator[None]:
    common.set_verbosity(common.NORMAL)
    yield
    common.set_verbosity(common.NORMAL)


class _Response:
    def __init__(self, status_code: int = 200, json_data: Optional[Dict[str, Any]] = None) -> None:
        self.status_code = status_code
        self._json = json_data if json_data is not None else {}

    def json(self) -> Dict[str, Any]:
        return self._json


class _Session:
    """Answers each request with the next queued response (the last one repeats)."""

    def __init__(self, responses: List[_Response]) -> None:
        self._responses = list(responses)
        self.headers: Dict[str, str] = {}

    def _next(self) -> _Response:
        return self._responses.pop(0) if len(self._responses) > 1 else self._responses[0]

    def get(self, url: str, params: Any = None, timeout: Any = None) -> _Response:
        return self._next()

    def post(self, url: str, json: Any = None, headers: Any = None, timeout: Any = None) -> _Response:
        return self._next()


def _client(responses: List[_Response], cls: Any = ftd_api_base.FTDBaseClient) -> Any:
    client = cls("fake-host", "admin", "pw")
    client.session = _Session(responses)
    return client


def _states(*states: str) -> List[_Response]:
    return [_Response(200, {"state": s}) for s in states]


# --- login -----------------------------------------------------------------

def test_quiet_hides_successful_login(capsys: Any) -> None:
    common.set_verbosity(common.QUIET)
    assert _client([_Response(200, {"access_token": "a", "refresh_token": "r"})]).authenticate() is True
    assert capsys.readouterr().out == ""


def test_default_login_output_is_unchanged(capsys: Any) -> None:
    assert _client([_Response(200, {"access_token": "a", "refresh_token": "r"})]).authenticate() is True
    out = capsys.readouterr().out
    rule = "=" * 60
    assert out.startswith(f"\n{rule}\nAuthenticating to FTD at fake-host\n{rule}\n[OK]")


def test_quiet_keeps_failed_login(capsys: Any) -> None:
    common.set_verbosity(common.QUIET)
    assert _client([_Response(401)]).authenticate() is False
    out = capsys.readouterr().out
    assert out.startswith("[FAIL]") and "HTTP 401" in out
    assert "Authenticating" not in out


def test_quiet_hides_token_refresh_but_keeps_its_failure(capsys: Any) -> None:
    common.set_verbosity(common.QUIET)
    client = _client([_Response(200, {"access_token": "a", "refresh_token": "r"})])
    client.refresh_token = "old"
    assert client.refresh_access_token() is True
    assert capsys.readouterr().out == ""

    client = _client([_Response(500)])
    client.refresh_token = "old"
    assert client.refresh_access_token() is False
    assert capsys.readouterr().out == "  [AUTH] Token refresh failed: HTTP 500\n"


def test_quiet_token_refresh_does_not_lose_the_failing_item(capsys: Any) -> None:
    """A hidden refresh note between an item's start and its [FAIL] keeps the item name."""
    common.set_verbosity(common.QUIET)
    client = _client([_Response(200, {"access_token": "a", "refresh_token": "r"})])
    client.refresh_token = "old"
    common.out(common.NORMAL, "  [1/2] Creating: web...", end=" ")
    assert client.refresh_access_token() is True
    common.out(common.QUIET, "[FAIL] HTTP 400")
    assert capsys.readouterr().out == "  [1/2] Creating: web... [FAIL] HTTP 400\n"


# --- deployment polling ------------------------------------------------------

def test_quiet_hides_deployment_progress(monkeypatch: Any, capsys: Any) -> None:
    monkeypatch.setattr(ftd_api_base.time, "sleep", lambda _s: None)
    common.set_verbosity(common.QUIET)
    assert _client(_states("QUEUED", "DEPLOYING", "DEPLOYED")).poll_deployment("t1") is True
    assert capsys.readouterr().out == "  Deployment completed successfully.\n"


def test_default_deployment_output_is_unchanged(monkeypatch: Any, capsys: Any) -> None:
    monkeypatch.setattr(ftd_api_base.time, "sleep", lambda _s: None)
    assert _client(_states("QUEUED", "DEPLOYED")).poll_deployment("t1") is True
    assert capsys.readouterr().out == (
        "  Deployment state: QUEUED (0s elapsed)\n"
        "  Deployment state: DEPLOYED (0s elapsed)\n"
        "  Deployment completed successfully.\n"
    )


def test_quiet_keeps_deployment_failure(monkeypatch: Any, capsys: Any) -> None:
    monkeypatch.setattr(ftd_api_base.time, "sleep", lambda _s: None)
    common.set_verbosity(common.QUIET)
    assert _client(_states("DEPLOYING", "FAILED")).poll_deployment("t1") is False
    assert capsys.readouterr().out == "  Deployment failed: FAILED\n"


def test_quiet_keeps_deployment_timeout(capsys: Any) -> None:
    common.set_verbosity(common.QUIET)
    assert _client(_states("DEPLOYING")).poll_deployment("t1", timeout=0) is False
    assert "did not reach a terminal state" in capsys.readouterr().out


# --- --validate-only -----------------------------------------------------------

def test_quiet_validation_shows_only_failures_and_result(capsys: Any) -> None:
    common.set_verbosity(common.QUIET)
    responses = [_Response(200, {"paging": {"count": 3}}), _Response(503),
                 _Response(200, {"paging": {"count": 3}})]
    assert _client(responses).validate_endpoints() is False
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip("= ")]
    assert lines[0] == "ENDPOINT VALIDATION"
    assert lines[-1] == "Some endpoints failed. Review errors above before proceeding."
    assert len(lines) == 3
    assert "[FAIL]" in lines[1] and "EtherChannels" in lines[1] and "HTTP 503" in lines[1]


def test_quiet_validation_all_ok_shows_result_only(capsys: Any) -> None:
    common.set_verbosity(common.QUIET)
    assert _client([_Response(200, {"paging": {"count": 3}})]).validate_endpoints() is True
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip("= ")]
    assert lines == ["ENDPOINT VALIDATION", "All endpoints reachable."]


def test_default_validation_lists_every_endpoint(capsys: Any) -> None:
    assert _client([_Response(200, {"paging": {"count": 3}})]).validate_endpoints() is True
    out = capsys.readouterr().out
    assert out.count("[OK]") == len(ftd_api_base._FDM_ENDPOINTS)
    assert "3 objects" in out


# --- both scripts share the level ----------------------------------------------

@pytest.mark.parametrize("module, cls_name", [
    (ftd_api_importer, "FTDAPIClient"),
    (ftd_api_cleanup, "FTDBulkDelete"),
])
def test_script_quiet_level_reaches_the_shared_client(module: Any, cls_name: str, capsys: Any) -> None:
    module.set_verbosity(module.QUIET)
    client = _client([_Response(200, {"access_token": "a", "refresh_token": "r"})], getattr(module, cls_name))
    assert client.authenticate() is True
    assert capsys.readouterr().out == ""
