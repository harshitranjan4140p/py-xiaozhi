from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from ren_core.antigravity import AntigravityCliService
from ren_core.config import AntigravitySettings


def _write_fake_agy(tmp_path: Path) -> str:
    script = tmp_path / "fake_agy.py"
    script.write_text(
        """
import json, sys
from pathlib import Path

args = sys.argv[1:]
if "--version" in args:
    print("0.0.0-fake")
    raise SystemExit(0)

prompt = ""
if "-p" in args:
    prompt = args[args.index("-p") + 1]

cwd = Path.cwd()
if "reply with the single word pong" in prompt:
    print(json.dumps({"status": "SUCCESS", "response": "pong", "usage": {"total_tokens": 5}}))
elif "ren-improve" in prompt:
    (cwd / "ren-agent-fix.txt").write_text("fixed\\n", encoding="utf-8")
    print(json.dumps({"status": "SUCCESS", "response": "SUMMARY: changed ren-agent-fix.txt; verification passed", "usage": {"total_tokens": 50}}))
elif "FINDINGS" in prompt:
    print(json.dumps({"status": "SUCCESS", "response": "FINDINGS: one dead import at x.py. NEXT: remove it.", "usage": {"total_tokens": 30}}))
elif "GO/NO-GO" in prompt:
    print(json.dumps({"status": "SUCCESS", "response": "GO: build a tiny todo game.", "usage": {"total_tokens": 40}}))
else:
    print(json.dumps({"status": "SUCCESS", "response": "done", "usage": {"total_tokens": 10}}))
""".strip(),
        encoding="utf-8",
    )
    launcher = tmp_path / "agy.cmd"
    launcher.write_text(
        f'@echo off\r\n"{sys.executable}" "{script}" %*\r\n', encoding="utf-8"
    )
    return str(launcher)


@pytest.mark.asyncio
async def test_agy_status_reports_signed_in(tmp_path: Path) -> None:
    fake = _write_fake_agy(tmp_path)
    service = AntigravityCliService(AntigravitySettings(executable=fake))
    status = await service.status()
    assert status["available"] is True
    assert status["logged_in"] is True
    assert status["version"] == "0.0.0-fake"


@pytest.mark.asyncio
async def test_agy_run_parses_json_response(tmp_path: Path) -> None:
    fake = _write_fake_agy(tmp_path)
    service = AntigravityCliService(AntigravitySettings(executable=fake))
    result = await service.run("do something", tmp_path)
    assert result["ok"] is True
    assert result["response"] == "done"
    assert result["usage"] == {"total_tokens": 10}


@pytest.mark.asyncio
async def test_agy_run_reports_failure(tmp_path: Path) -> None:
    launcher = tmp_path / "fail.cmd"
    launcher.write_text(
        f'@echo off\r\n"{sys.executable}" -c "import sys; sys.exit(1)"\r\n',
        encoding="utf-8",
    )
    service = AntigravityCliService(AntigravitySettings(executable=str(launcher)))
    result = await service.run("anything", tmp_path, timeout_seconds=60)
    assert result["ok"] is False
    assert result["status"] == "ERROR"


def test_agy_missing_reports_install_action(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", "")
    service = AntigravityCliService(AntigravitySettings(executable=str(tmp_path / "nope.exe")))
    assert service.executable() is None
