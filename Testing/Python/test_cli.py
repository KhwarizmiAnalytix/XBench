# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""``xbench run`` with small programs in place of the benchmarks."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from xbench.cli import main

# Writes argv[1] as the value; the time of run number n is the n-th of argv[3:].
PROGRAM = """
import json, os, pathlib, sys
language, value, log, *times = sys.argv[1:]
log = pathlib.Path(log)
count = len(log.read_text()) if log.exists() else 0
log.write_text("x" * (count + 1))
only = os.environ["XBENCH_VALUES_ONLY"] == "1"
ns = float(times[min(count, len(times) - 1)])
json.dump({"schema": 1, "suite": "s", "language": language, "environment": "e",
    "optimized": True, "cases": {"a": {"value": json.loads(value),
    "samples_ns": [] if only else [ns] * 5}}}, open(os.environ["XBENCH_OUTPUT"], "w"))
"""


class Bench:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.reference = folder / "s.json"
        self.new = folder / "s.new.json"
        self.program = folder / "program.py"
        self.program.write_text(PROGRAM, encoding="utf-8")

    def runner(self, language: str, value: Any, *times: float) -> list[str]:
        log = self.folder / f"{language}.log"
        log.unlink(missing_ok=True)
        words: list[object] = [sys.executable, self.program, language]
        words += [json.dumps(value), log]
        words += times or (100.0,)
        command = " ".join(
            f"'{Path(w).as_posix() if isinstance(w, Path) else w}'" for w in words
        )
        return ["--runner", f"{language}={command}"]

    def runs(self, language: str) -> int:
        return len((self.folder / f"{language}.log").read_text(encoding="utf-8"))

    def __call__(self, *options: str) -> int:
        return main(["run", "--reference", str(self.reference), *options])

    def accept(self) -> None:
        self.new.replace(self.reference)


@pytest.fixture
def bench(tmp_path: Path) -> Bench:
    return Bench(tmp_path)


def test_first_run_then_green(bench: Bench, capsys: pytest.CaptureFixture[str]) -> None:
    runners = [*bench.runner("cpp", 1.5), *bench.runner("python", 1.5)]
    assert bench(*runners) == 1
    assert "does not exist yet" in capsys.readouterr().out
    bench.accept()
    assert bench(*runners, "--color", "always") == 0
    assert "\033[32mPASS: 4 checks within tolerance" in capsys.readouterr().out
    assert not bench.new.exists()


def test_a_difference_is_shown_and_written(
    bench: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    bench(*bench.runner("cpp", [1.0, 2.0, 3.0]))
    bench.accept()
    before = bench.reference.read_text(encoding="utf-8")
    capsys.readouterr()
    assert bench(*bench.runner("cpp", [1.5, 2.0, 3.5]), "--color", "always") == 1
    out = capsys.readouterr().out
    assert "\033[31mvalue[0]: reference 1.0, got 1.5" in out
    assert "\033[31mvalue[2]: reference 3.0, got 3.5" in out
    new = json.loads(bench.new.read_text(encoding="utf-8"))
    assert new["cases"]["a"]["value"] == [1.5, 2.0, 3.5]
    assert bench.reference.read_text(encoding="utf-8") == before
    # Once the values are right again, the file with the wrong ones goes away.
    assert bench(*bench.runner("cpp", [1.0, 2.0, 3.0])) == 0
    assert not bench.new.exists()


def test_a_slow_process_is_measured_again(bench: Bench) -> None:
    bench(*bench.runner("cpp", 1.0))
    bench.accept()
    assert bench(*bench.runner("cpp", 1.0)) == 0
    assert bench.runs("cpp") == 1
    assert bench(*bench.runner("cpp", 1.0, 130, 101, 99)) == 0  # one odd process
    assert bench.runs("cpp") == 3
    assert bench(*bench.runner("cpp", 1.0, 130, 131, 129)) == 1  # slower code
    new = json.loads(bench.new.read_text(encoding="utf-8"))
    (machine,) = new["speed"].values()
    assert machine["cpp"]["cpu_time_ns"] == {"a": 130.0}


def test_values_only(bench: Bench) -> None:
    bench(*bench.runner("cpp", 1.0))
    bench.accept()
    assert bench(*bench.runner("cpp", 1.0, 900), "--values-only") == 0
    assert bench.runs("cpp") == 1


def test_a_failing_program(bench: Bench, capsys: pytest.CaptureFixture[str]) -> None:
    broken = f"java='{Path(sys.executable).as_posix()}' -c 'raise SystemExit(3)'"
    status = bench(*bench.runner("cpp", 1.0), "--runner", broken)
    assert status == 2
    assert "java: the runner exited with status 3" in capsys.readouterr().err
    assert not bench.new.exists()


def test_a_program_that_does_not_exist(bench: Bench) -> None:
    assert bench("--runner", "cpp=/no/such/program") == 2


def test_a_reference_that_is_not_json(
    bench: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    bench.reference.write_text("{", encoding="utf-8")
    assert bench(*bench.runner("cpp", 1.0)) == 2
    assert "s.json" in capsys.readouterr().err
