# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Judges the results of the harnesses against a reference.

Only this module and :mod:`xbench.values` decide what is within tolerance, so every
language is judged alike.
"""

from __future__ import annotations

import copy
import math
import statistics
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any

from xbench import values
from xbench.schema import (
    check_reference,
    check_report,
    Json,
    MEASURES,
    PREVIOUS,
    SchemaError,
)


class Status(Enum):
    PASS = "pass"
    # Nothing to compare with yet, as a speed on a new machine.
    NEW = "new"
    # Better than the reference by more than the tolerance.
    IMPROVED = "improved"
    # Outside tolerance, but so are the samples from one another: it shows nothing.
    UNSTABLE = "unstable"
    # Slower or bigger than the figure from before the reference was degraded.
    WARN = "warn"
    FAIL = "fail"  # the only one that fails a run


@dataclass
class Check:
    """The value, or one measure, of one case in one language."""

    case: str
    language: str
    kind: str  # "value" or a key of MEASURES
    status: Status
    summary: str
    diffs: list[str] = field(default_factory=list)
    # Of a measure only.
    actual: float | None = None
    reference: float | None = None
    spread: float | None = None


@dataclass(frozen=True)
class Run:
    """What the results of a run have in common."""

    host: str
    case_filter: str = ""
    # When and from which commit, for what the run adds to a reference.
    recorded: str = ""
    # What fails the run as well: IMPROVED, UNSTABLE.
    strict: frozenset[Status] = frozenset()
    # Of the cases that have no reference yet, where it differs from the suite's.
    tolerance: Json = field(default_factory=dict)


@dataclass
class Comparison:
    checks: list[Check]
    notes: list[str]
    updated: Json  # the reference with the new values; equal to it if nothing changed
    # (language, case, kind of check) of each entry of ``updated`` that is new,
    # different or dropped. Decide by it, not ==, for which True and 1 are equal.
    changed: set[tuple[str, str, str]] = field(default_factory=set)
    # (language, case) of each value outside tolerance that ``updated`` does not take,
    # because the one of the reference is given.
    kept: set[tuple[str, str]] = field(default_factory=set)

    @property
    def failed(self) -> bool:
        return any(c.status is Status.FAIL for c in self.checks)


def spread(samples: Sequence[float]) -> float | None:
    """The median distance to the median, relative to it: half the samples are nearer.

    Like the median that is compared, it ignores a few outliers.
    """
    middle = statistics.median(samples)
    if len(samples) < 2 or not middle > 0:
        return None
    return statistics.median(abs(x - middle) for x in samples) / middle


def measured(case: Json) -> dict[str, list[float]]:
    """The samples of a case, by the kind of check: none if it was not timed."""
    fields = {MEASURES["speed"]: case["samples_ns"], **case.get("measures", {})}
    samples = {kind: fields[x] for kind, x in MEASURES.items() if fields.get(x)}
    if not any(samples.get("gpu_time", ())):
        samples.pop("gpu_time", None)  # the case does not use the GPU
    return samples


def elapsed(case: Json) -> float:
    """How long a call takes, or its CPU time where a result has no other."""
    samples = measured(case)
    return statistics.median(samples.get("real_time") or samples.get("speed") or [0.0])


def combine(runs: Sequence[Json]) -> Json:
    """One result of a language from several: its samples are each run's medians."""
    first = runs[0]
    cases: Json = {}
    for name, case in first["cases"].items():
        every = [measured(run["cases"].get(name, {"samples_ns": []})) for run in runs]
        if any(set(samples) != set(every[0]) for samples in every):
            raise SchemaError(f"{first['language']}: another run measured other cases")
        medians = {
            MEASURES[kind]: [statistics.median(samples[kind]) for samples in every]
            for kind in every[0]
        }
        cpu = medians.pop(MEASURES["speed"], [])
        cases[name] = {**case, "samples_ns": cpu, "measures": medians}
    return {**first, "cases": cases}


def tolerance_of(reference: Json, name: str, run: Run) -> Json:
    own = reference["cases"].get(name, {"tolerance": run.tolerance})
    return {**reference["tolerance"], **own.get("tolerance", {})}


