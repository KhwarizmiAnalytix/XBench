# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Every harness writes the same JSON for the same values."""

from __future__ import annotations

import functools
import json
import math
import os
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

import xbench
from xbench import harness
from xbench.schema import check_result

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / "src" / "xbench" / "harness"
INF = float("inf")
VALUES: dict[str, Any] = {
    "real": 0.1,
    "whole": 9.0,
    "tiny": 1e-300,
    "nan": math.nan,
    "infinities": [INF, -INF],
    "integer": 9007199254740993,
    "flags": [True, False],
    "text": 'a"b\\c\né',
    "empty": [],
    "matrix": [[1.0, 2.5], [3.0, 4.0]],
    "named": {"df": 0.5, "rate": 2.0},
    "wait": True,  # for 2 ms, after which the GPU says it worked for 1 ms
}
WRITTEN = {**VALUES, "nan": "NaN", "infinities": ["Infinity", "-Infinity"]}


def missing(what: str) -> None:
    if os.environ.get("XBENCH_NO_SKIP") == "1":
        pytest.fail(f"{what} not found")
    pytest.skip(f"{what} not found")


def check(command: list[str], language: str, output: Path, *counters: str) -> None:
    """Run a program of the cases above and check what it writes.

    ``counters`` are the measures that this harness takes besides the usual ones.
    """
    environment = {
        **os.environ,
        "XBENCH_OUTPUT": str(output),
        "XBENCH_REPETITIONS": "3",
        "XBENCH_MIN_TIME_MS": "1",
        "XBENCH_FILTER": "",
    }
    subprocess.run(command, env=environment, check=True)
    data = check_result(
        json.loads(output.read_text(encoding="utf-8")), language, "harness"
    )
    context = data["context"]
    assert context.pop("simd", "none") in ("avx512", "avx2", "sse2", "neon", "none")
    assert context == {"threads": 4, "blas": "none"}
    values = {name: case["value"] for name, case in data["cases"].items()}
    assert values == WRITTEN
    assert isinstance(values["whole"], float)
    assert isinstance(values["integer"], int)
    medians: dict[str, dict[str, float]] = {}
    for name, case in data["cases"].items():
        measures = {"cpu": case["samples_ns"], **case["measures"]}
        assert set(measures) == {"cpu", "real_time_ns", "gpu_time_ns", *counters}
        assert all(len(samples) == 3 for samples in measures.values())
        medians[name] = {k: statistics.median(x) for k, x in measures.items()}
        assert medians[name]["real_time_ns"] > 0
        assert case["iterations"] >= 1
        assert case.get("items") == (4 if name == "matrix" else None)
    wait = medians.pop("wait")
    assert wait["real_time_ns"] >= 2e6 > 2 * wait["cpu"]
    assert wait["gpu_time_ns"] == 1e6
    # Waiting is not work: the loop ends long before the CPU time is the minimum time.
    assert data["cases"]["wait"]["iterations"] <= 20
    assert all(x["gpu_time_ns"] == 0 for x in medians.values())
    for counter in counters:
        assert medians["matrix"][counter] >= 1
        assert medians["matrix"][counter] == int(medians["matrix"][counter])
    if "allocations" in counters:
        assert medians["real"]["allocations"] == 0

    subprocess.run(command, env={**environment, "XBENCH_FILTER": "in"}, check=True)
    data = json.loads(output.read_text(encoding="utf-8"))
    assert list(data["cases"]) == ["tiny", "infinities", "integer"]

    only = {**environment, "XBENCH_VALUES_ONLY": "1"}
    subprocess.run(command, env=only, check=True)
    data = check_result(
        json.loads(output.read_text(encoding="utf-8")), language, "harness"
    )
    assert {name: case["value"] for name, case in data["cases"].items()} == WRITTEN
    for case in data["cases"].values():
        assert case["samples_ns"] == []
        assert "measures" not in case and "iterations" not in case


def same(value: Any) -> Any:
    return value


def run_python_cases() -> None:
    bench = xbench.Runner("harness")
    gpu_time_ns = 0.0

    def wait() -> bool:
        nonlocal gpu_time_ns
        time.sleep(0.002)
        gpu_time_ns += 1e6
        return True

    bench.context("threads", 4)
    bench.context("blas", "none")
    bench.counter("gpu_time_ns", lambda: gpu_time_ns)
    for name, value in VALUES.items():
        if name != "wait":
            items = 4 if name == "matrix" else 0
            bench.run(name, functools.partial(same, value), items)
    bench.run("wait", wait)
    bench.write()


