# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""``xbench`` with a reference folder: one file per case and language."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from xbench.cli import main
from xbench.compare import SchemaError
from xbench.folder import case_path

# Writes the cases of argv[2], name -> [value, nanoseconds], that the filter leaves.
PROGRAM = """
import json, os, pathlib, sys
language, cases = sys.argv[1], json.loads(pathlib.Path(sys.argv[2]).read_text())
only = os.environ["XBENCH_VALUES_ONLY"] == "1"
json.dump({"schema": 1, "suite": "s", "language": language, "environment": "e",
    "optimized": True, "cases": {
        name: {"value": value, "samples_ns": [] if only else [ns] * 5}
        for name, (value, ns) in cases.items() if os.environ["XBENCH_FILTER"] in name
    }}, open(os.environ["XBENCH_OUTPUT"], "w"))
"""

Cases = dict[str, tuple[Any, float]]
CASES: Cases = {"day/A": (1.5, 100.0), "day/B": ([1, 2], 200.0)}


class Bench:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.reference = folder / "reference"
        (folder / "program.py").write_text(PROGRAM, encoding="utf-8")

    def __call__(self, runs: dict[str, Cases], *options: str) -> int:
        words = ["run", "--reference", str(self.reference), "--host", "m", *options]
        for language, cases in runs.items():
            data = self.folder / f"{language}.txt"
            data.write_text(json.dumps(cases), encoding="utf-8")
            command: list[str | Path] = [
                sys.executable,
                self.folder / "program.py",
                language,
                data,
            ]
            quoted = " ".join(f"'{Path(w).as_posix()}'" for w in command)
            words += ["--runner", f"{language}={quoted}"]
        return main(words)

    def accept(self, *options: str) -> None:
        assert main(["accept", str(self.reference), *options]) == 0

    def files(self) -> list[str]:
        root = self.reference
        return sorted(p.relative_to(root).as_posix() for p in root.rglob("*.json"))

    def read(self, name: str) -> Any:
        return json.loads((self.reference / name).read_text(encoding="utf-8"))


@pytest.fixture
def bench(tmp_path: Path) -> Bench:
    return Bench(tmp_path)


@pytest.fixture
def accepted(bench: Bench) -> Bench:
    bench({"cpp": CASES, "python": {"day/A": (1.5, 900.0)}})
    bench.accept()
    return bench