def limits(tolerance: Json, kind: str) -> tuple[float, float] | None:
    """How much worse and better a measure may be; None when it is not judged."""
    limit = tolerance.get(kind)
    if limit is None:
        return None
    if isinstance(limit, dict):
        return limit["worse"], limit["better"]
    return limit, limit


def label(kind: str) -> str:
    return kind.replace("_", " ")


def amount(kind: str, value: float) -> str:
    """A time, a number of allocations or a number of bytes, as text."""
    if not MEASURES[kind].endswith("_ns"):
        return f"{value:.6g}" + (" bytes" if kind == "allocated_bytes" else "")
    for unit, size in (("s", 1e9), ("ms", 1e6), ("us", 1e3)):
        if value >= size:
            return f"{value / size:.4g} {unit}"
    return f"{value:.4g} ns"


def _value_differences(
    entry: Json, actual: Any, tolerance: Json, origin: str = "reference"
) -> list[values.Difference]:
    mode = entry.get("compare", "elements")
    return list(values.differences(entry["value"], actual, tolerance, mode, origin))


def _outside(found: Iterable[values.Difference]) -> list[str]:
    return [f"{d.path}: {d.text}" for d in found if d.outside]


def _check_value(
    name: str, language: str, entry: Json | None, actual: Any, tolerance: Json
) -> Check:
    check = Check(name, language, "value", Status.FAIL, "no reference value")
    if entry is None:
        check.diffs = [f"value: not in the reference, got {actual!r}"]
        return check
    found = _value_differences(entry, actual, tolerance)
    if diffs := _outside(found):
        check.summary, check.diffs = "outside tolerance", diffs
    elif language not in entry["languages"]:
        check.status = Status.NEW
        check.summary = "matches; language not recorded yet"
    else:
        check.status, check.summary = Status.PASS, values.summary(found)
    return check


def _check_measure(
    name: str,
    language: str,
    kind: str,
    samples: Sequence[float],
    expected: float | None,
    allowed: tuple[float, float],
    details: str,
) -> Check:
    actual, noise = statistics.median(samples), spread(samples)
    text = amount(kind, actual)
    if noise is not None and (noise or MEASURES[kind].endswith("_ns")):
        text += f" ±{noise:.1%}"
    check = Check(name, language, kind, Status.NEW, "", [], actual, expected, noise)
    if expected is None:
        check.summary = f"{text}, no reference on this machine{details}"
        return check
    if expected:
        change = actual / expected - 1
        text += f", reference {amount(kind, expected)}, {change:+.1%}"
    else:
        change = math.inf if actual else 0.0
        text += ", reference 0"
    limit = allowed[0] if change > 0 else allowed[1]
    check.summary = text + details
    if abs(change) <= limit:
        check.status = Status.PASS
    elif noise is not None and noise > limit and abs(change) - noise <= limit:
        check.status = Status.UNSTABLE
        check.summary += (
            f": the samples spread too much to tell (tolerance {limit:.0%})"
        )
    elif change < 0:
        check.status = Status.IMPROVED
        check.summary += f" (tolerance {limit:.0%})"
    else:
        check.status, check.summary = Status.FAIL, "outside tolerance"
        word = "slower" if MEASURES[kind].endswith("_ns") else "more"
        check.diffs = [f"{label(kind)}: {word}: {text} (tolerance {limit:.0%})"]
    return check


def _against_previous(check: Check, before: float, worse: float) -> None:
    """Warn when a measure is still worse than before its reference was degraded."""
    if check.actual is None or check.status is Status.UNSTABLE:
        return
    change = check.actual / before - 1 if before else (math.inf if check.actual else 0)
    if change <= worse:
        return
    old = f"previous {amount(check.kind, before)}, {change:+.1%}"
    if check.status is Status.FAIL:
        check.diffs.append(f"{label(check.kind)}: also worse than {old}")
    else:
        check.status = Status.WARN
        check.summary += f"; still worse than {old} (tolerance {worse:.0%})"


