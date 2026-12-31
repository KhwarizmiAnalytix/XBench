# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""The JSON files of xbench, and the checks they pass before anything reads them."""

from __future__ import annotations

import json
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from xbench.harness import RESULT_SCHEMA

REFERENCE_SCHEMA = 1
REPORT_SCHEMA = 1
DEFAULT_TOLERANCE = {"absolute": 1e-15, "relative": 1e-12, "speed": 0.1}

# What is measured besides the value: the kind of its checks, which also names its
# tolerance -> its name in results and references. The harnesses write the first one as
# samples_ns and the others in "measures".
MEASURES = {
    "speed": "cpu_time_ns",
    "real_time": "real_time_ns",
    "gpu_time": "gpu_time_ns",
    "allocations": "allocations",
    "allocated_bytes": "allocated_bytes",
}
# In a reference: the measures from before it was degraded.
PREVIOUS = "previous"
VALUE_TOLERANCES = ("absolute", "relative", "ulps", "sigmas")
# How two values are compared: see xbench.values.
MODES = ("elements", "norm", "bound", "unordered", "statistical")

Json = dict[str, Any]


class SchemaError(Exception):
    """A file or a program that xbench cannot use."""


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:  # ValueError: not JSON, or not UTF-8
        raise SchemaError(str(error)) from error


def write_json(path: Path, data: Json) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=2, ensure_ascii=False)
    path.write_text(text + "\n", encoding="utf-8")


def same_json(a: Json, b: Json) -> bool:
    """Whether two files hold the same data; unlike ==, it tells True from 1."""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def new_reference(suite: str, tolerance: Json | None = None) -> Json:
    return {
        "schema": REFERENCE_SCHEMA,
        "suite": suite,
        "tolerance": {**DEFAULT_TOLERANCE, **(tolerance or {})},
        "cases": {},
        "speed": {},
    }


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_finite(value: Any) -> bool:
    return is_number(value) and abs(value) <= sys.float_info.max


def check_text(value: Any, where: str) -> None:
    if not isinstance(value, str) or not value:
        raise SchemaError(f"{where} must be text, and not empty")


def check_object(value: Any, where: str, *keys: str) -> None:
    """Refuse anything but a JSON object that has ``keys``."""
    if not isinstance(value, dict):
        raise SchemaError(f"{where} must be an object")
    if missing := [key for key in keys if key not in value]:
        raise SchemaError(f"{where} needs {', '.join(missing)}")


def check_tolerance(tolerance: Any, where: str, complete: bool) -> None:
    if not isinstance(tolerance, dict):
        raise SchemaError(f"{where}: tolerance must be an object")
    if unknown := set(tolerance) - {*VALUE_TOLERANCES, *MEASURES}:
        raise SchemaError(f"{where}: unknown tolerance {', '.join(sorted(unknown))}")
    if complete and (missing := set(DEFAULT_TOLERANCE) - set(tolerance)):
        raise SchemaError(f"{where}: missing tolerance {', '.join(sorted(missing))}")
    for name, limit in tolerance.items():
        limits: Iterable[Any] = [limit]
        if name in MEASURES and limit is None:
            continue  # measured, but not judged
        if name in MEASURES and isinstance(limit, dict):
            if set(limit) != {"worse", "better"}:
                raise SchemaError(f"{where}: tolerance {name} needs worse and better")
            limits = limit.values()
        if not all(is_finite(x) and x >= 0 for x in limits):
            raise SchemaError(f"{where}: tolerance {name} must be a finite number >= 0")


def check_value(value: Any, where: str) -> None:
    """Refuse NaN and infinite numbers, which the harnesses write as text."""
    if isinstance(value, float) and not is_finite(value):
        raise SchemaError(
            f'{where} is not finite: write it as text, "NaN" or "Infinity"'
        )
    if isinstance(value, list):
        for i, item in enumerate(value):
            check_value(item, f"{where}[{i}]")
    elif isinstance(value, dict):
        for key, item in value.items():
            check_value(item, f"{where}.{key}")