def test_a_file_per_case_and_language(
    bench: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    runs = {"cpp": CASES, "python": {"day/A": (1.5, 900.0)}}
    assert bench(runs) == 1
    assert "xbench accept" in capsys.readouterr().out
    names = ["cpp/day/A", "cpp/day/B", "python/day/A"]
    assert bench.files() == [f"{name}.new.json" for name in names]
    bench.accept()
    assert bench.files() == [f"{name}.json" for name in names]
    assert bench.read("python/day/A.json") == {
        "schema": 1,
        "suite": "s",
        "case": "day/A",
        "language": "python",
        "tolerance": {"absolute": 1e-15, "relative": 1e-12, "speed": 0.1},
        "value": 1.5,
        "speed": {"m": {"environment": "e", "cpu_time_ns": 900.0}},
    }
    assert bench(runs) == 0
    assert "PASS: 6 checks within tolerance" in capsys.readouterr().out
    assert bench.files() == [f"{name}.json" for name in names]


def test_only_the_file_that_differs_is_written(accepted: Bench) -> None:
    changed = {**CASES, "day/B": ([1, 3], 200.0)}
    same = {"day/A": (1.5, 900.0)}
    assert accepted({"cpp": changed, "python": same}) == 1
    new = [f for f in accepted.files() if f.endswith(".new.json")]
    assert new == ["cpp/day/B.new.json"]
    assert accepted.read(new[0])["value"] == [1, 3]
    # The next run that agrees removes it; one of some cases does not.
    assert accepted({"cpp": CASES}, "--filter", "A") == 0
    assert "cpp/day/B.new.json" in accepted.files()
    assert accepted({"cpp": CASES}) == 0
    assert "cpp/day/B.new.json" not in accepted.files()


def test_each_language_has_its_own_value(accepted: Bench) -> None:
    assert accepted({"cpp": CASES, "python": {"day/A": (1.6, 900.0)}}) == 1
    accepted.accept()
    assert accepted({"cpp": CASES, "python": {"day/A": (1.6, 900.0)}}) == 0
    assert accepted.read("cpp/day/A.json")["value"] == 1.5


def test_a_file_has_its_own_tolerance(accepted: Bench) -> None:
    path = accepted.reference / "cpp/day/A.json"
    data = accepted.read("cpp/day/A.json")
    data["tolerance"]["absolute"] = 0.2
    path.write_text(json.dumps(data), encoding="utf-8")
    assert accepted({"cpp": {**CASES, "day/A": (1.6, 100.0)}}) == 0
    assert accepted({"cpp": {**CASES, "day/A": (1.6, 150.0)}}) == 1
    new = accepted.read("cpp/day/A.new.json")
    assert (new["value"], new["tolerance"]["absolute"]) == (1.5, 0.2)
    assert new["speed"]["m"]["cpu_time_ns"] == 150.0


def test_speeds_of_another_machine_are_kept(accepted: Bench) -> None:
    assert accepted({"cpp": CASES}, "--host", "other") == 0
    accepted.accept("--filter", "day/A")
    assert set(accepted.read("cpp/day/A.json")["speed"]) == {"m", "other"}
    assert set(accepted.read("cpp/day/B.json")["speed"]) == {"m"}


def test_a_lost_case_fails_and_names_its_file(
    accepted: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    capsys.readouterr()
    assert accepted({"cpp": {"day/A": CASES["day/A"]}}) == 1
    out = capsys.readouterr().out
    assert "cpp no longer runs this case" in out
    assert str(Path("cpp/day/B.json")) in out


def test_compare(accepted: Bench, capsys: pytest.CaptureFixture[str]) -> None:
    reference = str(accepted.reference)
    assert main(["compare", reference]) == 2
    report = str(accepted.folder / "report.json")
    accepted({"cpp": {**CASES, "day/A": (1.7, 100.0)}}, "--export-json", report)
    capsys.readouterr()
    for result in ([], [report]):
        assert main(["compare", reference, *result, "--host", "m"]) == 1
        out = capsys.readouterr().out
        assert "machine: m" in out
        assert "value: reference 1.5, got 1.7" in out
        assert "FAIL: 1 value(s) and 0 speed(s) differ" in out
    accepted.accept()
    assert main(["compare", reference, reference]) == 0


def test_a_bad_file_is_refused(
    accepted: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    path = accepted.reference / "cpp/day/A.json"
    path.rename(path.with_name("C.json"))
    assert accepted({"cpp": CASES}) == 2
    assert "not its own" in capsys.readouterr().err
    path.with_name("C.json").write_text("{", encoding="utf-8")
    assert accepted({"cpp": CASES}) == 2


def test_file_names(bench: Bench) -> None:
    assert case_path(Path("r"), "cpp", "a:b/c?") == Path("r/cpp/a%3Ab/c%3F.json")
    assert case_path(Path("r"), "cpp", "a.new") == Path("r/cpp/a%2Enew.json")
    for name in ("", "../a", "a//b", "/a"):
        with pytest.raises(SchemaError):
            case_path(Path("r"), "cpp", name)
    assert bench({"cpp": {"a": (1, 1.0), "A": (2, 1.0)}}) == 2


def test_accept_a_single_file(tmp_path: Path) -> None:
    (tmp_path / "s.new.json").write_text("{}", encoding="utf-8")
    assert main(["accept", str(tmp_path / "s.json")]) == 0
    assert (tmp_path / "s.json").exists()
