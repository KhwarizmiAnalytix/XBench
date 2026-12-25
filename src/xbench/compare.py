# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Compares the results of the harnesses with a reference file.

Only this module decides what is within tolerance, so every language is judged alike.
"""

from __future__ import annotations

import copy
import statistics
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any

from xbench.harness import RESULT_SCHEMA

REFERENCE_SCHEMA = 1
REPORT_SCHEMA = 1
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
    # Of a speed only.
    cpu_time_ns: float | None = None
    reference_ns: float | None = None
    spread: float | None = None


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


def _numbers(
    reference: Any, actual: Any, path: str = "value"
) -> Iterator[tuple[str, float, float]]:
    """The path and the two numbers of each pair in two values of the same shape."""
    if isinstance(reference, list):
        for i, (r, a) in enumerate(zip(reference, actual)):
            yield from _numbers(r, a, f"{path}[{i}]")
    elif isinstance(reference, dict):
        for key in reference:
            yield from _numbers(reference[key], actual[key], f"{path}.{key}")
    elif _is_number(reference):
        yield path, reference, actual


def _largest_difference(reference: Any, actual: Any, tolerance: Json) -> str:
    """How far a value within tolerance is: the pair that uses most of its tolerance."""
    worst, text = 0.0, "equal to the reference"
    for path, r, a in _numbers(reference, actual):
        difference = abs(a - r)
        if difference == 0:
            continue
        limit = max(tolerance["absolute"], tolerance["relative"] * abs(r))
        if difference / limit > worst:
            worst = difference / limit
            place = "" if path == "value" else f" at {path}"
            ratio = f", relative {difference / abs(r):.3g}" if r else ""
            text = f"difference {difference:.3g}{ratio}{place}, within tolerance"
    return text


def spread(samples: Sequence[float]) -> float | None:
    """The median distance to the median, relative to it: half the samples are nearer.

    Like the median that is compared, it ignores a few outliers.
    """
    middle = statistics.median(samples)
    if len(samples) < 2 or not middle > 0:
        return None
    return statistics.median(abs(ns - middle) for ns in samples) / middle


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
    text = _largest_difference(entry["value"], actual, tolerance)
    return Check(name, language, "value", Status.PASS, text)


def _check_speed(
    name: str,
    language: str,
    reference_ns: float | None,
    samples: Sequence[float],
    tolerance: float,
) -> Check:
    actual_ns = statistics.median(samples)
    noise = spread(samples)
    text = _nanoseconds(actual_ns) + ("" if noise is None else f" ±{noise:.1%}")
    diffs: list[str] = []
    if reference_ns is None:
        status = Status.NEW
        text += ", no reference on this machine"
    else:
        change = actual_ns / reference_ns - 1
        text += f", reference {_nanoseconds(reference_ns)}, {change:+.1%}"
        status = Status.PASS
        if abs(change) > tolerance:
            status = Status.FAIL
            word = "slower" if change > 0 else "faster"
            diffs = [f"speed: {word}: {text} (tolerance {tolerance:.0%})"]
            text = "outside tolerance"
    return Check(
        name, language, "speed", status, text, diffs, actual_ns, reference_ns, noise
    )


def compare(
    reference: Json, results: Sequence[Json], host: str, case_filter: str = ""
) -> Comparison:
    """Check ``results``, one per language, and build the updated reference.

    With ``case_filter``, the harnesses ran only the cases whose name contains it, so
    the others are not missing.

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
            reference_ns = speeds.get("cpu_time_ns", {}).get(name)
            limit = tolerance["speed"]
            check = _check_speed(
                name, language, reference_ns, case["samples_ns"], limit
            )
            checks.append(check)
            if check.status is not Status.PASS:
                new_speeds[name] = float(f"{check.cpu_time_ns:.6g}")
            if check.spread is not None and check.spread > limit:
                notes.append(
                    f"{name}: {language} speed is unreliable, its samples spread by "
                    f"±{check.spread:.1%} and the tolerance is {limit:.0%}"
                )

        if new_speeds:
            machine = updated["speed"].setdefault(host, {})
            target = machine.setdefault(language, {"cpu_time_ns": {}})
            target["environment"] = result["environment"]
            target["cpu_time_ns"].update(new_speeds)

    for result in results:
        language = result["language"]
        for name, entry in reference["cases"].items():
            if case_filter not in name:
                continue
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


