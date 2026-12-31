# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""The outcome of a run as text, JSON, JUnit XML and in GitHub."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest

from xbench import compare as cmp, report
from xbench.compare import Run
from xbench.report import Outcome
from xbench.schema import Json, new_reference


def result(language: str, cases: dict[str, tuple[Any, float]]) -> Json:
    return {
        "suite": "s",
        "language": language,
        "environment": "e",
        "optimized": True,
        "cases": {
            name: {
                "value": value,
                "samples_ns": [ns] * 5,
                "measures": {"real_time_ns": [2 * ns] * 5},
                "iterations": 7,
                "items": 10,
            }
            for name, (value, ns) in cases.items()
        },
    }


@pytest.fixture
def outcome() -> Outcome:
    old = [
        result("cpp", {"a|b": ("<&>", 100), "c": (1.0, 100), "d": (1.0, 100)}),
        result("java", {"a|b": ("<&>", 300), "c": (1.0, 100)}),
    ]
    base = cmp.compare(new_reference("s"), old, Run("h")).updated
    new = [
        result("cpp", {"a|b": ("<&>", 100), "c": (1.0, 50), "d": (1.0, 200)}),
        result("java", {"a|b": ("<\x01>", 300), "c": (1.0, 100)}),
    ]
    run = Run("h")
    return Outcome("s", cmp.compare(base, new, run), new, run, {"cpu": "h"})


def test_in_the_terminal(outcome: Outcome, capsys: pytest.CaptureFixture[str]) -> None:
    report.show(outcome, color=False)
    lines = capsys.readouterr().out.splitlines()
    head = "100 ns ±0.0%, reference 100 ns, +0.0%, wall 200 ns, 5e+07 items/s"
    assert lines[:2] == [
        "PASS      a|b  cpp   value  equal to the reference",
        f"PASS      a|b  cpp   speed  {head}",
    ]
    assert (
        "IMPROVED  c    cpp   speed  50 ns ±0.0%, reference 100 ns, -50.0%" in lines[6]
    )
    assert "  d/cpp    2.00  ████████████████████|███████████████████" in lines
    assert lines[-6:] == [
        "time / cpp      java",
        "a|b            3.00x",
        "c              2.00x",
        "java runs 2 of the 3 cases of cpp, not d",
        "note: a|b: cpp disagrees with java, whose value is the new one",
        "FAIL: 1 value(s) and 1 speed(s) differ, of 10 checks",
    ]


def test_the_last_line_counts_what_is_not_a_plain_pass() -> None:
    base = cmp.compare(new_reference("s"), [result("cpp", {"a": (1, 9)})], Run("h"))
    new = [result("cpp", {"a": (1, 3)}), result("java", {"a": (1, 9)})]
    comparison = cmp.compare(base.updated, new, Run("h"))
    outcome = Outcome("s", comparison, new, Run("h"))
    assert outcome.total == "PASS: 1 checks within tolerance, 2 new, 1 improved"


def test_as_json(outcome: Outcome) -> None:
    data = report.as_json(outcome)
    assert (data["suite"], data["passed"], data["context"]) == (
        "s",
        False,
        {"cpu": "h"},
    )
    assert data["missing"] == {"java": ["d"]}
    assert data["benchmarks"][1] == {
        "name": "c/cpp",
        "cpu_time": 50,
        "real_time": 100,
        "time_unit": "ns",
        "spread": 0.0,
        "reference_cpu_time": 100.0,
        "iterations": 7,
        "items_per_second": 1e8,
    }
    assert len(data["benchmarks"]) == 5


def test_as_junit(outcome: Outcome) -> None:
    outcome.errors = {"csharp": "the runner exited with status 3"}
    root = ET.fromstring(report.as_junit(outcome))
    suites = {s.get("name"): s for s in root}
    assert [
        (n, s.get("tests"), s.get("failures"), s.get("errors"))
        for n, s in suites.items()
    ] == [
        ("s.cpp", "3", "1", "0"),
        ("s.java", "2", "1", "0"),
        ("s.csharp", "1", "0", "1"),
    ]
    error = suites["s.csharp"].find("testcase/error")
    assert error is not None and error.get("message") == outcome.errors["csharp"]
    test = suites["s.java"].find("testcase[@name='a|b']")
    assert test is not None and test.get("classname") == "s.java"
    failure = test.find("failure")
    assert failure is not None
    # XML has no way to write the control character of the value.
    assert failure.get("message") == r"value: reference '<&>', got '<\x01>'"
    output = suites["s.cpp"].findtext("testcase[@name='c']/system-out") or ""
    assert "IMPROVED speed: 50 ns" in output


def test_as_markdown(outcome: Outcome) -> None:
    text = report.as_markdown(outcome)
    assert text.startswith("### xbench: s\n\n**FAIL: 1 value(s) and 1 speed(s)")
    assert r"| a\|b | java | value | value: reference '\<&\>', got" in text
    assert "| IMPROVED | c | cpp | speed | 50 ns" in text
    assert "| time / cpp | java |" in text and "| c | 2.00x |" in text
    assert "- java runs 2 of the 3 cases of cpp, not d" in text


def test_in_github(
    outcome: Outcome,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    report.tell_github(outcome)
    assert capsys.readouterr().out == "" and not summary.exists()
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    outcome.failures[0].diffs = ["100% off:\nx"]
    report.tell_github(outcome)
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "::error title=s%3A a|b%2C java::100%25 off:%0Ax"
    assert len(lines) == 2
    assert summary.read_text(encoding="utf-8") == report.as_markdown(outcome)
