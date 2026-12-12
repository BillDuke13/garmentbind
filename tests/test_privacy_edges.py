"""Check the privacy gate with an isolated repository and a dataset card."""

import os
import subprocess
from pathlib import Path

import pytest

import garmentbind as gb

PRIVATE_TARGET = "/Users/someone/missing"  # privacy: allow


@pytest.fixture
def card(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.setattr(gb, "ROOT", repo)
    denylist = tmp_path / "terms"
    denylist.write_text("exampleshop\n", encoding="utf-8")
    monkeypatch.setenv("GARMENTBIND_DENYLIST", str(denylist))
    data = tmp_path / "data"
    data.mkdir()
    (data / "README.md").write_text("Dataset card\n", encoding="utf-8")
    return data


def validate(data: Path) -> int:
    return gb.main(["--data", str(data), "validate", "--images"])


@pytest.mark.parametrize(
    "error", [OSError("missing git"), subprocess.CalledProcessError(128, "git")]
)
def test_git_failure_in_checkout_blocks_validation(
    card: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(subprocess, "run", fail)
    assert validate(card) == 0  # Standalone copy
    marker = gb.ROOT / ".git"
    marker.touch()  # Linked worktree
    assert validate(card) == 1
    marker.unlink()
    marker.mkdir()
    assert validate(card) == 1


@pytest.mark.parametrize("target", ["ExampleShop/absent", PRIVATE_TARGET])
def test_broken_tracked_link_target_is_checked(
    card: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture, target: str
) -> None:
    link = gb.ROOT / "reference"
    link.symlink_to(target)
    monkeypatch.setattr(gb, "tracked_files", lambda: [link])
    assert validate(card) == 1
    output = capsys.readouterr()
    assert target not in output.out + output.err


@pytest.mark.parametrize(
    "name",
    [
        "source.jpg",
        "notes.txt",
        ".cache/notes.txt",
        "LICENSE/notes.txt",
        ".gitattributes/source.jpg",
    ],
)
def test_card_only_checkout_rejects_unlisted_files(card: Path, name: str) -> None:
    cache = card / ".cache" / "huggingface"
    cache.mkdir(parents=True)
    (cache / "download.lock").touch()
    assert validate(card) == 0
    (card / name).parent.mkdir(exist_ok=True)
    (card / name).touch()
    assert validate(card) == 1


@pytest.mark.parametrize("name", ["LICENSE", ".gitattributes", "products.jsonl"])
def test_card_only_checkout_rejects_broken_links(card: Path, name: str) -> None:
    (card / name).symlink_to("absent")
    assert validate(card) == 1


def test_unlisted_file_diagnostics_hide_denylisted_terms(
    card: Path, capsys: pytest.CaptureFixture
) -> None:
    (card / "products.jsonl").touch()
    (card / "images").mkdir()
    (card / "images" / "metadata.jsonl").touch()
    (card / "ExampleShop-source.jpg").touch()
    assert validate(card) == 1
    output = capsys.readouterr()
    assert "exampleshop" not in (output.out + output.err).lower()


def test_local_folder_name_is_not_a_public_path(card: Path) -> None:
    assert validate(card.rename(card.with_name("ExampleShop-local"))) == 0


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="Requires POSIX FIFOs")
def test_special_files_are_rejected_before_open(
    card: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fifo = card.parent / "pipe"
    os.mkfifo(fifo)
    link = card / "products.jsonl"
    link.symlink_to(fifo)
    read = Path.read_text

    def guarded_read(path, *args, **kwargs):
        if path in (fifo, link):
            pytest.fail("attempted to read a pipe")
        return read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", guarded_read)
    for path in (fifo, link):
        with pytest.raises(gb.DataError, match="regular file"):
            gb.read_jsonl(path)
    assert validate(card) == 1
    link.unlink()
    monkeypatch.setenv("GARMENTBIND_DENYLIST", str(fifo))
    assert validate(card) == 1


def test_jsonl_accepts_links_to_regular_files(tmp_path: Path) -> None:
    source = tmp_path / "record"
    source.write_text('{"value": 7}\n', encoding="utf-8")
    link = tmp_path / "products.jsonl"
    link.symlink_to(source)
    assert gb.read_jsonl(link) == [{"value": 7}]