def _keep_previous(
    previous: Json, column: str, name: str, check: Check, worse: float
) -> None:
    """Keep the figure from before while the new one is worse than it."""
    before = previous.get(column, {}).get(name, check.reference)
    if before is not None and check.actual is not None:
        if check.actual > before * (1 + worse):
            previous.setdefault(column, {})[name] = before
            return
    previous.get(column, {}).pop(name, None)
    if not previous.get(column, True):
        del previous[column]


def _details(case: Json) -> str:
    """What the speed of a case does not show: waiting, threads and throughput."""
    cpu, time = statistics.median(measured(case)["speed"]), elapsed(case)
    text = ""
    if time and abs(cpu / time - 1) > 0.1:
        text += f", wall {amount('real_time', time)}"
    if time and case.get("items"):
        text += f", {1e9 * case['items'] / time:.3g} items/s"
    return text


def _check_measures(
    name: str, language: str, case: Json, speeds: Json, tolerance: Json
) -> Iterator[Check]:
    """The measures that have a tolerance."""
    samples = measured(case)
    if not samples:
        return
    for kind, column in MEASURES.items():
        allowed = limits(tolerance, kind)
        expected = speeds.get(column, {}).get(name)
        if allowed is None:
            continue
        if kind in samples:
            details = _details(case) if kind == "speed" else ""
            yield _check_measure(
                name, language, kind, samples[kind], expected, allowed, details
            )
        elif expected is not None:
            diff = f"{label(kind)}: {language} no longer measures it"
            yield Check(name, language, kind, Status.FAIL, "missing", [diff])


def _environment_notes(language: str, speeds: Json, result: Json) -> Iterator[str]:
    """What may explain another speed: the reference was measured in another way."""
    context = result.get("context", {})
    pairs = [("", speeds.get("environment"), result["environment"])]
    for key, was in speeds.get("context", {}).items():
        pairs.append((f"{key} ", was, context.get(key, "nothing")))
    for key, was, now in pairs:
        if was and str(was) != str(now):
            yield (
                f"{language}: speed reference measured with {key}{was}, "
                f"this run used {key}{now}"
            )
    if not result["optimized"]:
        yield f"{language}: not an optimized build, speed not compared"


def is_given(entry: Json) -> bool:
    """Whether the value of a case is not one that a run may replace.

    It comes from elsewhere, as its ``source`` says, or is a bound that someone chose.
    """
    return "source" in entry or entry.get("compare") == "bound"


def some(names: Iterable[str]) -> str:
    """The first few of ``names`` as text, and how many more there are."""
    listed = sorted(names)
    more = f" and {len(listed) - 5} more" if len(listed) > 5 else ""
    return ", ".join(listed[:5]) + more


