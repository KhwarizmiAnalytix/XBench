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
named = os.environ["XBENCH_FILTER"] in "a"
log.write_text("x" * (count + 1))
only = os.environ["XBENCH_VALUES_ONLY"] == "1"
ns = float(times[min(count, len(times) - 1)])
case = {"value": json.loads(value), "samples_ns": [] if only else [ns] * 5}
json.dump({"schema": 1, "suite": "s", "language": language, "environment": "e",
    "optimized": True, "cases": {"a": case} if named else {}},
    open(os.environ["XBENCH_OUTPUT"], "w"))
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


def test_filter(bench: Bench, capsys: pytest.CaptureFixture[str]) -> None:
    bench(*bench.runner("cpp", 1.0))
    bench.accept()
    data = json.loads(bench.reference.read_text(encoding="utf-8"))
    data["cases"]["other"] = {"languages": ["cpp"], "value": 2.0}
    bench.reference.write_text(json.dumps(data), encoding="utf-8")
    bench.new.write_text("{}", encoding="utf-8")
    assert bench(*bench.runner("cpp", 1.0), "--filter", "a") == 0
    assert "whose name contains 'a'" in capsys.readouterr().out
    assert bench.new.exists()  # it may hold differences of the other cases
    assert bench(*bench.runner("cpp", 1.0), "--filter", "zzz") == 2
    assert "no case name contains 'zzz'" in capsys.readouterr().err


def test_times_relative_to_the_first_runner(
    bench: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    bench(*bench.runner("cpp", 1.0, 50), *bench.runner("python", 1.0, 125))
    lines = capsys.readouterr().out.splitlines()
    at = lines.index("time / cpp    python")
    assert lines[at + 1].split() == ["a", "2.50x"]
    bench(*bench.runner("cpp", 1.0, 50))
    assert "time /" not in capsys.readouterr().out


def test_export_json(bench: Bench, tmp_path: Path) -> None:
    output = tmp_path / "out" / "report.json"
    export = ["--export-json", str(output), "--host", "h"]
    bench(*bench.runner("cpp", 1.0, 50), *export)
    bench.accept()
    assert bench(*bench.runner("cpp", 1.5, 60), *export) == 1
    data = json.loads(output.read_text(encoding="utf-8"))
    assert (data["suite"], data["passed"], data["filter"]) == ("s", False, "")
    assert data["context"] == {"cpu": "h"}
    assert [r["language"] for r in data["results"]] == ["cpp"]
    assert data["benchmarks"] == [
        {
            "name": "a/cpp",
            "cpu_time": 60.0,
            "time_unit": "ns",
            "spread": 0.0,
            "reference_cpu_time": 50.0,
        }
    ]
    assert [(c["kind"], c["status"]) for c in data["checks"]] == [
        ("value", "fail"),
        ("speed", "fail"),
    ]
    # A run that fails does not leave the outcome of an earlier one.
    assert bench("--runner", "cpp=/no/such/program", *export) == 2
    assert not output.exists()


def test_compare_a_saved_run(
    bench: Bench, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bench(*bench.runner("cpp", [1.0, 2.0], 50))
    bench.accept()
    report = tmp_path / "report.json"
    runner = bench.runner("cpp", [1.0, 2.5], 50)
    assert bench(*runner, "--export-json", str(report)) == 1
    ran = capsys.readouterr().out
    before = bench.reference.read_text(encoding="utf-8")
    runs = bench.runs("cpp")
    for result in ([str(report)], []):  # the default is the .new.json file
        assert main(["compare", str(bench.reference), *result]) == 1
        out = capsys.readouterr().out
        line = "value[1]: reference 2.0, got 2.5, difference 0.5"
        assert line in out and line in ran
        assert "FAIL: 1 value(s) and 0 speed(s) differ, of 2 checks" in out
    assert bench.runs("cpp") == runs  # nothing ran, nothing was written
    assert bench.reference.read_text(encoding="utf-8") == before
    bench.accept()
    assert main(["compare", str(bench.reference), str(report)]) == 0


def test_compare_without_a_usable_result(
    bench: Bench, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bench(*bench.runner("cpp", 1.0))
    bench.accept()
    assert main(["compare", str(bench.reference)]) == 2
    assert "s.new.json does not exist" in capsys.readouterr().err
    other = tmp_path / "other.json"
    for text in ("{", "[]", '{"schema": 1}', '{"schema": 1, "results": []}'):
        other.write_text(text, encoding="utf-8")
        assert main(["compare", str(bench.reference), str(other)]) == 2
        assert "other.json" in capsys.readouterr().err
    assert main(["compare", str(tmp_path / "none.json"), str(other)]) == 2


def test_export_json_does_not_touch_the_reference(bench: Bench) -> None:
    bench(*bench.runner("cpp", 1.0))
    bench.accept()
    before = bench.reference.read_text(encoding="utf-8")
    export = ["--export-json", str(bench.reference)]
    assert bench(*bench.runner("cpp", 1.0), *export) == 2
    assert bench.reference.read_text(encoding="utf-8") == before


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
