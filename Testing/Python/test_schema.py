# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Files that xbench refuses, and that it names the field."""

from __future__ import annotations

from typing import Any, cast

import pytest

from xbench.schema import (
    check_reference,
    check_report,
    check_result,
    new_reference,
    SchemaError,
)

SPEED = {"environment": "e", "cpu_time_ns": {"a": 1.0}}
RESULT = {
    "schema": 1,
    "suite": "s",
    "language": "cpp",
    "environment": "compiler 1",
    "optimized": True,
    "cases": {"a": {"value": 1.0, "samples_ns": [100.0]}},
}


def case(**fields: Any) -> dict[str, Any]:
    return {"cases": {"a": {"value": 1.0, "languages": [], **fields}}}


def speed(**fields: Any) -> dict[str, Any]:
    return {"speed": {"m": {"cpp": {**SPEED, **fields}}}}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"schema": 2}, "schema 1"),
        ({"tolerance": {"relative": 1}}, "missing tolerance absolute, speed"),
        (
            {"tolerance": {"absolute": -1, "relative": 0, "speed": 0}},
            "absolute must be",
        ),
        ({"cases": {"a": {"value": 1}}}, "case a needs languages"),
        (case(tolerance={"ratio": 1}), "unknown tolerance ratio"),
        (case(tolerance={"speed": {"worse": 1}}), "speed needs worse and better"),
        (case(tolerance={"speed": {"worse": 1, "better": "x"}}), "speed must be"),
        (case(tolerance={"relative": None}), "relative must be"),
        ({"suite": ""}, "suite must be text"),
        ({"cases": []}, "cases must be an object"),
        (case(languages="cpp"), "must be a list"),
        (case(value={"x": float("nan")}), "case a: value.x is not finite"),
        (case(compare="nearly"), "case a: compare must be one of elements, norm"),
        (case(compare="bound", value=[1, -1]), r"case a: value\[1\] is a bound"),
        (case(source=""), "case a: source must be text"),
        (case(independent=1), "case a: independent must be"),
        ({"speed": []}, "speed must be an object"),
        ({"speed": {"m": {"cpp": []}}}, "speed.m.cpp must be an object"),
        ({"speed": {"m": {"cpp": {"environment": "e"}}}}, "speed.m.cpp needs cpu_time"),
        (speed(cpu_time_ns={"a": -1}), "speed.m.cpp.cpu_time_ns.a must be"),
        (speed(real_time_ns={"a": 0}), "speed.m.cpp.real_time_ns.a must be"),
        (speed(allocations={"a": -1}), "speed.m.cpp.allocations.a must be"),
        (speed(context={"flags": ["-O3"]}), "speed.m.cpp.context.flags must be"),
        (speed(recorded=3), "speed.m.cpp.recorded must be text"),
    ],
)
def test_a_bad_reference_is_refused(change: dict[str, Any], message: str) -> None:
    with pytest.raises(SchemaError, match=message):
        check_reference({**new_reference("s"), **change})


def test_a_reference_with_every_field() -> None:
    fields = case(
        compare="bound",
        source="a paper",
        recorded="today",
        independent=True,
        tolerance={
            "ulps": 2,
            "sigmas": 3,
            "speed": {"worse": 0.2, "better": 0.5},
            "real_time": None,
            "allocations": 0,
        },
    )
    speeds = speed(
        context={"flags": "-O3", "threads": 8, "lto": True},
        recorded="today",
        allocations={"a": 0},
    )
    check_reference({**new_reference("s"), **fields, **speeds})


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"language": "java"}, "holds language 'java'"),
        ({"suite": "t"}, "holds suite 't'"),
        ({"environment": None}, "environment must be text"),
        ({"optimized": 1}, "optimized must be"),
        ({"context": []}, "context must be an object"),
        ({"cases": {"a": {"value": 1}}}, "case a needs samples_ns"),
        ({"cases": {"a": {"value": 1, "samples_ns": [-1.0]}}}, "case a: samples_ns"),
        (
            {"cases": {"a": {"value": 1, "samples_ns": [float("inf")]}}},
            "case a: samples_ns",
        ),
        *(
            (
                {"cases": {"a": {"value": 1, "samples_ns": [], **cast(Any, more)}}},
                message,
            )
            for more, message in (
                ({"measures": {"heat": [1]}}, "case a: unknown measure heat"),
                ({"measures": {"real_time_ns": 1}}, "case a: real_time_ns must"),
                ({"iterations": 0}, "case a: iterations must"),
                ({"items": "x"}, "case a: items must"),
            )
        ),
    ],
)
def test_a_bad_result_is_refused(change: dict[str, Any], message: str) -> None:
    with pytest.raises(SchemaError, match=message):
        check_result({**RESULT, **change}, "cpp", "s")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"schema": 0}, "report of schema 1"),
        ({"context": {}}, "context needs cpu"),
        ({"context": {"cpu": "h", "date": []}}, "context.date must be"),
        ({"filter": None}, "filter must be text"),
        ({"results": []}, "results must be a list"),
        ({"results": [{**RESULT, "suite": "t"}]}, "holds suite 't'"),
    ],
)
def test_a_bad_report_is_refused(change: dict[str, Any], message: str) -> None:
    report = {"schema": 1, "context": {"cpu": "h"}, "filter": "", "results": [RESULT]}
    assert check_report(report, "s") is report
    with pytest.raises(SchemaError, match=message):
        check_report({**report, **change}, "s")