def compare(reference: Json, results: Sequence[Json], run: Run) -> Comparison:
    """Check ``results``, one per language, and build the updated reference.

    With a filter, the harnesses ran only the cases whose name contains it, so the
    others are not missing.

    The updated reference takes a new value from the first language that differs, and
    keeps every entry that is within tolerance, so that references do not drift.
    """
    updated = copy.deepcopy(reference)
    checks: list[Check] = []
    notes: list[str] = []
    changed: set[tuple[str, str, str]] = set()
    sources: dict[str, str] = {}  # case -> the language its new value comes from
    kept: set[tuple[str, str]] = set()  # what differs from a given value

    for result in results:
        language = result["language"]
        speeds = reference["speed"].get(run.host, {}).get(language, {})
        notes += _environment_notes(language, speeds, result)
        new: dict[str, dict[str, float]] = {}  # measure -> case -> what to record
        previous = copy.deepcopy(speeds.get(PREVIOUS, {}))

        for name, case in result["cases"].items():
            entry = reference["cases"].get(name)
            tolerance = tolerance_of(reference, name, run)
            check = _check_value(name, language, entry, case["value"], tolerance)
            checks.append(check)
            if check.status is Status.FAIL and entry and is_given(entry):
                kept.add((language, name))
            elif check.status is not Status.PASS:
                changed.add((language, name, "value"))
                target = updated["cases"].setdefault(name, {"languages": []})
                if entry is None and run.tolerance:
                    target["tolerance"] = dict(run.tolerance)
                if language not in target["languages"]:
                    target["languages"].append(language)
                if check.status is Status.FAIL and name not in sources:
                    sources[name] = language
                    target["value"] = case["value"]
                    if run.recorded:
                        origin = f", {language}" if len(results) > 1 else ""
                        target["recorded"] = run.recorded + origin

            if not result["optimized"]:
                continue
            for check in _check_measures(name, language, case, speeds, tolerance):
                checks.append(check)
                worse = (limits(tolerance, check.kind) or (0.0, 0.0))[0]
                if (
                    check.spread is not None
                    and check.spread > worse
                    and check.status is not Status.UNSTABLE
                ):
                    notes.append(
                        f"{name}: {language} {label(check.kind)} is unreliable, its "
                        f"samples spread by ±{check.spread:.1%} and the tolerance is "
                        f"{worse:.0%}"
                    )
                column = MEASURES[check.kind]
                if check.actual == 0 and column.endswith("_ns"):
                    notes.append(
                        f"{name}: {language} {label(check.kind)} is below the steps of "
                        "the clock, so it is not recorded: raise --min-time-ms"
                    )
                elif check.status not in (Status.PASS, Status.UNSTABLE):
                    changed.add((language, name, check.kind))
                    if check.actual is None:
                        updated["speed"][run.host][language][column].pop(name)
                    else:
                        value = float(f"{check.actual:.6g}")
                        new.setdefault(column, {})[name] = value
                        _keep_previous(previous, column, name, check, worse)
                before = speeds.get(PREVIOUS, {}).get(column, {}).get(name)
                if before is not None:
                    _against_previous(check, before, worse)

        if new:
            machine = updated["speed"].setdefault(run.host, {})
            old = machine.get(language, {})
            about = {
                "environment": result["environment"],
                "context": result.get("context"),
                "recorded": run.recorded,
            }
            machine[language] = {
                **{key: value for key, value in about.items() if value},
                **{x: old[x] for x in MEASURES.values() if x in old},
            }
            for column, amounts in new.items():
                machine[language].setdefault(column, {}).update(amounts)
            if previous:
                machine[language][PREVIOUS] = previous

    for result in results:
        language = result["language"]
        for name, entry in reference["cases"].items():
            if run.case_filter not in name:
                continue
            if language in entry["languages"] and name not in result["cases"]:
                diff = f"value: {language} no longer runs this case"
                checks.append(
                    Check(name, language, "value", Status.FAIL, "missing", [diff])
                )
                changed.add((language, name, "value"))
                _forget(updated, name, language)
        # The new value of a case comes from one language: say which others differ.
        for name, source in sources.items():
            if name in result["cases"] and _outside(
                _value_differences(
                    updated["cases"][name],
                    result["cases"][name]["value"],
                    tolerance_of(reference, name, run),
                )
            ):
                notes.append(
                    f"{name}: {language} disagrees with {source}, "
                    f"whose value is the new one"
                )
    if kept:
        notes.append(
            f"{some({name for _, name in kept})}: no new file replaces a value that "
            "has a source or is a bound: edit the reference if it is wrong"
        )
    make_strict(checks, run)
    return Comparison(checks, notes, updated, changed, kept)


def refused(
    comparison: Comparison, results: Iterable[Json]
) -> dict[tuple[str, str], Any]:
    """The values that a run may not put in the reference, by language and case."""
    return {
        (result["language"], name): case["value"]
        for result in results
        for name, case in result["cases"].items()
        if (result["language"], name) in comparison.kept
    }


def make_strict(checks: Iterable[Check], run: Run) -> None:
    for check in checks:
        if check.status in run.strict:
            check.status = Status.FAIL


