# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""``xbench run`` with small programs in place of the benchmarks."""

from __future__ import annotations

import json
import os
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


# A report whose only result is not one.
REPORT = '{"schema": 1, "context": {"cpu": "h"}, "filter": "", "results": [3]}'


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
    context = data["context"]
    assert context["cpu"] == "h" and context["num_cpus"] > 0
    assert set(context) == {"date", "commit", "cpu", "num_cpus", "system"}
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
    for text in ("{", "[]", '{"schema": 1}', '{"schema": 1, "results": []}', REPORT):
        other.write_text(text, encoding="utf-8")
        assert main(["compare", str(bench.reference), str(other)]) == 2
        assert "other.json" in capsys.readouterr().err
    assert main(["compare", str(tmp_path / "none.json"), str(other)]) == 2


def test_no_output_over_the_reference(bench: Bench, tmp_path: Path) -> None:
    bench(*bench.runner("cpp", 1.0))
    bench.accept()
    before = bench.reference.read_text(encoding="utf-8")
    link = tmp_path / "link.json"
    try:
        link.symlink_to(bench.reference)
    except OSError:  # Windows without the right to make one
        link = bench.reference
    other = str(tmp_path / "other.json")
    for options in (
        ["--export-json", str(bench.reference)],
        ["--export-json", str(link)],
        ["--export-json", str(bench.new)],
        ["--output", str(bench.reference)],
        ["--output", str(link)],
        ["--output", other, "--export-json", other],
        ["--junit", str(bench.reference)],
        ["--junit", str(bench.new)],
        ["--junit", other, "--export-json", other],
    ):
        assert bench(*bench.runner("cpp", 2.0), *options) == 2
        assert bench.reference.read_text(encoding="utf-8") == before
        assert not bench.new.exists()
    bench.new.write_text(before, encoding="utf-8")
    for path in (bench.reference, bench.new):
        assert main(["compare", str(bench.reference), "--junit", str(path)]) == 2
        assert path.read_text(encoding="utf-8") == before


def test_a_boolean_is_not_an_integer(bench: Bench) -> None:
    bench(*bench.runner("cpp", [True]))
    bench.accept()
    assert bench(*bench.runner("cpp", [1]), "--values-only") == 1
    new = json.loads(bench.new.read_text(encoding="utf-8"))
    assert json.dumps(new["cases"]["a"]["value"]) == "[1]"


def test_a_filtered_run_keeps_the_other_cases_of_the_new_file(bench: Bench) -> None:
    bench(*bench.runner("cpp", 1.0))
    bench.accept()
    data = json.loads(bench.reference.read_text(encoding="utf-8"))
    data["cases"]["other"] = {"languages": ["cpp"], "value": 2.0}
    bench.reference.write_text(json.dumps(data), encoding="utf-8")
    # An earlier run in which both cases differ.
    data["cases"]["a"]["value"], data["cases"]["other"]["value"] = 1.5, 2.5
    bench.new.write_text(json.dumps(data), encoding="utf-8")
    old = bench.new.stat().st_mtime - 100
    os.utime(bench.new, (old, old))

    def values() -> dict[str, float]:
        new = json.loads(bench.new.read_text(encoding="utf-8"))
        return {name: case["value"] for name, case in new["cases"].items()}

    assert bench(*bench.runner("cpp", 3.0), "--filter", "a") == 1
    assert values() == {"a": 3.0, "other": 2.5}
    assert bench(*bench.runner("cpp", 1.0), "--filter", "a") == 0
    assert values() == {"a": 1.0, "other": 2.5}
    assert bench.new.stat().st_mtime == pytest.approx(old)  # as old as "other"
    # Without other differences, nothing is left to accept.
    data["cases"]["other"]["value"] = 2.0
    bench.new.write_text(json.dumps(data), encoding="utf-8")
    assert bench(*bench.runner("cpp", 1.0), "--filter", "a") == 0
    assert not bench.new.exists()


def test_a_diff_beside_the_new_file(bench: Bench) -> None:
    path = bench.folder / "s.diff.json"
    assert bench(*bench.runner("cpp", 1.0)) == 1
    assert not path.exists()  # there is no reference yet
    bench.accept()
    data = json.loads(bench.reference.read_text(encoding="utf-8"))
    data["cases"]["b"] = {"languages": ["java"], "value": 2.0}
    bench.reference.write_text(json.dumps(data), encoding="utf-8")

    def shown() -> dict[str, Any]:
        found: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return found

    def places() -> list[str]:
        every = [change["path"] for change in shown()["changes"]]
        return [place for place in every if not place.endswith("recorded")]

    assert bench(*bench.runner("cpp", 1.5)) == 1
    assert (shown()["reference"], shown()["new"]) == ("s.json", "s.new.json")
    assert places() == ["cases.a.value"]
    (text,) = shown()["outside_tolerance"]["a"]
    assert text.startswith("cpp: value: reference 1.0, got 1.5")
    # A run of some cases keeps what the earlier one found of the others.
    new = json.loads(bench.new.read_text(encoding="utf-8"))
    new["cases"]["b"]["value"] = 2.5
    bench.new.write_text(json.dumps(new), encoding="utf-8")
    path.write_text(json.dumps({"outside_tolerance": {"a": ["old"], "b": ["kept"]}}))
    assert bench(*bench.runner("cpp", 1.25), "--filter", "a") == 1
    assert places() == ["cases.a.value", "cases.b.value"]
    assert shown()["outside_tolerance"]["b"] == ["kept"]
    assert "got 1.25" in shown()["outside_tolerance"]["a"][0]
    bench.new.unlink()
    # Nothing differs any more, or it is accepted.
    assert bench(*bench.runner("cpp", 1.0)) == 0
    assert not path.exists()
    assert bench(*bench.runner("cpp", 1.5)) == 1
    assert main(["accept", str(bench.reference)]) == 0
    assert not path.exists()
    # A given value has a diff, but no new file.
    data = json.loads(bench.reference.read_text(encoding="utf-8"))
    data["cases"]["a"]["source"] = "a paper"
    bench.reference.write_text(json.dumps(data), encoding="utf-8")
    assert bench(*bench.runner("cpp", 1.75)) == 1
    assert not bench.new.exists() and "new" not in shown()
    assert places() == ["cases.a.value"]


