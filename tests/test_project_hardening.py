from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).parents[1]
WHITESPACE_CHECK = REPOSITORY_ROOT / "scripts" / "check_whitespace_range.sh"


def _git(repository: Path, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=repository,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _commit(repository: Path, content: str, message: str) -> str:
    (repository / "example.txt").write_text(content, encoding="utf-8")
    _git(repository, "add", "example.txt")
    _git(repository, "commit", "--quiet", "-m", message)
    return _git(repository, "rev-parse", "HEAD")


def _repository(tmp_path: Path) -> Path:
    repository = tmp_path / "repository"
    repository.mkdir()
    _git(repository, "init", "--quiet")
    _git(repository, "config", "user.email", "ci@example.invalid")
    _git(repository, "config", "user.name", "CI")
    return repository


def _run_whitespace_check(
    repository: Path,
    *,
    event_name: str,
    head: str,
    push_before: str,
    pull_request_base: str,
) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment.update(
        {
            "GITHUB_EVENT_NAME": event_name,
            "GITHUB_SHA": head,
            "PUSH_BEFORE": push_before,
            "PULL_REQUEST_BASE": pull_request_base,
        }
    )
    return subprocess.run(
        ["bash", str(WHITESPACE_CHECK)],
        cwd=repository,
        env=environment,
        capture_output=True,
        text=True,
    )


def test_dockerfile_pins_python_and_installs_the_locked_ui_environment() -> None:
    dockerfile = (REPOSITORY_ROOT / "Dockerfile").read_text(encoding="utf-8")
    dockerignore = (REPOSITORY_ROOT / ".dockerignore").read_text(encoding="utf-8")

    assert "!uv.lock" in dockerignore.splitlines()
    assert re.search(
        r"^FROM python:3\.11\.15-slim-bookworm"
        r"@sha256:[0-9a-f]{64} AS builder$",
        dockerfile,
        re.MULTILINE,
    )
    assert "COPY pyproject.toml uv.lock ./" in dockerfile
    assert "uv lock --check" in dockerfile
    assert (
        "uv sync --frozen --extra ui --no-dev --no-install-project"
        in dockerfile
    )
    assert "PYTHONPATH=/app/src" in dockerfile
    assert 'CMD ["streamlit", "run", "src/failure_forensics/ui/app.py"' in dockerfile
    assert re.search(
        r"^FROM python:3\.11\.15-slim-bookworm"
        r"@sha256:[0-9a-f]{64} AS runtime$",
        dockerfile,
        re.MULTILINE,
    )


def test_whitespace_check_uses_the_push_before_commit(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    base = _commit(repository, "clean\n", "base")
    head = _commit(repository, "trailing whitespace \n", "head")

    result = _run_whitespace_check(
        repository,
        event_name="push",
        head=head,
        push_before=base,
        pull_request_base=head,
    )

    assert result.returncode == 2
    assert "example.txt:1: trailing whitespace." in result.stdout


def test_whitespace_check_uses_the_pull_request_base(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    base = _commit(repository, "clean\n", "base")
    head = _commit(repository, "trailing whitespace \n", "head")

    result = _run_whitespace_check(
        repository,
        event_name="pull_request",
        head=head,
        push_before=head,
        pull_request_base=base,
    )

    assert result.returncode == 2
    assert "example.txt:1: trailing whitespace." in result.stdout


def test_whitespace_check_handles_a_new_branch_push(tmp_path: Path) -> None:
    repository = _repository(tmp_path)
    head = _commit(repository, "trailing whitespace \n", "first commit")

    result = _run_whitespace_check(
        repository,
        event_name="push",
        head=head,
        push_before="0" * 40,
        pull_request_base="",
    )

    assert result.returncode == 2
    assert "example.txt:1: trailing whitespace." in result.stdout
