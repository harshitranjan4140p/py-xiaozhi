from pathlib import Path
from types import SimpleNamespace

import pytest

from ren_core.workspace import WorkspaceService
import ren_core.workspace as workspace_module


@pytest.mark.asyncio
async def test_workspace_round_trip_and_search(tmp_path: Path) -> None:
    service = WorkspaceService(tmp_path / "workspace")
    written = await service.write_text("reports/result.md", "Ren result for India")
    assert written["path"] == "reports/result.md"
    read = await service.read_text("reports/result.md")
    assert read["text"] == "Ren result for India"
    listed = await service.list_files("", recursive=True)
    assert [entry["path"] for entry in listed["entries"]] == ["reports", "reports/result.md"]
    searched = await service.search("India")
    assert searched["matches"][0]["path"] == "reports/result.md"


@pytest.mark.asyncio
async def test_workspace_rejects_escape_and_overwrite(tmp_path: Path) -> None:
    service = WorkspaceService(tmp_path / "workspace")
    with pytest.raises(ValueError, match="escapes"):
        await service.read_text("../secret.txt")
    await service.write_text("note.txt", "first")
    with pytest.raises(FileExistsError):
        await service.write_text("note.txt", "second", overwrite=False)


@pytest.mark.asyncio
async def test_sandbox_reports_stopped_engine_and_never_claims_availability(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = WorkspaceService(tmp_path / "workspace")
    monkeypatch.setattr(workspace_module.shutil, "which", lambda name: "docker.exe")
    monkeypatch.setattr(
        workspace_module.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=1, stdout="", stderr=""
        ),
    )

    status = await service.sandbox_status()

    assert status["available"] is False
    assert "not running" in status["reason"]
