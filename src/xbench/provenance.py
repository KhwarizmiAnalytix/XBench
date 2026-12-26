# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""The machine, the commit and the time of a run: what its numbers depend on."""

from __future__ import annotations

import os
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from xbench.schema import Json


def host_name() -> str:
    """The processor and the system: speeds are only compared between equal ones."""
    cpu = ""
    if sys.platform == "darwin":
        command = ["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"]
        cpu = subprocess.run(command, capture_output=True, text=True).stdout.strip()
    elif sys.platform == "win32":
        cpu = os.environ.get("PROCESSOR_IDENTIFIER", "")
    elif Path("/proc/cpuinfo").exists():
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                cpu = line.partition(":")[2].strip()
                break
    return f"{cpu or 'unknown processor'}, {platform.system()} {platform.machine()}"


def commit(path: Path) -> str:
    """The commit of the repository around ``path``; empty when there is none."""
    folder = path.absolute()
    while not folder.is_dir():
        folder = folder.parent
    command = ["git", "-C", str(folder), "describe", "--always", "--dirty"]
    command += ["--abbrev=12", "--exclude=*"]  # the commit, whatever its tags
    try:
        git = subprocess.run(command, capture_output=True, text=True)
    except OSError:  # there is no git
        return ""
    return git.stdout.strip() if git.returncode == 0 else ""


def context(host: str, reference: Path) -> Json:
    """What a report says about its run, with the names of Google Benchmark."""
    now = datetime.now(timezone.utc)
    return {
        "date": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "commit": commit(reference),
        "cpu": host,
        "num_cpus": os.cpu_count() or 0,
        "system": platform.platform(),
    }


def recorded(run: Json) -> str:
    """The run of a :func:`context`, for the entries that it adds to a reference."""
    return f"{run['date']} at {run['commit']}" if run["commit"] else str(run["date"])