def check_agreement(
    checks: Iterable[Check],
    results: Sequence[Json],
    references: Mapping[str, Json],
    run: Run,
) -> None:
    """Fail the languages whose value is not that of the first one in the same run.

    Each language with a reference of its own can match it while a binding changes the
    values on the way. A case may say that it is ``independent``.
    """
    first = results[0]
    by_name = {(c.language, c.case): c for c in checks if c.kind == "value"}
    for result in results[1:]:
        language = result["language"]
        reference = references[language]
        for name, case in result["cases"].items():
            entry = reference["cases"].get(name, {})
            if (
                name not in first["cases"]
                or entry.get("independent")
                or entry.get("compare") == "bound"  # each is as small as it should be
            ):
                continue
            expected = {**entry, "value": first["cases"][name]["value"]}
            origin = first["language"]
            found = _value_differences(
                expected, case["value"], tolerance_of(reference, name, run), origin
            )
            if diffs := _outside(found):
                check = by_name[language, name]
                if check.status is not Status.FAIL:
                    check.status = Status.FAIL
                    check.summary = f"differs from {origin} in this run"
                check.diffs += diffs


def missing_cases(results: Sequence[Json]) -> dict[str, list[str]]:
    """The cases of the first language that each other one does not run."""
    return {
        result["language"]: [n for n in results[0]["cases"] if n not in result["cases"]]
        for result in results[1:]
    }


@dataclass(frozen=True)
class Relative:
    """Speeds of several runs relative to the first one."""

    groups: list[str]
    ratios: list[list[float]]  # of each group, one for each run
    cases: dict[str, int]  # how many each group holds
    left_out: int  # cases that not every run has, or that are in no group


def relative_times(
    runs: Sequence[Mapping[str, float]], groups: Sequence[tuple[str, Sequence[str]]]
) -> Relative:
    """For each group, the median over its cases of time / time in the first run.

    A case belongs to the first group with a text that its name contains. Only cases
    that every run has count, so that all runs are measured on the same ones.
    """
    every = set().union(*runs)
    shared = set(runs[0]).intersection(*runs[1:])
    members: dict[str, list[str]] = {name: [] for name, _ in groups}
    for case in sorted(shared):
        for name, texts in groups:
            if any(text in case for text in texts):
                members[name].append(case)
                break
    used = {name: cases for name, cases in members.items() if cases}
    return Relative(
        groups=list(used),
        ratios=[
            [statistics.median(run[c] / runs[0][c] for c in cases) for run in runs]
            for cases in used.values()
        ],
        cases={name: len(cases) for name, cases in used.items()},
        left_out=len(every) - sum(map(len, used.values())),
    )


def speed_ratios(results: Sequence[Json]) -> dict[str, dict[str, float]]:
    """Case -> language -> its time divided by that of the first language.

    The time is the elapsed one, which means the same in every language and with any
    number of threads, or the CPU time where a result lacks it. A case that the first or
    every other language lacks is left out.
    """
    rows: dict[str, dict[str, dict[str, float]]] = {}
    for result in results:
        for name, case in result["cases"].items():
            if result["optimized"] and (samples := measured(case)):
                medians = {kind: statistics.median(x) for kind, x in samples.items()}
                rows.setdefault(name, {})[result["language"]] = medians
    ratios: dict[str, dict[str, float]] = {}
    for name, row in rows.items():
        baseline = results[0]["language"]
        kind = "real_time" if all("real_time" in x for x in row.values()) else "speed"
        times = {language: x[kind] for language, x in row.items() if x.get(kind)}
        if baseline in times and len(times) > 1:
            ratios[name] = {x: ns / times[baseline] for x, ns in times.items()}
    return ratios


def saved_results(
    reference: Json, saved: Any, host: str | None, default_host: str
) -> tuple[list[Json], str, str, list[str]]:
    """The results that a saved report, or another reference, holds.

    Also gives the machine whose speeds to compare, which is ``host`` or else the one
    that ``saved`` was measured on, the filter of the run, and notes.
    """
    if isinstance(saved, dict) and "results" in saved:
        report = check_report(saved, reference["suite"])
        return report["results"], host or report["context"]["cpu"], report["filter"], []
    saved = check_reference(saved)
    if saved["suite"] != reference["suite"]:
        raise SchemaError(f"holds suite {saved['suite']!r}, not {reference['suite']!r}")
    # `xbench run` changes the speeds of the machine it runs on.
    changed = [h for h, s in saved["speed"].items() if s != reference["speed"].get(h)]
    host = host or (default_host if default_host in changed else None)
    host = host or (changed[0] if changed else default_host)
    notes = []
    if others := [h for h in changed if h != host]:
        notes = [f"speeds also differ for {'; '.join(others)}: choose one with --host"]
    return as_results(reference, saved, host), host, "", notes


