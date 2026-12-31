# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Shows the outcome of a run: in the terminal, as JSON, as JUnit XML and in GitHub.

Nothing here decides anything: :mod:`xbench.compare` has set the status of each check.
"""

from __future__ import annotations

import os
import re
import statistics
import sys
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from xbench import chart, compare as cmp
from xbench.compare import Check, Comparison, Run, Status
from xbench.schema import Json, REPORT_SCHEMA

RED, GREEN, YELLOW = "31", "32", "33"
COLOR = {
    Status.PASS: GREEN,
    Status.NEW: YELLOW,
    Status.IMPROVED: GREEN,
    Status.UNSTABLE: YELLOW,
    Status.WARN: YELLOW,
    Status.FAIL: RED,
}
MAX_ANNOTATIONS = 10  # GitHub shows no more of each step
MAX_ROWS = 50  # of a table in a job summary


@dataclass
class Outcome:
    suite: str
    comparison: Comparison
    results: Sequence[Json]
    run: Run
    context: Json = field(default_factory=dict)
    # Language -> why its program gave no result.
    errors: Mapping[str, str] = field(default_factory=dict)

    @property
    def checks(self) -> list[Check]:
        """By case, so that its languages are together."""
        return sorted(self.comparison.checks, key=lambda c: c.case)

    @property
    def failures(self) -> list[Check]:
        return [c for c in self.checks if c.status is Status.FAIL]

    @property
    def ratios(self) -> dict[str, dict[str, float]]:
        return dict(sorted(cmp.speed_ratios(self.results).items()))

    @property
    def total(self) -> str:
        """The last line: whether the run passes, and why."""
        count = len(self.checks)
        if failed := self.failures:
            values = sum(c.kind == "value" for c in failed)
            memory = sum(c.kind.startswith("alloca") for c in failed)
            speeds = f"{len(failed) - values - memory} speed(s)"
            what = f"{values} value(s) and {speeds}"
            if memory:
                what = f"{values} value(s), {speeds} and {memory} allocation(s)"
            return f"FAIL: {what} differ, of {count} checks"
        others = [
            f"{number} {status.value}"
            for status in (Status.NEW, Status.IMPROVED, Status.UNSTABLE, Status.WARN)
            if (number := sum(c.status is status for c in self.checks))
        ]
        passed = sum(c.status is Status.PASS for c in self.checks)
        return ", ".join([f"PASS: {passed} checks within tolerance", *others])

    @property
    def coverage(self) -> Iterator[str]:
        """The languages that lack cases of the first one."""
        for language, missing in cmp.missing_cases(self.results).items():
            if missing:
                first = self.results[0]
                count = len(first["cases"])
                yield (
                    f"{language} runs {count - len(missing)} of the {count} cases of "
                    f"{first['language']}, not {cmp.some(missing)}"
                )


def use_color(choice: str) -> bool:
    return choice == "always" or (
        choice == "auto" and sys.stdout.isatty() and "NO_COLOR" not in os.environ
    )


def show(outcome: Outcome, color: bool) -> None:
    def paint(text: str, code: str) -> str:
        return f"\033[{code}m{text}\033[0m" if color else text

    rows = [
        (c, (f"{c.status.name:4}", c.case, c.language, cmp.label(c.kind)))
        for c in outcome.checks
    ]
    widths = [max(map(len, column)) for column in zip(*(cells for _, cells in rows))]
    for c, cells in rows:
        word, *others = (f"{cell:{width}}" for cell, width in zip(cells, widths))
        code = COLOR[c.status]
        print("  ".join([paint(word, code), *others, c.summary]))
        for diff in c.diffs:
            print(f"        {paint(diff, code)}")
    _show_failures(outcome, paint)
    _show_ratios(outcome)
    for line in outcome.coverage:
        print(line)
    for note in outcome.comparison.notes:
        print(paint(f"note: {note}", YELLOW))
    print(paint(outcome.total, RED if outcome.failures else GREEN))


def _show_failures(outcome: Outcome, paint: Callable[[str, str], str]) -> None:
    """Draw how far each measure that fails the run is from its reference."""
    codes: dict[str, str] = {}
    failed: list[tuple[str, float]] = []
    for c in outcome.failures:
        if c.kind != "value" and c.actual is not None and c.reference:
            name = f"{c.case}/{c.language}"
            if c.kind != "speed":
                name += f" {cmp.label(c.kind)}"
            codes[name] = COLOR[c.status]
            failed.append((name, c.actual / c.reference))
    for name, line in chart.of_failures(failed):
        print(paint(line, codes[name]) if name else line)


def _columns(outcome: Outcome) -> list[str]:
    """The languages of the table of ratios, without the first."""
    others = [result["language"] for result in outcome.results[1:]]
    return [o for o in others if any(o in row for row in outcome.ratios.values())]


def _show_ratios(outcome: Outcome) -> None:
    """What each binding costs: its times relative to those of the first runner."""
    others, ratios = _columns(outcome), outcome.ratios
    if not others:
        return
    title = f"time / {outcome.results[0]['language']}"
    width = max(len(title), *map(len, ratios))
    print("  ".join([f"{title:{width}}", *(f"{o:>8}" for o in others)]))
    for case, row in ratios.items():
        cells = [f"{row[o]:.2f}x" if o in row else "-" for o in others]
        print("  ".join([f"{case:{width}}", *(f"{cell:>8}" for cell in cells)]))


def _benchmarks(outcome: Outcome) -> Iterator[Json]:
    """The times with the names that Google Benchmark gives them."""
    references = {(c.language, c.case, c.kind): c.reference for c in outcome.checks}
    for result in outcome.results:
        for name, case in result["cases"].items():
            samples = cmp.measured(case)
            if not result["optimized"] or "speed" not in samples:
                continue
            medians = {kind: statistics.median(x) for kind, x in samples.items()}
            language = result["language"]
            entry = {
                "name": f"{name}/{language}",
                "cpu_time": medians.pop("speed"),
                "time_unit": "ns",
                "spread": cmp.spread(samples["speed"]),
                "reference_cpu_time": references.get((language, name, "speed")),
                **medians,
            }
            if "iterations" in case:
                entry["iterations"] = case["iterations"]
            if case.get("items") and (time := cmp.elapsed(case)):
                entry["items_per_second"] = 1e9 * case["items"] / time
            yield entry


def as_json(outcome: Outcome) -> Json:
    """The outcome as data, for other tools.

    ``context`` and ``benchmarks`` use the field names of Google Benchmark, so that a
    tool that reads its JSON reads these too.
    """
    return {
        "schema": REPORT_SCHEMA,
        "suite": outcome.suite,
        "filter": outcome.run.case_filter,
        "passed": not outcome.failures,
        "context": outcome.context,
        "benchmarks": list(_benchmarks(outcome)),
        "checks": [
            {
                "case": c.case,
                "language": c.language,
                "kind": c.kind,
                "status": c.status.value,
                "summary": c.summary,
                "diffs": c.diffs,
            }
            for c in outcome.comparison.checks
        ],
        "missing": {
            language: cases
            for language, cases in cmp.missing_cases(outcome.results).items()
            if cases
        },
        "notes": outcome.comparison.notes,
        "results": list(outcome.results),  # what `xbench compare` reads
    }


def _xml_text(text: str) -> str:
    """``text`` without the control characters that XML cannot hold."""
    return re.sub(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "?", text)


def as_junit(outcome: Outcome) -> str:
    """A test for each case of each language, for the test page of a CI server."""
    root = ET.Element("testsuites", name=_xml_text(outcome.suite))
    tests: dict[str, dict[str, list[Check]]] = {}
    for c in outcome.checks:
        tests.setdefault(c.language, {}).setdefault(c.case, []).append(c)
    for language in [*tests, *(e for e in outcome.errors if e not in tests)]:
        cases = tests.get(language, {})
        failed = [
            name
            for name, checks in cases.items()
            if any(c.status is Status.FAIL for c in checks)
        ]
        error = outcome.errors.get(language)
        name = _xml_text(f"{outcome.suite}.{language}")
        suite = ET.SubElement(
            root,
            "testsuite",
            name=name,
            tests=str(len(cases) + (error is not None)),
            failures=str(len(failed)),
            errors=str(int(error is not None)),
        )
        if error is not None:
            test = ET.SubElement(suite, "testcase", classname=name, name="(the runner)")
            ET.SubElement(test, "error", message=_xml_text(error))
        for case, checks in cases.items():
            test = ET.SubElement(
                suite, "testcase", classname=name, name=_xml_text(case)
            )
            diffs = [d for c in checks if c.status is Status.FAIL for d in c.diffs]
            if case in failed:
                message = _xml_text(diffs[0] if diffs else "outside tolerance")
                failure = ET.SubElement(test, "failure", message=message)
                failure.text = _xml_text("\n".join(diffs))
            output = ET.SubElement(test, "system-out")
            output.text = _xml_text(
                "\n".join(
                    f"{c.status.name} {cmp.label(c.kind)}: {c.summary}" for c in checks
                )
            )
    ET.indent(root)
    return ET.tostring(root, encoding="unicode", xml_declaration=True) + "\n"


def _cell(text: Any) -> str:
    """``text`` as a cell of a Markdown table."""
    text = re.sub(r"([\\`*_\[\]|<>])", r"\\\1", str(text))
    return " ".join(text.split())


def _table(titles: Sequence[str], rows: Sequence[Sequence[Any]]) -> Iterator[str]:
    yield "| " + " | ".join(map(_cell, titles)) + " |"
    yield "|" + " --- |" * len(titles)
    for row in rows[:MAX_ROWS]:
        yield "| " + " | ".join(map(_cell, row)) + " |"
    if len(rows) > MAX_ROWS:
        yield f"\n… and {len(rows) - MAX_ROWS} more\n"


def as_markdown(outcome: Outcome) -> str:
    """The failures, what else is not a plain pass, and what each binding costs."""
    lines = [f"### xbench: {_cell(outcome.suite)}", "", f"**{_cell(outcome.total)}**"]
    lines.append("")
    for language, error in outcome.errors.items():
        lines += [f"- {_cell(language)}: {_cell(error)}", ""]
    rows: list[tuple[str, ...]]
    if outcome.failures:
        rows = [
            (c.case, c.language, cmp.label(c.kind), diff)
            for c in outcome.failures
            for diff in c.diffs
        ]
        lines += [*_table(("case", "language", "check", "difference"), rows), ""]
    if others := [
        (c.status.name, c.case, c.language, cmp.label(c.kind), c.summary)
        for c in outcome.checks
        if c.status in (Status.WARN, Status.IMPROVED, Status.UNSTABLE)
    ]:
        columns = ("status", "case", "language", "check", "result")
        lines += [*_table(columns, others), ""]
    if languages := _columns(outcome):
        lines += ["<details><summary>What each binding costs</summary>", ""]
        titles = (f"time / {outcome.results[0]['language']}", *languages)
        rows = [
            (case, *(f"{row[o]:.2f}x" if o in row else "-" for o in languages))
            for case, row in outcome.ratios.items()
        ]
        lines += [*_table(titles, rows), "", "</details>", ""]
    lines += [f"- {_cell(line)}" for line in outcome.coverage]
    lines += [f"- {_cell(note)}" for note in outcome.comparison.notes[:MAX_ROWS]]
    return "\n".join(lines).rstrip() + "\n\n"


def _command(text: str, more: str = "") -> str:
    """``text`` as a part of a command to GitHub, which ends at a line break."""
    for character in "%\r\n" + more:
        text = text.replace(character, f"%{ord(character):02X}")
    return text


def tell_github(outcome: Outcome) -> None:
    """In GitHub Actions, annotate the failures and write the summary of the job."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    problems = [(f"{outcome.suite}: {x}", e) for x, e in outcome.errors.items()]
    problems += [
        (f"{outcome.suite}: {c.case}, {c.language}", "\n".join(c.diffs) or c.summary)
        for c in outcome.failures
    ]
    for title, message in problems[:MAX_ANNOTATIONS]:
        print(f"::error title={_command(title, ':,')}::{_command(message)}")
    warnings = [c for c in outcome.checks if c.status is Status.WARN]
    for c in warnings[:MAX_ANNOTATIONS]:
        title = _command(f"{outcome.suite}: {c.case}, {c.language}", ":,")
        print(f"::warning title={title}::{_command(c.summary)}")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary).open("a", encoding="utf-8") as file:
            file.write(as_markdown(outcome))
