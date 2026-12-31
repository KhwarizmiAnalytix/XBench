# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""``xbench chart``: speeds of saved runs relative to the first."""

from __future__ import annotations

import json
from pathlib import Path
from xml.etree import ElementTree

import pytest

from xbench.chart import MOST_FAILURES, of_failures
from xbench.cli import main
from xbench.compare import relative_times


def report(path: Path, unit: str = "ns", cpu: str = "h", **times: float) -> Path:
    entries = [{"name": n, "cpu_time": t, "time_unit": unit} for n, t in times.items()]
    document = {"schema": 1, "context": {"cpu": cpu}, "benchmarks": entries}
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def test_median_of_the_ratios_of_the_shared_cases() -> None:
    before = {"a_x": 10.0, "b_x": 10.0, "c_x": 10.0, "d_y": 5.0, "gone": 1.0}
    after = {"a_x": 10.0, "b_x": 20.0, "c_x": 90.0, "d_y": 10.0, "new": 1.0}
    data = relative_times([before, after], [("x", ["_x"]), ("rest", ["_"])])
    assert data.groups == ["x", "rest"]
    assert data.ratios == [[1.0, 2.0], [1.0, 2.0]]
    assert data.cases == {"x": 3, "rest": 1}
    assert data.left_out == 2


def test_text_and_svg(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    one = report(tmp_path / "one.json", a=1000.0, b=2000.0)
    two = report(tmp_path / "two.json", "us", "other", a=3.0, b=6.0)
    image = tmp_path / "out" / "c.svg"
    assert main(["chart", str(one), f"<new>={two}", "--svg", str(image)]) == 0
    out = capsys.readouterr().out
    assert "relative to one" in out
    assert "3.00" in out
    assert "different machines" in out
    root = ElementTree.parse(image).getroot()
    bars = [e for e in root if e.tag.endswith("path")]
    assert [b[0].text for b in bars][1] == "<new>, all cases: 3.000 x one"


@pytest.mark.parametrize(
    "extra",
    [
        [],
        ["{one}", "--filter", "nothing"],
        ["{one}", "--svg", "{one}"],
        ["{bad}"],
        ["{one}", "--group", "g=a", "--group", "g=b"],
    ],
)
def test_refused(tmp_path: Path, extra: list[str]) -> None:
    one = report(tmp_path / "one.json", a=1.0)
    bad = report(tmp_path / "bad.json", a=0.0)
    before = one.read_text(encoding="utf-8")
    words = [w.format(one=one, bad=bad) for w in extra]
    assert main(["chart", str(one), *words]) == 2
    assert one.read_text(encoding="utf-8") == before


def test_failures_farthest_first() -> None:
    lines = of_failures([("near", 1.2), ("slow", 2.0), ("fast", 0.25)])
    assert [name for name, _ in lines] == ["", "fast", "slow", "near"]
    assert lines[1][1].endswith("0.25  █████               |")
    assert lines[2][1].count("█") == 39  # the 40th is the mark of the reference
    assert of_failures([]) == []
    many = of_failures([(str(i), 2.0) for i in range(MOST_FAILURES + 3)])
    assert len(many) == MOST_FAILURES + 2
    assert "and 3 more" in many[-1][1]