def _check_bound(value: Any, where: str) -> None:
    if is_number(value) and value < 0:
        raise SchemaError(f"{where} is a bound, so it must be >= 0")
    if isinstance(value, list):
        for i, item in enumerate(value):
            _check_bound(item, f"{where}[{i}]")
    elif isinstance(value, dict):
        for key, item in value.items():
            _check_bound(item, f"{where}.{key}")


def check_expected(case: Json, where: str) -> None:
    """Check the value that a reference expects of a case, and how to compare it."""
    prefix = f"{where}: " if where else ""
    check_value(case["value"], f"{prefix}value")
    mode = case.get("compare", MODES[0])
    if mode not in MODES:
        raise SchemaError(f"{prefix}compare must be one of {', '.join(MODES)}")
    if mode == "bound":
        _check_bound(case["value"], f"{prefix}value")
    for key in ("source", "recorded"):
        if key in case:
            check_text(case[key], f"{prefix}{key}")
    if not isinstance(case.get("independent", False), bool):
        raise SchemaError(f"{prefix}independent must be true or false")


def check_context(context: Any, where: str) -> None:
    check_object(context, where)
    for name, value in context.items():
        if not isinstance(value, (str, bool)) and not is_finite(value):
            raise SchemaError(f"{where}.{name} must be text, a number or a boolean")


def _check_amount(value: Any, field: str, where: str) -> None:
    """A time that others are divided by, or a count, which may be zero."""
    if field.endswith("_ns"):
        if not is_finite(value) or value <= 0:
            raise SchemaError(f"{where} must be a finite number > 0")
    elif not is_finite(value) or value < 0:
        raise SchemaError(f"{where} must be a finite number >= 0")


def check_speeds(speeds: Any, where: str, by_case: bool) -> None:
    """Check what was measured on one machine: of one case, or ``by_case``."""
    check_object(speeds, where, "environment")
    check_text(speeds["environment"], f"{where}.environment")
    check_context(speeds.get("context", {}), f"{where}.context")
    if "recorded" in speeds:
        check_text(speeds["recorded"], f"{where}.recorded")
    fields = [field for field in MEASURES.values() if field in speeds]
    if not fields:
        raise SchemaError(f"{where} needs {MEASURES['speed']} or another measure")
    for field in fields:
        if not by_case:
            _check_amount(speeds[field], field, f"{where}.{field}")
            continue
        check_object(speeds[field], f"{where}.{field}")
        for name, value in speeds[field].items():
            _check_amount(value, field, f"{where}.{field}.{name}")
    if by_case and PREVIOUS in speeds:
        check_previous(speeds[PREVIOUS], f"{where}.{PREVIOUS}", by_case=True)


def check_previous(previous: Any, where: str, by_case: bool) -> None:
    check_object(previous, where)
    if unknown := set(previous) - set(MEASURES.values()):
        raise SchemaError(f"{where}: unknown measure {', '.join(sorted(unknown))}")
    for field, amounts in previous.items():
        if not by_case:
            _check_amount(amounts, field, f"{where}.{field}")
            continue
        check_object(amounts, f"{where}.{field}")
        for name, value in amounts.items():
            _check_amount(value, field, f"{where}.{field}.{name}")


def check_reference(data: Any) -> Json:
    if not isinstance(data, dict) or data.get("schema") != REFERENCE_SCHEMA:
        raise SchemaError(f"not an xbench reference of schema {REFERENCE_SCHEMA}")
    if missing := {"suite", "tolerance", "cases", "speed"} - set(data):
        raise SchemaError(f"missing {', '.join(sorted(missing))}")
    check_text(data["suite"], "suite")
    check_tolerance(data["tolerance"], "suite", complete=True)
    check_object(data["cases"], "cases")
    for name, case in data["cases"].items():
        where = f"case {name}"
        check_text(name, "the name of a case")
        check_object(case, where, "value", "languages")
        check_expected(case, where)
        if not isinstance(case["languages"], list):
            raise SchemaError(f"{where}: languages must be a list")
        for language in case["languages"]:
            check_text(language, f"{where}: a language")
        check_tolerance(case.get("tolerance", {}), where, complete=False)
    check_object(data["speed"], "speed")
    for host, machine in data["speed"].items():
        check_object(machine, f"speed.{host}")
        for language, speeds in machine.items():
            check_speeds(speeds, f"speed.{host}.{language}", by_case=True)
    return data