def compare_saved(
    reference: Json,
    saved: Any,
    host: str | None,
    default_host: str,
    strict: frozenset[Status] = frozenset(),
) -> tuple[Comparison, list[Json], Run]:
    """Compare a saved report, or another reference file, with ``reference``."""
    results, host, case_filter, notes = saved_results(
        reference, saved, host, default_host
    )
    run = Run(host, case_filter, strict=strict)
    comparison = compare(reference, results, run)
    comparison.notes += notes
    if "results" in saved:
        return comparison, results, run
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
    return comparison, results, run


def as_results(reference: Json, saved: Json, host: str) -> list[Json]:
    """What the harnesses would have written to give the reference ``saved``."""
    languages: dict[str, None] = {}  # an ordered set
    for file in (saved, reference):
        for case in file["cases"].values():
            languages.update(dict.fromkeys(case["languages"]))
    results: list[Json] = []
    for language in languages:
        speeds = saved["speed"].get(host, {}).get(language, {})
        about = speeds or reference["speed"].get(host, {}).get(language, {})
        cases: Json = {}
        for name, case in saved["cases"].items():
            if language not in case["languages"]:
                continue
            amounts = {
                column: [speeds[column][name]]
                for column in MEASURES.values()
                if name in speeds.get(column, {})
            }
            cpu = amounts.pop(MEASURES["speed"], [])
            cases[name] = {
                "value": case["value"],
                "samples_ns": cpu,
                "measures": amounts,
            }
        results.append(
            {
                "suite": saved["suite"],
                "language": language,
                "environment": about.get("environment"),
                "context": about.get("context", {}),
                "optimized": True,
                "cases": cases,
            }
        )
    return results


def _forget(updated: Json, name: str, language: str) -> None:
    """Drop a case that ``language`` no longer runs."""
    languages = updated["cases"][name]["languages"]
    languages.remove(language)
    if not languages:
        del updated["cases"][name]
    for machine in updated["speed"].values():
        for column in MEASURES.values():
            machine.get(language, {}).get(column, {}).pop(name, None)
            before = machine.get(language, {}).get(PREVIOUS, {})
            before.get(column, {}).pop(name, None)


def keep_other_cases(candidate: Json, updated: Json, case_filter: str) -> Json:
    """``candidate``, a new file of an earlier run, after a run of some cases.

    The cases whose name contains ``case_filter`` come from ``updated``, so that none is
    out of date. The others did not run and stay as they are.
    """
    merged = copy.deepcopy(candidate)
    merged["tolerance"] = updated["tolerance"]
    _take(merged["cases"], updated["cases"], case_filter)
    speed: dict[str, Json] = {}
    for host in {**candidate["speed"], **updated["speed"]}:
        machine = merged["speed"].get(host, {})
        source = updated["speed"].get(host, {})
        for language in {**machine, **source}:
            new = source.get(language, {})
            taken = {**new, **machine.get(language, {})}
            for column in MEASURES.values():
                _take(taken.setdefault(column, {}), new.get(column, {}), case_filter)
                if not taken[column]:
                    del taken[column]
            before = copy.deepcopy(taken.get(PREVIOUS, {}))
            for column in MEASURES.values():
                kept = before.setdefault(column, {})
                _take(kept, new.get(PREVIOUS, {}).get(column, {}), case_filter)
                if not kept:
                    del before[column]
            taken = {key: value for key, value in taken.items() if key != PREVIOUS}
            if before:
                taken[PREVIOUS] = before
            if all(taken.get(c) == new.get(c) for c in MEASURES.values()):
                taken = new  # nothing of the earlier run is left
            if any(column in taken for column in MEASURES.values()):
                speed.setdefault(host, {})[language] = taken
    merged["speed"] = speed
    return merged


def _take(target: Json, source: Json, case_filter: str) -> None:
    """Make the cases of ``target`` that the filter names those of ``source``."""
    for name in {**target, **source}:
        if case_filter not in name:
            continue
        if name in source:
            target[name] = source[name]
        else:
            del target[name]
