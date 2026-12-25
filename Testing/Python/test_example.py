# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Builds the Discounting example with CMake and checks it as ctest does."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import xbench

EXAMPLE = Path(__file__).resolve().parents[2] / "Examples" / "Discounting"


@pytest.mark.e2e
def test_cpp_example(tmp_path: Path) -> None:
    if not shutil.which("cmake") or not shutil.which("ninja"):
        if os.environ.get("XBENCH_NO_SKIP") == "1":
            pytest.fail("CMake or Ninja not found")
        pytest.skip("CMake or Ninja not found")
    source = tmp_path / "source"
    shutil.copytree(EXAMPLE, source, ignore=shutil.ignore_patterns("build*"))
    build = tmp_path / "build"
    package = Path(xbench.__file__).parent / "cmake"
    configure = ["cmake", "-S", str(source), "-B", str(build), "-G", "Ninja"]
    configure += ["-DCMAKE_BUILD_TYPE=Release", f"-DXBench_DIR={package}"]
    subprocess.run([*configure, f"-DPython3_EXECUTABLE={sys.executable}"], check=True)
    subprocess.run(["cmake", "--build", str(build)], check=True)

    # Values only: this test may share the processor with others.
    reference = source / "reference" / "discounting.json"
    program = next(build.glob("DiscountingBenchmark*"))
    run = [sys.executable, "-m", "xbench", "run", "--values-only"]
    run += ["--reference", str(reference), "--runner", f"cpp='{program.as_posix()}'"]
    assert subprocess.run(run).returncode == 0

    listed = subprocess.run(
        ["ctest", "--test-dir", str(build), "-N", "-L", "benchmark"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "discounting.xbench" in listed

    # The library changes by more than the tolerance.
    code = source / "src" / "discounting.cpp"
    text = code.read_text(encoding="utf-8")
    code.write_text(text.replace("sum = 0.0", "sum = 1e-9"), encoding="utf-8")
    subprocess.run(["cmake", "--build", str(build)], check=True)
    failed = subprocess.run(run, capture_output=True, text=True)
    assert failed.returncode == 1
    assert "FAIL: 1 value(s) and 0 speed(s) differ" in failed.stdout
    new = json.loads(reference.with_suffix(".new.json").read_text(encoding="utf-8"))
    old = json.loads(reference.read_text(encoding="utf-8"))
    assert new["cases"]["annuity_30y"]["value"] > old["cases"]["annuity_30y"]["value"]
    assert new["cases"]["discount_factor"] == old["cases"]["discount_factor"]