def _check_samples(samples: Any, where: str) -> None:
    # A clock with coarse steps can measure 0.
    if not isinstance(samples, list) or not all(
        is_finite(x) and x >= 0 for x in samples
    ):
        raise SchemaError(f"{where} must hold finite numbers >= 0")


def check_result(data: Any, language: str, suite: str | None) -> Json:
    if not isinstance(data, dict) or data.get("schema") != RESULT_SCHEMA:
        raise SchemaError(f"not an xbench result of schema {RESULT_SCHEMA}")
    if data.get("language") != language:
        raise SchemaError(f"holds language {data.get('language')!r}, not {language!r}")
    if suite is not None and data.get("suite") != suite:
        raise SchemaError(f"holds suite {data.get('suite')!r}, not {suite!r}")
    check_object(data, "the result", "suite", "environment", "optimized", "cases")
    check_text(data["suite"], "suite")
    check_text(data["environment"], "environment")
    if not isinstance(data["optimized"], bool):
        raise SchemaError("optimized must be true or false")
    check_context(data.get("context", {}), "context")
    check_object(data["cases"], "cases")
    for name, case in data["cases"].items():
        where = f"case {name}"
        check_text(name, "the name of a case")
        check_object(case, where, "value", "samples_ns")
        check_value(case["value"], f"{where}: value")
        _check_samples(case["samples_ns"], f"{where}: samples_ns")
        measures = case.get("measures", {})
        check_object(measures, f"{where}: measures")
        if unknown := set(measures) - set(MEASURES.values()):
            raise SchemaError(f"{where}: unknown measure {', '.join(sorted(unknown))}")
        for field, samples in measures.items():
            _check_samples(samples, f"{where}: {field}")
        for key in ("iterations", "items"):
            if not is_finite(case.get(key, 1)) or case.get(key, 1) <= 0:
                raise SchemaError(f"{where}: {key} must be a finite number > 0")
    return data


def check_report(data: Any, suite: str | None) -> Json:
    """Check a file of ``xbench run --export-json`` as far as it is read again."""
    if not isinstance(data, dict) or data.get("schema") != REPORT_SCHEMA:
        raise SchemaError(f"not an xbench report of schema {REPORT_SCHEMA}")
    if missing := {"context", "filter", "results"} - set(data):
        raise SchemaError(f"missing {', '.join(sorted(missing))}")
    check_object(data["context"], "context", "cpu")
    check_context(data["context"], "context")
    check_text(data["context"]["cpu"], "context.cpu")
    if not isinstance(data["filter"], str):
        raise SchemaError("filter must be text")
    if not isinstance(data["results"], list) or not data["results"]:
        raise SchemaError("results must be a list, and not empty")
    for i, result in enumerate(data["results"]):
        check_object(result, f"results[{i}]", "language")
        check_text(result["language"], f"results[{i}].language")
        check_result(result, result["language"], suite)
    return data


_UNIT_NS = {"ns": 1.0, "us": 1e3, "ms": 1e6, "s": 1e9}


def case_times(data: Any) -> dict[str, float]:
    """The CPU time in ns of each case of a file of ``xbench run --export-json``."""
    if not isinstance(data, dict) or data.get("schema") != REPORT_SCHEMA:
        raise SchemaError(f"not an xbench report of schema {REPORT_SCHEMA}")
    entries = data.get("benchmarks")
    if not isinstance(entries, list) or not entries:
        raise SchemaError("holds no speed: run without --values-only")
    times: dict[str, float] = {}
    for entry in entries:
        try:
            ns = entry["cpu_time"] * _UNIT_NS[entry["time_unit"]]
            name = entry["name"]
            if not (isinstance(name, str) and 0 < ns < float("inf")):
                raise ValueError
        except (KeyError, TypeError, ValueError) as error:
            raise SchemaError(f"not a benchmark: {entry!r}") from error
        times[name] = ns
    return times
