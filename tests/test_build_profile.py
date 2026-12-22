"""Build-script dependency install: uses requirements-dev.txt and stops on failure."""
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import build_profile  # noqa: E402


def test_requirements_dev_includes_runtime_requirements():
    lines = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8").splitlines()
    assert "-r requirements.txt" in [line.strip() for line in lines]
    assert any(line.lower().startswith("pyinstaller") for line in lines)


def _requirement_names(path, separator):
    names = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            name, sep, version = line.partition(separator)
            assert sep and version.strip(), f"{path.name}: {line!r} lacks {separator}"
            names[name.strip().lower()] = version.strip()
    return names


def test_build_pins_every_runtime_package_to_an_exact_version():
    dev = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8").splitlines()
    assert "-r requirements-lock.txt" in [line.strip() for line in dev]
    minimums = _requirement_names(ROOT / "requirements.txt", ">=")
    pins = _requirement_names(ROOT / "requirements-lock.txt", "==")
    assert set(minimums) <= set(pins)
    for name, version in pins.items():
        assert re.fullmatch(r"\d+(\.\d+)*", version), f"{name}=={version} is not exact"

    def as_tuple(version):
        return tuple(int(part) for part in version.split("."))

    for name, minimum in minimums.items():
        assert as_tuple(pins[name]) >= as_tuple(minimum), name


def test_install_uses_requirements_file_and_shows_output(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(build_profile.subprocess, "run", fake_run)
    assert build_profile.install_build_dependencies() == 0
    cmd, kwargs = calls[0]
    assert cmd == [sys.executable, "-m", "pip", "install", "-r",
                   str(ROOT / "requirements-dev.txt")]
    # pip output must reach the console, not be captured or discarded.
    assert "stdout" not in kwargs and "stderr" not in kwargs
    assert not kwargs.get("capture_output")


def test_missing_requirements_file_fails_without_running_pip(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(build_profile, "REQUIREMENTS_FILE", tmp_path / "requirements-dev.txt")
    monkeypatch.setattr(build_profile.subprocess, "run",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("pip ran")))
    assert build_profile.install_build_dependencies() != 0
    assert "Missing requirements file" in capsys.readouterr().out


def test_failed_install_stops_build_before_pyinstaller(monkeypatch, tmp_path, capsys):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return SimpleNamespace(returncode=7)

    monkeypatch.setattr(build_profile.subprocess, "run", fake_run)
    # Keep generated files out of the checkout.
    monkeypatch.setattr(build_profile, "write_runtime_profile",
                        lambda *a, **k: tmp_path / "runtime.json")
    monkeypatch.setattr(build_profile, "write_version_info",
                        lambda *a, **k: tmp_path / "version_info.txt")
    monkeypatch.setattr(sys, "argv", ["build_profile.py", "full"])

    assert build_profile.main() == 7
    assert len(calls) == 1 and "pip" in calls[0]
    assert "pip install failed" in capsys.readouterr().out


def test_bat_installs_from_requirements_file_and_stops_on_failure():
    text = (ROOT / "build.bat").read_text(encoding="utf-8")
    pip_lines = [line for line in text.splitlines() if "-m pip install" in line]
    assert pip_lines == ['py -3.14 -m pip install -r "%~dp0requirements-dev.txt"']
    after = text.split(pip_lines[0], 1)[1].split("echo       Done.", 1)[0]
    assert "exit /b 1" in after and "call :restore_version" in after


def test_bat_quotes_script_folder_inside_parenthesised_blocks():
    """An unquoted %~dp0 inside ( ... ) breaks when the folder name has a ")"."""
    text = (ROOT / "build.bat").read_text(encoding="utf-8")
    depth = 0
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.upper().startswith("REM"):
            continue
        if depth > 0 and "%~dp0" in stripped:
            for part in stripped.split('"')[::2]:  # the text outside quotes
                assert "%~dp0" not in part, f"build.bat line {number}: {stripped}"
        unescaped = stripped.replace("^(", "").replace("^)", "")
        outside = "".join(unescaped.split('"')[::2])
        if outside.endswith("("):
            depth += 1
        if outside.startswith(")"):  # ") else (" closes one block, opens the next
            depth -= 1
    assert depth == 0


def test_dry_run_prints_command_and_exits_zero():
    result = subprocess.run(
        [sys.executable, str(ROOT / "build_profile.py"), "full", "--dry-run"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0
    assert "PyInstaller" in result.stdout
