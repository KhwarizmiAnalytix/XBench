# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""``xbench`` with a reference folder: one file per case and language."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

import pytest

from xbench import folder as reference_folder, provenance, schema
from xbench.cli import main
from xbench.compare import Run
from xbench.folder import case_path, timing_path
from xbench.schema import new_reference, SchemaError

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

    def timing(self, case: str, platform: str = "m", device: str = "cpu") -> Any:
        path = timing_path(self.reference, "cpp", case, platform, device)
        return json.loads(path.read_text(encoding="utf-8"))

    def change(self, name: str, **fields: Any) -> None:
        data = {**self.read(name), **fields}
        (self.reference / name).write_text(json.dumps(data), encoding="utf-8")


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
    expected = [f"{name}.new.json" for name in names]
    expected += [
        "cpp/day/A_cpu_m.new.json",
        "cpp/day/B_cpu_m.new.json",
        "python/day/A_cpu_m.new.json",
    ]
    assert bench.files() == sorted(expected)
    bench.accept()
    expected = [f"{name}.json" for name in names]
    expected += [
        "cpp/day/A_cpu_m.json",
        "cpp/day/B_cpu_m.json",
        "python/day/A_cpu_m.json",
    ]
    assert bench.files() == sorted(expected)
    data = bench.read("python/day/A.json")
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT[\d:]{8}Z", data["recorded"])
    data.pop("recorded")
    assert data == {
        "schema": 1,
        "suite": "s",
        "case": "day/A",
        "language": "python",
        "tolerance": {"absolute": 1e-15, "relative": 1e-12, "speed": 0.1},
        "value": 1.5,
    }
    timing = bench.read("python/day/A_cpu_m.json")
    assert timing["timings"] == {"cpu_time_ns": 900.0}
    assert timing["environment"] == "e"
    assert bench(runs) == 0
    assert "PASS: 6 checks within tolerance" in capsys.readouterr().out
    assert bench.files() == sorted(expected)


def test_only_the_file_that_differs_is_written(accepted: Bench) -> None:
    changed = {**CASES, "day/B": ([1, 3], 200.0)}
    same = {"day/A": (1.5, 900.0)}
    assert accepted({"cpp": changed, "python": same}) == 1
    new = [f for f in accepted.files() if f.endswith(".new.json")]
    assert new == ["cpp/day/B.new.json"]
    assert accepted.read(new[0])["value"] == [1, 3]
    # The next run of the case that agrees removes it; one of other cases does not.
    assert accepted({"cpp": CASES}, "--filter", "A") == 0
    assert "cpp/day/B.new.json" in accepted.files()
    assert accepted({"cpp": CASES}, "--filter", "B") == 0
    assert "cpp/day/B.new.json" not in accepted.files()


def test_a_diff_shows_what_a_new_file_changes(accepted: Bench) -> None:
    changed = {"day/A": (1.5, 150.0), "day/B": ([1, 3, 4], 200.0)}
    assert accepted({"cpp": changed}) == 1
    names = [f for f in accepted.files() if f.endswith(".diff.json")]
    assert names == ["cpp/day/A_cpu_m.diff.json", "cpp/day/B.diff.json"]
    timing = accepted.read(names[0])
    assert timing.pop("outside_tolerance")[0].startswith("speed: slower: 150 ns")
    amounts = {"reference": 100.0, "new": 150.0, "difference": 50.0, "relative": 0.5}
    # The time of the run differs too when the clock moved on between the runs.
    moved = [c for c in timing.pop("changes") if c["path"] != "recorded"]
    assert moved == [
        {"path": "timings.cpu_time_ns", **amounts},
        {"path": "previous", "new": {"cpu_time_ns": 100.0}},
    ]
    assert timing == {
        "kind": "diff",
        "schema": 1,
        "suite": "s",
        "case": "day/A",
        "language": "cpp",
        "platform": "m",
        "device": "cpu",
        "reference": "A_cpu_m.json",
        "new": "A_cpu_m.new.json",
    }
    value = accepted.read(names[1])
    assert value["outside_tolerance"] == [
        "value: reference has 2 items, got 3",
        "value[1]: reference 2, got 3",
    ]
    assert [c for c in value["changes"] if c["path"] != "recorded"] == [
        {
            "path": "value[1]",
            "reference": 2,
            "new": 3,
            "difference": 1,
            "relative": 0.5,
        },
        {"path": "value[2]", "new": 4},
    ]
    # They are not part of the reference, and go with the new files.
    assert main(["compare", str(accepted.reference)]) == 1
    accepted.accept("--filter", "day/A")
    assert names[0] not in accepted.files() and names[1] in accepted.files()
    assert accepted({"cpp": {**CASES, "day/A": (1.5, 150.0)}}) == 0
    assert not [f for f in accepted.files() if f.endswith((".new.json", ".diff.json"))]