def test_accept_checks_a_single_file(
    bench: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    bench(*bench.runner("cpp", 1.0))
    bench.accept()
    before = bench.reference.read_text(encoding="utf-8")
    data = json.loads(before)
    for text in ("{", "{}", json.dumps({**data, "suite": "other"})):
        bench.new.write_text(text, encoding="utf-8")
        assert main(["accept", str(bench.reference)]) == 2
        assert "s.new.json" in capsys.readouterr().err
        assert bench.reference.read_text(encoding="utf-8") == before
    bench.new.write_text(json.dumps({**data, "cases": {}}), encoding="utf-8")
    assert main(["accept", str(bench.reference), "--dry-run"]) == 0
    assert "s.new.json drops a" in capsys.readouterr().out


def test_a_speed_of_zero_is_not_recorded(
    bench: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    assert bench(*bench.runner("cpp", 1.0, 0)) == 1
    assert "raise --min-time-ms" in capsys.readouterr().out
    bench.accept()
    assert json.loads(bench.reference.read_text(encoding="utf-8"))["speed"] == {}
    assert bench(*bench.runner("cpp", 1.0, 100)) == 0


def test_a_faster_program_passes_and_gives_a_candidate(
    bench: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    bench(*bench.runner("cpp", 1.0))
    bench.accept()
    capsys.readouterr()
    assert bench(*bench.runner("cpp", 1.0, 50)) == 0
    assert bench.runs("cpp") == 3  # a new reference does not rest on one process
    out = capsys.readouterr().out
    assert "IMPROVED  a  cpp  speed  50 ns" in out
    assert "PASS: 1 checks within tolerance, 1 improved" in out
    (machine,) = json.loads(bench.new.read_text(encoding="utf-8"))["speed"].values()
    assert machine["cpp"]["cpu_time_ns"] == {"a": 50.0}
    assert bench(*bench.runner("cpp", 1.0, 50), "--fail-on-improvement") == 1
    compare = ["compare", str(bench.reference)]
    assert main(compare) == 0
    assert main([*compare, "--fail-on-improvement"]) == 1


def test_context_and_tolerance_of_a_first_run(bench: Bench) -> None:
    options = ["--context", "threads=8", "--context", "blas=a=b"]
    options += ["--tolerance", "speed=0.5", "--tolerance", "ulps=2"]
    bench(*bench.runner("cpp", 1.0), *options)
    bench.accept()
    data = json.loads(bench.reference.read_text(encoding="utf-8"))
    assert data["cases"]["a"]["tolerance"] == {"speed": 0.5, "ulps": 2.0}
    (machine,) = data["speed"].values()
    assert machine["cpp"]["context"] == {"threads": "8", "blas": "a=b"}
    assert bench(*bench.runner("cpp", 1.0, 140)) == 0


@pytest.mark.parametrize(
    "words",
    [
        ["--tolerance", "speed"],
        ["--tolerance", "speed=fast"],
        ["--tolerance", "speed=-1"],
        ["--tolerance", "heat=1"],
        ["--context", "threads"],
    ],
)
def test_a_bad_option(bench: Bench, words: list[str]) -> None:
    with pytest.raises(SystemExit) as error:
        bench(*bench.runner("cpp", 1.0), *words)
    assert error.value.code == 2


def test_junit_and_github(
    bench: Bench,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    summary, junit = tmp_path / "summary.md", tmp_path / "out" / "junit.xml"
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    tell = ["--junit", str(junit), "--github"]
    bench(*bench.runner("cpp", 1.0))
    bench.accept()
    capsys.readouterr()
    assert bench(*bench.runner("cpp", 1.5), *tell) == 1
    assert "::error title=s%3A a%2C cpp::value: reference" in capsys.readouterr().out
    assert summary.read_text(encoding="utf-8").startswith("### xbench: s")
    assert 'failures="1" errors="0"' in junit.read_text(encoding="utf-8")
    # A server must see a program that fails, too.
    broken = f"java='{Path(sys.executable).as_posix()}' -c 'raise SystemExit(3)'"
    assert bench(*bench.runner("cpp", 1.0), "--runner", broken, *tell) == 2
    assert "::error title=s%3A java::the runner exited" in capsys.readouterr().out
    assert 'name="s.java" tests="1" failures="0" errors="1"' in junit.read_text(
        encoding="utf-8"
    )
    # Nor may it see the outcome of an earlier run.
    bench.reference.write_text("{", encoding="utf-8")
    assert bench(*bench.runner("cpp", 1.0), *tell) == 2
    assert not junit.exists()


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


def test_a_repeated_run_must_time_the_same_cases(
    bench: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    text = PROGRAM.replace('{"a": case} if named', '{"a": case} if not count')
    assert text != PROGRAM
    bench.program.write_text(text, encoding="utf-8")
    assert bench(*bench.runner("cpp", 1.0)) == 2
    assert "cpp: another run measured other cases" in capsys.readouterr().err
    assert not bench.new.exists()
