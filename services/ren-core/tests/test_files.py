from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from ren_core.files import UserFileService


@pytest.fixture
def service(tmp_path: Path) -> UserFileService:
    root = tmp_path / "allowed"
    root.mkdir()
    (tmp_path / "outside").mkdir()
    (root / ".git").mkdir()
    (root / "identities").mkdir()
    (root / "ren.db").write_text("do not touch", encoding="utf-8")
    return UserFileService(roots=[root])


async def test_files_round_trip_and_list(service: UserFileService) -> None:
    written = await service.write_text(
        str(Path(service.roots[0]) / "notes" / "todo.txt"), "buy milk\n"
    )
    assert written["bytes"] > 0
    assert written["overwritten"] is False

    read = await service.read_text(str(Path(service.roots[0]) / "notes" / "todo.txt"))
    assert read["content"] == "buy milk\n"
    assert read["binary"] is False

    listing = await service.list_dir(str(service.roots[0]))
    names = {entry["name"] for entry in listing["entries"]}
    assert "notes" in names
    assert not ({".git", "identities", "ren.db"} & names)

    recursive = await service.list_dir(str(service.roots[0]), recursive=True)
    paths = [entry["path"] for entry in recursive["entries"]]
    assert any("todo.txt" in path for path in paths)
    assert not any(".git" in path or "identities" in path or "ren.db" in path for path in paths)


async def test_files_reject_paths_outside_roots(service: UserFileService) -> None:
    outside = str(Path(service.roots[0]).parent / "outside")
    with pytest.raises(ValueError, match="outside Ren's approved file roots"):
        await service.list_dir(outside)
    with pytest.raises(ValueError, match="outside Ren's approved file roots"):
        await service.read_text(str(Path(service.roots[0]).parent / "outside" / "x.txt"))
    with pytest.raises(ValueError, match="outside Ren's approved file roots"):
        await service.write_text(str(Path(service.roots[0]).parent / "outside" / "x.txt"), "x")
    with pytest.raises(ValueError, match="outside Ren's approved file roots"):
        await service.delete(str(Path(service.roots[0]).parent / "outside"))


async def test_files_reject_relative_and_protected_paths(service: UserFileService) -> None:
    with pytest.raises(ValueError, match="absolute"):
        await service.read_text("relative.txt")

    root = service.roots[0]
    for protected in (".git", "identities", "ren.db"):
        with pytest.raises(ValueError, match="protected"):
            await service.list_dir(str(root / protected))
    with pytest.raises(ValueError, match="protected"):
        await service.write_text(str(root / ".git" / "config"), "x")
    with pytest.raises(ValueError, match="protected"):
        await service.read_text(str(root / "ren.db"))


async def test_files_delete_and_binary_detection(service: UserFileService) -> None:
    root = service.roots[0]
    binary = root / "image.bin"
    binary.write_bytes(b"\x00\x01\x02PNG")
    read = await service.read_text(str(binary))
    assert read["binary"] is True
    assert read["content"] == ""

    removed = await service.delete(str(binary))
    assert removed["type"] == "file"
    assert not binary.exists()

    folder = root / "tempdir"
    folder.mkdir()
    (folder / "a.txt").write_text("a", encoding="utf-8")
    removed_dir = await service.delete(str(folder))
    assert removed_dir["type"] == "dir"
    assert not folder.exists()


async def test_files_refuse_to_delete_an_approved_root(service: UserFileService) -> None:
    root = service.roots[0]

    with pytest.raises(ValueError, match="approved file root"):
        await service.delete(str(root))

    assert root.exists()


async def test_files_write_refuses_overwrite_false(service: UserFileService) -> None:
    root = service.roots[0]
    target = root / "keep.txt"
    first = await service.write_text(str(target), "one")
    assert first["overwritten"] is False
    with pytest.raises(ValueError, match="already exists"):
        await service.write_text(str(target), "two", overwrite=False)
    second = await service.write_text(str(target), "two", overwrite=True)
    assert second["overwritten"] is True
    assert (await service.read_text(str(target)))["content"] == "two"


async def test_files_use_unique_temporary_names_for_concurrent_writes(
    service: UserFileService,
) -> None:
    target = service.roots[0] / "shared.txt"
    results = await asyncio.gather(
        service.write_text(str(target), "first"),
        service.write_text(str(target), "second"),
    )

    assert len(results) == 2
    assert (await service.read_text(str(target)))["content"] in {"first", "second"}
    assert not list(service.roots[0].glob("*.ren-tmp"))