def test_a_given_value_has_a_diff_but_no_new_file(accepted: Bench) -> None:
    accepted.change("cpp/day/A.json", source="a paper")
    assert accepted({"cpp": {**CASES, "day/A": (1.75, 100.0)}}) == 1
    assert "cpp/day/A.new.json" not in accepted.files()
    shown = accepted.read("cpp/day/A.diff.json")
    assert "new" not in shown
    assert [(c["path"], c["reference"], c["new"]) for c in shown["changes"]] == [
        ("value", 1.5, 1.75)
    ]
    assert accepted({"cpp": CASES}) == 0
    assert "cpp/day/A.diff.json" not in accepted.files()


def test_a_diff_beside_the_output(accepted: Bench, tmp_path: Path) -> None:
    before = accepted.files()
    out = tmp_path / "out"
    changed = {**CASES, "day/B": ([1, 3], 200.0)}
    assert accepted({"cpp": changed}, "--output", str(out)) == 1
    assert (out / "cpp/day/B.new.json").exists()
    assert (out / "cpp/day/B.diff.json").exists()
    assert accepted.files() == before


def test_languages_must_agree(
    accepted: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    other = {"cpp": CASES, "python": {"day/A": (1.6, 900.0)}}
    assert accepted(other) == 1
    accepted.accept()
    assert accepted.read("cpp/day/A.json")["value"] == 1.5
    # Each matches its own reference now, but the binding still changes the value.
    capsys.readouterr()
    assert accepted(other) == 1
    out = capsys.readouterr().out
    assert "differs from cpp in this run" in out
    assert "value: cpp 1.5, got 1.6, difference 0.1" in out
    assert "New values" not in out  # there is nothing to accept
    assert accepted({"python": other["python"]}) == 0
    capsys.readouterr()
    assert main(["compare", str(accepted.reference), str(accepted.reference)]) == 1
    assert "value: cpp 1.5, got 1.6" in capsys.readouterr().out
    accepted.change("python/day/A.json", independent=True)
    assert accepted(other) == 0


def test_a_binding_has_its_own_tolerance(accepted: Bench) -> None:
    near = {"cpp": CASES, "python": {"day/A": (1.5 + 1e-9, 900.0)}}
    assert accepted(near) == 1
    accepted.accept()
    assert accepted(near) == 1
    tolerance = {**accepted.read("python/day/A.json")["tolerance"], "relative": 1e-6}
    accepted.change("python/day/A.json", tolerance=tolerance)
    assert accepted(near) == 0


def test_a_file_has_its_own_tolerance(accepted: Bench) -> None:
    tolerance = {**accepted.read("cpp/day/A.json")["tolerance"], "absolute": 0.2}
    accepted.change("cpp/day/A.json", tolerance=tolerance)
    assert accepted({"cpp": {**CASES, "day/A": (1.6, 100.0)}}) == 0
    assert accepted({"cpp": {**CASES, "day/A": (1.6, 150.0)}}) == 1
    new = accepted.read("cpp/day/A_cpu_m.new.json")
    assert new["timings"]["cpu_time_ns"] == 150.0
    assert "cpp/day/A.new.json" not in accepted.files()


def test_speeds_of_another_machine_are_kept(accepted: Bench) -> None:
    assert accepted({"cpp": CASES}, "--host", "other") == 0
    accepted.accept("--filter", "day/A")
    speeds = reference_folder.read(accepted.reference)["cpp"]["speed"]
    assert set(speeds) == {"m", "other"}
    assert set(speeds["m"]["cpp"]["cpu_time_ns"]) == {"day/A", "day/B"}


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
    # The folder also has the value of python, which did not run.
    for result, count in ([], 2), ([report], 1):
        assert main(["compare", reference, *result, "--host", "m"]) == 1
        out = capsys.readouterr().out
        assert "machine: m" in out
        assert "value: reference 1.5, got 1.7" in out
        assert f"FAIL: {count} value(s) and 0 speed(s) differ" in out
    assert main(["compare", reference, reference]) == 0
    accepted.accept()
    assert main(["compare", reference, reference]) == 1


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
    assert case_path(Path("r"), "cpp", "a.diff") == Path("r/cpp/a%2Ediff.json")
    assert timing_path(Path("r"), "cpp", "a/b", "GPU / 1", "gpu") == Path(
        "r/cpp/a/b_gpu_GPU %2F 1.json"
    )
    for name in ("", "../a", "a//b", "/a"):
        with pytest.raises(SchemaError):
            case_path(Path("r"), "cpp", name)
    assert bench({"cpp": {"a": (1, 1.0), "A": (2, 1.0)}}) == 2


def test_gpu_timing_is_separate_from_regression(accepted: Bench) -> None:
    path = timing_path(accepted.reference, "cpp", "day/A", "m", "gpu")
    path.write_text(
        json.dumps(
            {
                "kind": "timing",
                "schema": 1,
                "suite": "s",
                "case": "day/A",
                "language": "cpp",
                "platform": "m",
                "device": "gpu",
                "environment": "e",
                "timings": {"gpu_time_ns": 25.0},
            }
        ),
        encoding="utf-8",
    )
    reference = reference_folder.read(accepted.reference)["cpp"]
    assert "speed" not in accepted.read("cpp/day/A.json")
    assert reference["speed"]["m"]["cpp"]["gpu_time_ns"]["day/A"] == 25.0


def test_gpu_timing_change_writes_only_a_gpu_sidecar(accepted: Bench) -> None:
    reference = reference_folder.read(accepted.reference)
    reference["cpp"]["tolerance"]["gpu_time"] = 0.1
    result = {
        "suite": "s",
        "language": "cpp",
        "environment": "e",
        "optimized": True,
        "cases": {
            "day/A": {
                "value": 1.5,
                "samples_ns": [100.0] * 5,
                "measures": {"gpu_time_ns": [25.0] * 5},
            }
        },
    }
    compared = reference_folder.compare(
        accepted.reference, reference, [result], Run("m")
    )
    new = reference_folder.write_new(accepted.reference, compared, [result], "m")
    gpu_path = timing_path(accepted.reference, "cpp", "day/A", "m", "gpu", ".new.json")
    assert list(new) == [gpu_path]
    assert json.loads(gpu_path.read_text(encoding="utf-8"))["timings"] == {
        "gpu_time_ns": 25.0
    }
    assert "cpp/day/A.new.json" not in accepted.files()


def test_bad_timing_is_rejected(
    accepted: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    path = timing_path(accepted.reference, "cpp", "day/A", "m", "cpu")
    data = accepted.read("cpp/day/A_cpu_m.json")
    data["timings"]["cpu_time_ns"] = 0
    path.write_text(json.dumps(data), encoding="utf-8")
    assert accepted({"cpp": CASES}) == 2
    assert f"{path}: timings.cpu_time_ns must be" in capsys.readouterr().err


def test_accept_a_single_file(tmp_path: Path) -> None:
    new = tmp_path / "s.new.json"
    new.write_text(json.dumps(new_reference("s")), encoding="utf-8")
    assert main(["accept", str(tmp_path / "s.json")]) == 0
    assert (tmp_path / "s.json").exists() and not new.exists()


CHANGED: Cases = {"day/A": (2.5, 100.0), "day/B": ([1, 3], 200.0)}


def contents(bench: Bench) -> dict[str, str]:
    root = bench.reference
    return {name: (root / name).read_text(encoding="utf-8") for name in bench.files()}


@pytest.mark.parametrize(
    "change",
    [
        "{",
        {"value": float("nan")},
        {"suite": "other"},
        {"language": "java"},
        {"case": "day/A"},
        {"speed": []},
    ],
)
def test_accept_changes_nothing_when_a_new_file_is_bad(
    accepted: Bench, change: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    accepted({"cpp": CHANGED})
    path = accepted.reference / "cpp/day/B.new.json"
    if not isinstance(change, str):
        change = json.dumps({**accepted.read("cpp/day/B.new.json"), **change})
    path.write_text(change, encoding="utf-8")
    before = contents(accepted)
    for options in ([], ["--dry-run"]):
        assert main(["accept", str(accepted.reference), *options]) == 2
        assert str(accepted.reference) in capsys.readouterr().err
        assert contents(accepted) == before
    # The good one can still be accepted alone.
    accepted.accept("--filter", "day/A")
    assert accepted.read("cpp/day/A.json")["value"] == 2.5


def test_accept_dry_run(accepted: Bench, capsys: pytest.CaptureFixture[str]) -> None:
    accepted({"cpp": CHANGED})
    before = contents(accepted)
    capsys.readouterr()
    accepted.accept("--dry-run")
    out = capsys.readouterr().out
    assert str(Path("cpp/day/A.new.json")) in out
    assert "2 file(s) can be accepted; nothing was changed" in out
    assert contents(accepted) == before


def test_accept_moves_every_file_back_when_one_fails(
    accepted: Bench,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # day/C has no reference yet, and is moved before the one that fails.
    accepted({"cpp": {**CHANGED, "day/C": (3.5, 100.0), "day/D": (1, 100.0)}})
    before = contents(accepted)
    move = Path.replace

    def fail_on_d(self: Path, target: Path) -> Path:
        if self.name == "D.new.json":
            raise PermissionError(13, "Permission denied", str(self))
        return move(self, target)

    monkeypatch.setattr(Path, "replace", fail_on_d)
    assert main(["accept", str(accepted.reference)]) == 2
    err = capsys.readouterr().err
    assert "Permission denied" in err and "nothing was accepted" in err
    assert contents(accepted) == before


def test_accept_refuses_names_that_differ_in_case(
    accepted: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    accepted({"cpp": {"day/a": (1.5, 100.0)}})
    assert main(["accept", str(accepted.reference)]) == 2
    assert "differ only in upper case" in capsys.readouterr().err


def test_accept_warns_when_the_reference_is_newer(
    accepted: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    accepted({"cpp": {**CASES, "day/A": (2.5, 100.0)}})
    accepted.accept("--dry-run")
    assert "note:" not in capsys.readouterr().out.splitlines()[-2]
    new = accepted.reference / "cpp/day/A.new.json"
    later = new.stat().st_mtime + 10
    os.utime(accepted.reference / "cpp/day/A.json", (later, later))
    accepted.accept("--dry-run")
    assert f"note: {new} is older than" in capsys.readouterr().out


def test_accept_warns_when_the_new_files_come_from_several_runs(
    accepted: Bench,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for run, case in enumerate(("day/A", "day/B")):
        monkeypatch.setattr(provenance, "recorded", lambda _, run=run: f"run {run}")
        accepted({"cpp": CHANGED}, "--filter", case)
    capsys.readouterr()
    accepted.accept("--dry-run", "--filter", "day/A")
    assert "note:" not in capsys.readouterr().out
    accepted.accept()
    out = capsys.readouterr().out
    assert "note: the new values come from 2 runs, from run 0 to run 1" in out


def test_a_new_file_keeps_what_the_run_does_not_change(accepted: Bench) -> None:
    accepted({"cpp": CASES}, "--host", "other", "--context", "threads=8")
    accepted.accept()
    name = "cpp/day/A.json"
    accepted.change(name, comment="by hand", compare="norm", source="a paper")
    before = accepted.read(name)
    assert accepted({"cpp": {**CASES, "day/A": (1.5, 200.0)}}) == 1
    after = accepted.read("cpp/day/A_cpu_m.new.json")
    assert after["timings"]["cpu_time_ns"] == 200.0
    assert "context" not in after
    assert accepted.read("cpp/day/A_cpu_other.json")["context"] == {"threads": "8"}
    assert accepted.read(name) == before
    assert "speed" not in after and "value" not in after


def test_a_lost_measure_leaves_the_file(accepted: Bench) -> None:
    name = "cpp/day/A.json"
    data = accepted.read(name)
    timing = accepted.read("cpp/day/A_cpu_m.json")
    timing["timings"]["allocations"] = 3
    tolerance = {**data["tolerance"], "allocations": 0}
    accepted.change(name, tolerance=tolerance)
    (accepted.reference / "cpp/day/A_cpu_m.json").write_text(
        json.dumps(timing), encoding="utf-8"
    )
    assert accepted({"cpp": CASES}) == 1
    assert "allocations" not in accepted.read("cpp/day/A_cpu_m.new.json")["timings"]
    accepted.accept()
    assert accepted({"cpp": CASES}) == 0


def test_each_file_is_read_once(
    accepted: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    accepted({"cpp": CASES}, "--host", "other")
    accepted.accept()
    paths: list[Path] = []
    expected = [accepted.reference / f for f in accepted.files()]
    read_json = schema.read_json

    def count(path: Path) -> Any:
        paths.append(path)
        return read_json(path)

    monkeypatch.setattr(schema, "read_json", count)
    assert accepted({"cpp": CHANGED}, "--retries", "0") == 1
    files = [p for p in paths if accepted.reference in p.parents]
    assert sorted(files) == sorted(expected)


def test_no_output_among_the_references(
    accepted: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    before = contents(accepted)
    root = accepted.reference
    for option, path in (
        ("--export-json", root / "cpp/day/A.json"),
        ("--export-json", root / "report.json"),
        ("--export-json", root / "cpp/../new/report.json"),
        ("--output", root / "cpp"),
    ):
        assert accepted({"cpp": CHANGED}, option, str(path)) == 2
        assert "would write into the reference" in capsys.readouterr().err
        assert contents(accepted) == before
    # The folder itself is where the new files go by default.
    assert accepted({"cpp": CHANGED}, "--output", str(root)) == 1
    assert "cpp/day/A.new.json" in accepted.files()


@pytest.mark.parametrize(
    ("old", "new"), [(True, 1), (0, False), ([True], [1]), ({"x": [0]}, {"x": [False]})]
)
def test_a_boolean_is_not_an_integer(bench: Bench, old: Any, new: Any) -> None:
    bench({"cpp": {"a": (old, 1.0)}})
    bench.accept()
    assert bench({"cpp": {"a": (new, 1.0)}}, "--values-only") == 1
    assert json.dumps(bench.read("cpp/a.new.json")["value"]) == json.dumps(new)
    bench.accept()
    assert bench({"cpp": {"a": (new, 1.0)}}, "--values-only") == 0


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"suite": ""}, "suite must be text"),
        ({"case": 3}, "case must be text"),
        ({"language": None}, "language must be text"),
        ({"value": [1.0, float("inf")]}, "value[1] is not finite"),
        ({"tolerance": {"absolute": float("inf")}}, "tolerance absolute"),
        ({"speed": {}}, "speed belongs in a platform timing file"),
    ],
)
def test_a_bad_field_is_named(
    accepted: Bench,
    change: dict[str, Any],
    message: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = accepted.reference / "cpp/day/A.json"
    data = accepted.read("cpp/day/A.json")
    if "tolerance" in change:
        change = {"tolerance": {**data["tolerance"], **change["tolerance"]}}
    path.write_text(json.dumps({**data, **change}), encoding="utf-8")
    capsys.readouterr()
    assert accepted({"cpp": CASES}) == 2
    err = capsys.readouterr().err
    assert str(path) in err and message in err


def test_a_file_that_is_not_utf_8(accepted: Bench) -> None:
    (accepted.reference / "cpp/day/A.json").write_bytes(b"\xff\xfe{")
    assert accepted({"cpp": CASES}) == 2


def test_a_file_that_cannot_be_written(
    accepted: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    (accepted.folder / "file").write_text("", encoding="utf-8")
    output = str(accepted.folder / "file" / "new")
    assert accepted({"cpp": CHANGED}, "--output", output) == 2
    assert capsys.readouterr().err.startswith("xbench: ")


def test_a_slower_timing_file_keeps_the_previous_one(
    accepted: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    slower = {**CASES, "day/B": (CASES["day/B"][0], 400.0)}
    runs = {"cpp": slower, "python": {"day/A": (1.5, 900.0)}}
    assert accepted(runs) == 1
    accepted.accept()
    timing = accepted.read("cpp/day/B_cpu_m.json")
    assert timing["timings"] == {"cpu_time_ns": 400.0}
    assert timing["previous"] == {"cpu_time_ns": CASES["day/B"][1]}
    capsys.readouterr()
    assert accepted(runs) == 0
    assert "1 warn" in capsys.readouterr().out