def test_python(tmp_path: Path) -> None:
    code = "import test_harness; test_harness.run_python_cases()"
    program = f"import sys; sys.path.insert(0, {str(ROOT / 'Testing/Python')!r}); "
    check([sys.executable, "-c", program + code], "python", tmp_path / "out.json")


@pytest.mark.parametrize(
    ("cpu", "real", "progress"),
    [
        (100, 100, 100),
        (800, 100, 100),  # eight threads
        (50, 100, 50),  # the machine is busy
        (0, 100, 20),  # it waits, or the clock has not moved yet
    ],
)
def test_how_long_a_loop_has_lasted(cpu: float, real: float, progress: float) -> None:
    assert harness._progress([cpu, real, 7]) == progress


def test_python_refuses_what_it_cannot_record() -> None:
    bench = xbench.Runner("harness")
    with pytest.raises(TypeError, match="object"):
        bench.run("a", object)


def test_python_refuses_a_case_defined_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XBENCH_VALUES_ONLY", "1")
    monkeypatch.setenv("XBENCH_FILTER", "b")  # also when the case is left out
    bench = xbench.Runner("harness")
    bench.run("a", lambda: 1)
    with pytest.raises(ValueError, match="twice"):
        bench.run("a", lambda: 1)


@pytest.mark.e2e
def test_cpp(tmp_path: Path) -> None:
    source = ROOT / "Testing" / "Cxx" / "HarnessValues.cpp"
    include = HARNESS / "cpp"
    program = tmp_path / "values.exe"
    if sys.platform == "win32":
        compiler = shutil.which("cl")
        options = ["/nologo", "/std:c++20", "/EHsc", "/utf-8", "/O2", "/DNDEBUG", "/W4"]
        options += ["/WX", f"/Fe{program}"]
    else:
        compiler = shutil.which(os.environ.get("CXX", "c++"))
        options = ["-std=c++20", "-O2", "-DNDEBUG", "-Wall", "-Wextra", "-Werror"]
        options += ["-o", str(program)]
    if compiler is None:
        missing("a C++ compiler")
        return
    subprocess.run(
        [compiler, *options, f"-I{include}", str(source)], check=True, cwd=tmp_path
    )
    counters = ("allocations", "allocated_bytes")
    check([str(program)], "cpp", tmp_path / "out.json", *counters)


@pytest.mark.e2e
def test_java(tmp_path: Path) -> None:
    home = os.environ.get("JAVA_HOME")
    if not home:
        missing("JAVA_HOME")
        return
    classes = tmp_path / "classes"
    sources = [HARNESS / "java/xbench/Runner.java", ROOT / "Testing/Java"]
    sources[1] /= "HarnessValues.java"
    javac = [f"{home}/bin/javac", "-Xlint:all", "-Werror", "-encoding", "UTF-8"]
    subprocess.run([*javac, "-d", str(classes), *map(str, sources)], check=True)
    java = [f"{home}/bin/java", "-cp", str(classes), "HarnessValues"]
    check(java, "java", tmp_path / "out.json", "allocated_bytes")


@pytest.mark.e2e
def test_csharp(tmp_path: Path) -> None:
    dotnet = shutil.which("dotnet")
    if dotnet is None:
        missing("dotnet")
        return
    version = subprocess.run(
        [dotnet, "--version"], capture_output=True, text=True, check=True
    ).stdout
    project = f"""<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net{version.split(".")[0]}.0</TargetFramework>
    <Nullable>enable</Nullable>
    <TreatWarningsAsErrors>true</TreatWarningsAsErrors>
  </PropertyGroup>
  <ItemGroup>
    <Compile Include="{HARNESS / "csharp/Runner.cs"}" />
    <Compile Include="{ROOT / "Testing/CSharp/HarnessValues.cs"}" />
  </ItemGroup>
</Project>
"""
    path = tmp_path / "HarnessValues.csproj"
    path.write_text(project, encoding="utf-8")
    out = tmp_path / "out"
    build = [dotnet, "build", str(path), "-c", "Release", "-o", str(out)]
    subprocess.run([*build, "--nologo", "-v", "quiet"], check=True)
    program = [dotnet, str(out / "HarnessValues.dll")]
    check(program, "csharp", tmp_path / "out.json", "allocated_bytes")
