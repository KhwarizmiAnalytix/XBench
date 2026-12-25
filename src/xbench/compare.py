# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Compares the results of the harnesses with a reference file.

Only this module decides what is within tolerance, so every language is judged alike.
"""

from __future__ import annotations

import copy
import statistics
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from xbench.harness import RESULT_SCHEMA

REFERENCE_SCHEMA = 1
DEFAULT_TOLERANCE = {"absolute": 1e-15, "relative": 1e-12, "speed": 0.1}

Json = dict[str, Any]


class SchemaError(Exception):
    """A reference or result file that xbench cannot read."""


class Status(Enum):
    PASS = "pass"
    # Nothing to compare with yet (a speed on a new machine). It does not fail the run.
    NEW = "new"
    FAIL = "fail"


@dataclass
class Check:
    """The value or the speed of one case in one language."""

    case: str
    language: str
    kind: str  # "value" or "speed"
    status: Status
    summary: str
    diffs: list[str] = field(default_factory=list)


@dataclass
class Comparison:
    checks: list[Check]
    notes: list[str]
    updated: Json  # the reference with the new values; equal to it if nothing changed

    @property
    def failed(self) -> bool:
        return any(c.status is Status.FAIL for c in self.checks)


def new_reference(suite: str) -> Json:
    return {
        "schema": REFERENCE_SCHEMA,
        "suite": suite,
        "tolerance": dict(DEFAULT_TOLERANCE),
        "cases": {},
        "speed": {},
    }


def _check_tolerance(tolerance: Any, where: str, complete: bool) -> None:
    if not isinstance(tolerance, dict):
        raise SchemaError(f"{where}: tolerance must be an object")
    if unknown := set(tolerance) - set(DEFAULT_TOLERANCE):
        raise SchemaError(f"{where}: unknown tolerance {', '.join(sorted(unknown))}")
    if complete and (missing := set(DEFAULT_TOLERANCE) - set(tolerance)):
        raise SchemaError(f"{where}: missing tolerance {', '.join(sorted(missing))}")
    for name, limit in tolerance.items():
        number = isinstance(limit, (int, float)) and not isinstance(limit, bool)
        if not number or not limit >= 0:
            raise SchemaError(f"{where}: tolerance {name} must be a number >= 0")


def check_reference(data: Any) -> Json:
    if not isinstance(data, dict) or data.get("schema") != REFERENCE_SCHEMA:
        raise SchemaError(f"not an xbench reference of schema {REFERENCE_SCHEMA}")
    if missing := {"suite", "tolerance", "cases", "speed"} - set(data):
        raise SchemaError(f"missing {', '.join(sorted(missing))}")
    _check_tolerance(data["tolerance"], "suite", complete=True)
    for name, case in data["cases"].items():
        if not isinstance(case, dict) or not {"value", "languages"} <= set(case):
            raise SchemaError(f"case {name}: needs value and languages")
        _check_tolerance(case.get("tolerance", {}), f"case {name}", complete=False)
    return data


def check_result(data: Any, language: str, suite: str | None) -> Json:
    if not isinstance(data, dict) or data.get("schema") != RESULT_SCHEMA:
        raise SchemaError(f"not an xbench result of schema {RESULT_SCHEMA}")
    if data.get("language") != language:
        raise SchemaError(f"holds language {data.get('language')!r}, not {language!r}")
    if suite is not None and data.get("suite") != suite:
        raise SchemaError(f"holds suite {data.get('suite')!r}, not {suite!r}")
    return data


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def value_diffs(
    reference: Any, actual: Any, absolute: float, relative: float, path: str = "value"
) -> Iterator[str]:
    """Every difference outside tolerance: |actual - ref| > max(abs, rel * |ref|).

    Two integers, text and booleans must be equal.
    """
    if isinstance(reference, list) and isinstance(actual, list):
        if len(reference) != len(actual):
            yield f"{path}: reference has {len(reference)} items, got {len(actual)}"
        for i, (r, a) in enumerate(zip(reference, actual)):
            yield from value_diffs(r, a, absolute, relative, f"{path}[{i}]")
    elif isinstance(reference, dict) and isinstance(actual, dict):
        for key in [*reference, *(k for k in actual if k not in reference)]:
            if key not in actual:
                yield f"{path}.{key}: reference {reference[key]!r}, got nothing"
            elif key not in reference:
                yield f"{path}.{key}: not in the reference, got {actual[key]!r}"
            else:
                yield from value_diffs(
                    reference[key], actual[key], absolute, relative, f"{path}.{key}"
                )
    elif (
        _is_number(reference)
        and _is_number(actual)
        and (isinstance(reference, float) or isinstance(actual, float))
    ):
        difference = abs(actual - reference)
        if not difference <= max(absolute, relative * abs(reference)):
            ratio = f", relative {difference / abs(reference):.3g}" if reference else ""
            yield (
                f"{path}: reference {reference!r}, got {actual!r}, "
                f"difference {difference:.3g}{ratio} "
                f"(tolerance {absolute:g} absolute, {relative:g} relative)"
            )
    elif type(reference) is not type(actual) or reference != actual:
        yield f"{path}: reference {reference!r}, got {actual!r}"


def _nanoseconds(ns: float) -> str:
    for unit, size in (("s", 1e9), ("ms", 1e6), ("us", 1e3)):
        if ns >= size:
            return f"{ns / size:.4g} {unit}"
    return f"{ns:.4g} ns"


def _check_value(
    name: str, language: str, entry: Json | None, actual: Any, tolerance: Json
) -> Check:
    if entry is None:
        return Check(
            name,
            language,
            "value",
            Status.FAIL,
            "no reference value",
            [f"value: not in the reference, got {actual!r}"],
        )
    diffs = list(_value_diffs(entry["value"], actual, tolerance))
    if diffs:
        return Check(name, language, "value", Status.FAIL, "outside tolerance", diffs)
    if language not in entry["languages"]:
        return Check(
            name, language, "value", Status.NEW, "matches; language not recorded yet"
        )
    return Check(name, language, "value", Status.PASS, "within tolerance")


def _check_speed(
    name: str,
    language: str,
    reference_ns: float | None,
    actual_ns: float,
    tolerance: float,
) -> Check:
    if reference_ns is None:
        return Check(
            name,
            language,
            "speed",
            Status.NEW,
            f"{_nanoseconds(actual_ns)}, no reference on this machine",
        )
    change = actual_ns / reference_ns - 1
    text = (
        f"{_nanoseconds(actual_ns)}, reference {_nanoseconds(reference_ns)}, "
        f"{change:+.1%}"
    )
    if abs(change) <= tolerance:
        return Check(name, language, "speed", Status.PASS, text)
    word = "slower" if change > 0 else "faster"
    return Check(
        name,
        language,
        "speed",
        Status.FAIL,
        "outside tolerance",
        [f"speed: {word}: {text} (tolerance {tolerance:.0%})"],
    )


def compare(reference: Json, results: Sequence[Json], host: str) -> Comparison:
    """Check ``results``, one per language, and build the updated reference.

    The updated reference takes a new value from the first language that differs, and
    keeps every entry that is within tolerance, so that references do not drift.
    """
    updated = copy.deepcopy(reference)
    checks: list[Check] = []
    notes: list[str] = []
    changed: dict[str, str] = {}  # case -> the language its new value comes from

    for result in results:
        language = result["language"]
        speeds = reference["speed"].get(host, {}).get(language, {})
        environment = speeds.get("environment")
        if environment and environment != result["environment"]:
            notes.append(
                f"{language}: speed reference measured with {environment}, "
                f"this run used {result['environment']}"
            )
        if not result["optimized"]:
            notes.append(f"{language}: not an optimized build, speed not compared")
        new_speeds: dict[str, float] = {}

        for name, case in result["cases"].items():
            entry = reference["cases"].get(name)
            tolerance = _tolerance(reference, name)
            check = _check_value(name, language, entry, case["value"], tolerance)
            checks.append(check)
            if check.status is Status.FAIL and name not in changed:
                changed[name] = language
                updated["cases"].setdefault(name, {"languages": []})
                updated["cases"][name]["value"] = case["value"]
            languages = updated["cases"][name]["languages"]
            if language not in languages:
                languages.append(language)

            if not case["samples_ns"] or not result["optimized"]:
                continue
            actual_ns = statistics.median(case["samples_ns"])
            reference_ns = speeds.get("cpu_time_ns", {}).get(name)
            check = _check_speed(
                name, language, reference_ns, actual_ns, tolerance["speed"]
            )
            checks.append(check)
            if check.status is not Status.PASS:
                new_speeds[name] = float(f"{actual_ns:.6g}")

        if new_speeds:
            machine = updated["speed"].setdefault(host, {})
            target = machine.setdefault(language, {"cpu_time_ns": {}})
            target["environment"] = result["environment"]
            target["cpu_time_ns"].update(new_speeds)

    for result in results:
        language = result["language"]
        for name, entry in reference["cases"].items():
            if language in entry["languages"] and name not in result["cases"]:
                diff = f"value: {language} no longer runs this case"
                checks.append(
                    Check(name, language, "value", Status.FAIL, "missing", [diff])
                )
                _forget(updated, name, language)
        # The new value of a case comes from one language: say which others differ.
        for name, source in changed.items():
            if name in result["cases"] and any(
                _value_diffs(
                    updated["cases"][name]["value"],
                    result["cases"][name]["value"],
                    _tolerance(reference, name),
                )
            ):
                notes.append(
                    f"{name}: {language} disagrees with {source}, "
                    f"whose value is the new one"
                )
    return Comparison(checks, notes, updated)


def _tolerance(reference: Json, name: str) -> Json:
    own = reference["cases"].get(name, {}).get("tolerance", {})
    return {**reference["tolerance"], **own}


def _value_diffs(reference: Any, actual: Any, tolerance: Json) -> Iterator[str]:
    return value_diffs(reference, actual, tolerance["absolute"], tolerance["relative"])


def _forget(updated: Json, name: str, language: str) -> None:
    """Drop a case that ``language`` no longer runs."""
    languages = updated["cases"][name]["languages"]
    languages.remove(language)
    if not languages:
        del updated["cases"][name]
    for machine in updated["speed"].values():
        machine.get(language, {}).get("cpu_time_ns", {}).pop(name, None)
