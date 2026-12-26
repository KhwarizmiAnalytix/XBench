# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""What is said about the machine and the commit of a run."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from xbench import provenance


def git(folder: Path, *words: str) -> str:
    author = ["-c", "user.name=x", "-c", "user.email=x@example.com"]
    command = ["git", "-C", str(folder), *author, "-c", "commit.gpgsign=false", *words]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


@pytest.mark.skipif(shutil.which("git") is None, reason="git is missing")
def test_the_commit(tmp_path: Path) -> None:
    reference = tmp_path / "reference" / "curves"  # does not exist yet
    assert provenance.commit(reference) == ""
    git(tmp_path, "init")
    assert provenance.commit(reference) == ""  # no commit yet
    (tmp_path / "file").write_text("1", encoding="utf-8")
    git(tmp_path, "add", "file")
    git(tmp_path, "commit", "-m", "x", "--no-verify")
    git(tmp_path, "tag", "-a", "v1", "-m", "x")
    commit = git(tmp_path, "rev-parse", "HEAD")[:12]
    assert provenance.commit(reference) == commit
    (tmp_path / "file.new.json").write_text("1", encoding="utf-8")
    assert provenance.commit(reference) == commit
    (tmp_path / "file").write_text("2", encoding="utf-8")
    assert provenance.commit(reference) == f"{commit}-dirty"


def test_without_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    context = provenance.context("h", tmp_path / "s.json")
    assert (context["cpu"], context["commit"]) == ("h", "")
    assert re.fullmatch(r"\d{4}(-\d\d){2}T\d\d(:\d\d){2}Z", context["date"])
    assert provenance.recorded(context) == context["date"]
    context["commit"] = "abc"
    assert provenance.recorded(context) == f"{context['date']} at abc"


def test_the_host_name() -> None:
    assert re.fullmatch(r".+, \w+ \w+", provenance.host_name())
