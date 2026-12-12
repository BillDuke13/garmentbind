"""Exercise the Git safeguards in an isolated repository."""

import os
import shutil
import subprocess
from itertools import product
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for key in list(os.environ):
        if key.startswith(("GIT_", "GITLEAKS_")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    git(tmp_path, "init", "-b", "main")
    return tmp_path


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    ).stdout


def test_ignore_credentials_in_root_and_nested_folders(repo: Path) -> None:
    shutil.copyfile(ROOT / ".gitignore", repo / ".gitignore")
    private = [
        ".env",
        ".pypirc",
        "tools/.pypirc",
        ".streamlit/secrets.toml",
        "apps/demo/.streamlit/secrets.toml",
    ]
    public = [".pypirc.example", "tools/secrets.toml", "apps/demo/.streamlit/config.toml"]
    assert git(repo, "check-ignore", *private, *public).splitlines() == private


def test_ignore_images_with_case_sensitive_git(repo: Path) -> None:
    shutil.copyfile(ROOT / ".gitignore", repo / ".gitignore")
    images = [
        "photos/example." + "".join(variant)
        for ext in ("jpg", "jpeg", "png", "webp")
        for variant in product(*zip(ext, ext.upper(), strict=True))
    ]
    ignored = git(repo, "-c", "core.ignoreCase=false", "check-ignore", *images, "photos/example.md")
    assert ignored.splitlines() == images


def test_ignore_dataset_records_outside_default_folders(repo: Path) -> None:
    shutil.copyfile(ROOT / ".gitignore", repo / ".gitignore")
    records = [
        "data/products.jsonl",
        "scratch/products.jsonl",
        "scratch/images/metadata.jsonl",
        "outputs/edit/pairs.jsonl",
    ]
    public = ["data/README.md", "data/LICENSE", "scratch/notes.jsonl", "outputs/edit/README.md"]
    assert git(repo, "check-ignore", *records, *public).splitlines() == records


def test_ignore_trainer_captions_by_exact_filename(repo: Path) -> None:
    shutil.copyfile(ROOT / ".gitignore", repo / ".gitignore")
    captions = [
        "exports/t2i/p0001_front.txt",
        "p0001_back.txt",
        "custom/t2i/p0001_front.txt",
        "custom/t2i/p0090_side.txt",
        "outputs/edit/target/p1234_angle45.txt",
        "outputs/edit/target/p9999_detail.txt",
    ]
    public = [
        "custom/t2i/notes.txt",
        "outputs/edit/target/p1234_notes.txt",
        "p000_front.txt",
        "p00001_back.txt",
        "p00x1_side.txt",
        "notes_p1234_angle45.txt",
        "p9999_detail.txt.bak",
    ]
    assert git(repo, "check-ignore", *captions, *public).splitlines() == captions


def test_verify_scans_merge_diffs_and_preserves_ranges(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Stub only uv so verify.sh runs its real Git and Gitleaks commands without recursion.
    shutil.copy2(ROOT / "verify.sh", repo / "verify.sh")
    (repo / "uv").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (repo / "uv").chmod(0o755)
    monkeypatch.setenv("PATH", str(repo), prepend=os.pathsep)
    (repo / ".gitleaks.toml").write_text(
        '[[rules]]\nid = "fixture"\nregex = "synthetic merge marker"\n', encoding="utf-8"
    )
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.org")
    git(repo, "commit", "--allow-empty", "-m", "Base")
    git(repo, "switch", "-c", "topic")
    git(repo, "commit", "--allow-empty", "-m", "Topic")
    git(repo, "switch", "main")
    git(repo, "merge", "--no-ff", "--no-commit", "topic")
    (repo / "note.txt").write_text("synthetic merge marker\n", encoding="utf-8")
    git(repo, "add", "note.txt")
    git(repo, "commit", "-m", "Introduce marker during merge")

    def verify() -> subprocess.CompletedProcess[str]:
        return subprocess.run(["./verify.sh"], cwd=repo, capture_output=True, text=True)

    # With no upstream, the scan must also see merges on other branches.
    git(repo, "switch", "topic")
    result = verify()
    assert result.returncode == 1 and "leaks found: 1" in result.stderr, result

    # The same marker must only trip the range scan once it is reachable from HEAD.
    git(repo, "update-ref", "refs/remotes/upstream/main", "topic")
    assert verify().returncode == 0
    git(repo, "switch", "main")
    result = verify()
    assert result.returncode == 1 and "leaks found: 1" in result.stderr, result