def speed_ratios(checks: Sequence[Check], baseline: str) -> dict[str, dict[str, float]]:
    """Case -> language -> its time divided by that of ``baseline``.

    A case that the baseline or every other language lacks is left out.
    """
    times: dict[str, dict[str, float]] = {}
    for c in checks:
        if c.cpu_time_ns:
            times.setdefault(c.case, {})[c.language] = c.cpu_time_ns
    return {
        case: {language: ns / row[baseline] for language, ns in row.items()}
        for case, row in times.items()
        if baseline in row and len(row) > 1
    }


def report(
    comparison: Comparison, results: Sequence[Json], host: str, case_filter: str = ""
) -> Json:
    """The outcome as data, for other tools.

    ``context`` and ``benchmarks`` use the field names of Google Benchmark, so that a
    tool that reads the CPU times of its JSON reads these too.
    """
    return {
        "schema": REPORT_SCHEMA,
        "suite": results[0]["suite"],
        "filter": case_filter,
        "passed": not comparison.failed,
        "context": {"cpu": host},
        "benchmarks": [
            {
                "name": f"{c.case}/{c.language}",
                "cpu_time": c.cpu_time_ns,
                "time_unit": "ns",
                "spread": c.spread,
                "reference_cpu_time": c.reference_ns,
            }
            for c in comparison.checks
            if c.kind == "speed"
        ],
        "checks": [
            {
                "case": c.case,
                "language": c.language,
                "kind": c.kind,
                "status": c.status.value,
                "summary": c.summary,
                "diffs": c.diffs,
            }
            for c in comparison.checks
        ],
        "notes": comparison.notes,
        "results": list(results),  # what `xbench compare` reads
    }


def compare_saved(
    reference: Json, saved: Any, host: str | None, default_host: str
) -> tuple[Comparison, list[str], str]:
    """Compare a saved report, or another reference file, with ``reference``.

    Returns the comparison, its languages and the machine whose speeds it compares:
    ``host``, or else the one that ``saved`` was measured on.
    """
    if isinstance(saved, dict) and "results" in saved:
        if saved.get("schema") != REPORT_SCHEMA:
            raise SchemaError(f"not an xbench report of schema {REPORT_SCHEMA}")
        if missing := {"context", "filter"} - set(saved):
            raise SchemaError(f"missing {', '.join(sorted(missing))}")
        results = [
            check_result(r, r["language"], reference["suite"]) for r in saved["results"]
        ]
        host = host or saved["context"]["cpu"]
        comparison = compare(reference, results, host, saved["filter"])
        return comparison, [r["language"] for r in results], host

    saved = check_reference(saved)
    if saved["suite"] != reference["suite"]:
        raise SchemaError(f"holds suite {saved['suite']!r}, not {reference['suite']!r}")
    # `xbench run` changes the speeds of the machine it runs on.
    changed = [h for h, s in saved["speed"].items() if s != reference["speed"].get(h)]
    host = host or (default_host if default_host in changed else None)
    host = host or (changed[0] if changed else default_host)
    results = _as_results(reference, saved, host)
    comparison = compare(reference, results, host)
    if others := [h for h in changed if h != host]:
        comparison.notes.append(
            f"speeds also differ for {'; '.join(others)}: choose one with --host"
        )
    # The languages share one value in such a file, so say once how it differs.
    checks: list[Check] = []
    seen: set[str] = set()
    for c in comparison.checks:
        holds = c.language in saved["cases"].get(c.case, {}).get("languages", [])
        if c.kind == "value" and holds and c.status is not Status.NEW:
            if c.case in seen:
                continue
            seen.add(c.case)
            c = replace(c, language="all")
        checks.append(c)
    comparison.checks = checks
    return comparison, [r["language"] for r in results], host


def _as_results(reference: Json, saved: Json, host: str) -> list[Json]:
    """What the harnesses would have written to give the reference file ``saved``."""
    languages: dict[str, None] = {}  # an ordered set
    for file in (saved, reference):
        for case in file["cases"].values():
            languages.update(dict.fromkeys(case["languages"]))
    results: list[Json] = []
    for language in languages:
        speeds = saved["speed"].get(host, {}).get(language, {})
        old = reference["speed"].get(host, {}).get(language, {})
        times = speeds.get("cpu_time_ns", {})
        results.append(
            {
                "language": language,
                "environment": speeds.get("environment", old.get("environment")),
                "optimized": True,
                "cases": {
                    name: {
                        "value": case["value"],
                        "samples_ns": [times[name]] if name in times else [],
                    }
                    for name, case in saved["cases"].items()
                    if language in case["languages"]
                },
            }
        )
    return results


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
