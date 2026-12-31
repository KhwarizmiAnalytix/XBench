# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""``xbench`` command line.

xbench run --reference curves.json --runner cpp=build/bench
xbench compare curves.json [report.json]
xbench accept curves.json
xbench chart before=a.json after=b.json
xbench cmake-dir

Exit status of run and compare: 0 when nothing is outside tolerance, 1 when something
is, 2 when a runner or a file cannot be used. accept: 0, or 2 when it accepted nothing.
"""

from __future__ import annotations

import argparse
import os
import shlex
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from xbench import (
    accept as acc,
    chart,
    compare as cmp,
    diff,
    folder as fld,
    provenance,
    report,
    schema,
)
from xbench.compare import Comparison, Run, Status
from xbench.report import Outcome
from xbench.schema import Json, SchemaError


def _runner(text: str) -> tuple[str, list[str]]:
    language, separator, command = text.partition("=")
    words = shlex.split(command)
    if not language or not separator or not words:
        raise argparse.ArgumentTypeError(f"{text!r} is not LANGUAGE=COMMAND")
    return language, words


def _named_text(text: str) -> tuple[str, str]:
    name, separator, value = text.partition("=")
    if not name or not separator:
        raise argparse.ArgumentTypeError(f"{text!r} is not NAME=TEXT")
    return name, value.strip()


def _tolerance(text: str) -> tuple[str, float]:
    name, value = _named_text(text)
    try:
        limit = float(value)
        schema.check_tolerance({name: limit}, "", complete=False)
    except (ValueError, SchemaError) as error:
        raise argparse.ArgumentTypeError(str(error).removeprefix(": ")) from error
    return name, limit


def _positive(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def _labelled(text: str) -> tuple[str, Path]:
    label, separator, path = text.partition("=")
    if not separator:
        return Path(text).stem, Path(text)
    if not label or not path:
        raise argparse.ArgumentTypeError(f"{text!r} is not [LABEL=]FILE")
    return label, Path(path)


def _group(text: str) -> tuple[str, list[str]]:
    name, value = _named_text(text)
    texts = [part for part in value.split(",") if part]
    if not texts:
        raise argparse.ArgumentTypeError(f"{text!r} is not NAME=TEXT[,TEXT]")
    return name, texts


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="xbench", description=__doc__)
    parser.formatter_class = argparse.RawDescriptionHelpFormatter
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run the benchmarks and compare the results")
    run.add_argument(
        "--reference",
        type=Path,
        required=True,
        help="the reference JSON, or a folder with a file per language and case",
    )
    run.add_argument(
        "--runner",
        type=_runner,
        action="append",
        required=True,
        metavar="LANGUAGE=COMMAND",
        help="a benchmark program; repeat for each language. The first language whose "
        "value differs supplies the new one, so put cpp first. Use / in paths",
    )
    run.add_argument(
        "--output",
        type=Path,
        help="the updated reference (default: <reference>.new.json beside it; for a "
        "folder, <case>.new.json beside each file that differs). A .diff.json file "
        "beside each new one shows what it changes",
    )
    run.add_argument(
        "--filter",
        default=os.environ.get("XBENCH_FILTER", ""),
        metavar="TEXT",
        help="run only the cases whose name contains TEXT (default: $XBENCH_FILTER)",
    )
    run.add_argument(
        "--export-json",
        type=Path,
        metavar="FILE",
        help="also write the outcome as JSON, for xbench compare and other tools",
    )
    run.add_argument("--host", help="machine name of the speeds (default: detected)")
    run.add_argument(
        "--context",
        type=_named_text,
        action="append",
        default=[],
        metavar="NAME=TEXT",
        help="what else the speeds depend on, such as threads=8; repeat for more",
    )
    run.add_argument(
        "--tolerance",
        type=_tolerance,
        action="append",
        default=[],
        metavar="NAME=NUMBER",
        help="a tolerance for the cases that have no reference yet, such as "
        "real_time=0.2; repeat for more",
    )
    run.add_argument("--values-only", action="store_true", help="measure no speed")
    run.add_argument("--repetitions", type=_positive, default=5)
    run.add_argument(
        "--min-time-ms", type=_positive, default=100, help="length of a repetition"
    )
    run.add_argument(
        "--retries",
        type=int,
        default=2,
        help="more runs of a language with a new or different speed; the median of the "
        "runs counts (default: 2)",
    )
    compare = commands.add_parser(
        "compare", help="show how saved results differ from a reference; run nothing"
    )
    compare.add_argument("reference", type=Path, help="the reference JSON or folder")
    compare.add_argument(
        "result",
        type=Path,
        nargs="?",
        help="a file of run --export-json, or another reference "
        "(default: <reference>.new.json, to review it before you accept it)",
    )
    compare.add_argument(
        "--host", help="machine whose speeds to compare (default: that of the result)"
    )
    for command in (run, compare):
        command.add_argument(
            "--fail-on-improvement",
            action="store_true",
            help="fail when a speed is better than its tolerance too",
        )
        command.add_argument(
            "--fail-on-unstable",
            action="store_true",
            help="fail when a speed differs, but varies too much to tell",
        )
        command.add_argument(
            "--junit",
            type=Path,
            metavar="FILE",
            help="also write the outcome as JUnit XML, for the test page of CI",
        )
        command.add_argument(
            "--github",
            action="store_true",
            help="in GitHub Actions, annotate failures and write the job summary",
        )
        command.add_argument(
            "--color", choices=("auto", "always", "never"), default="auto"
        )
    accept = commands.add_parser("accept", help="put the new files in place")
    accept.add_argument("reference", type=Path, help="the reference JSON or folder")
    accept.add_argument(
        "--filter",
        default="",
        metavar="TEXT",
        help="of a folder, only the cases whose file name contains TEXT",
    )
    accept.add_argument(
        "--dry-run",
        action="store_true",
        help="check the new files and list them, but change nothing",
    )
    graph = commands.add_parser(
        "chart", help="draw the speed of saved runs relative to the first one"
    )
    graph.add_argument(
        "reports",
        type=_labelled,
        nargs="+",
        metavar="[LABEL=]FILE",
        help="files of run --export-json from one machine, the baseline first",
    )
    graph.add_argument(
        "--group",
        type=_group,
        action="append",
        default=[],
        metavar="NAME=TEXT[,TEXT]",
        help="a series of the cases whose name contains a TEXT; repeat for more. A case "
        "goes to the first group that takes it (default: one group of all cases)",
    )
    graph.add_argument(
        "--filter", default="", metavar="TEXT", help="only cases whose name contains it"
    )
    graph.add_argument("--svg", type=Path, metavar="FILE", help="also draw it as SVG")
    commands.add_parser("cmake-dir", help="print the value for XBench_DIR")
    return parser


def _run_harness(
    language: str, command: list[str], suite: str | None, args: argparse.Namespace
) -> Json:
    """Run one benchmark program and read the results it writes."""
    with tempfile.TemporaryDirectory(prefix="xbench-") as folder:
        output = Path(folder) / "result.json"
        environment = {
            **os.environ,
            "XBENCH_OUTPUT": str(output),
            "XBENCH_FILTER": args.filter,
            "XBENCH_VALUES_ONLY": "1" if args.values_only else "0",
            "XBENCH_REPETITIONS": str(args.repetitions),
            "XBENCH_MIN_TIME_MS": str(args.min_time_ms),
        }
        status = subprocess.run(command, env=environment).returncode
        if status != 0:
            raise SchemaError(f"the runner exited with status {status}")
        if not output.exists():
            raise SchemaError("the runner wrote no result")
        result = schema.check_result(schema.read_json(output), language, suite)
    given = {name: text for name, text in args.context if text}
    result["context"] = {**result.get("context", {}), **given}
    return result


def _measure_again(
    comparison: Comparison, results: list[Json], args: argparse.Namespace
) -> bool:
    """Repeat the languages whose speed is not within tolerance, in new processes.

    One process can be several percent off for its whole life (memory layout, JIT
    compilation), so neither a difference nor a new reference may rest on one run.
    """
    unsettled = {
        c.language
        for c in comparison.checks
        if c.kind != "value" and c.status is not Status.PASS
    }
    commands = dict(args.runner)
    for i, result in enumerate(results):
        language = result["language"]
        if language in unsettled:
            print(f"measuring {language} again", flush=True)
            runs = [result]
            for _ in range(args.retries):
                command, suite = commands[language], result["suite"]
                runs.append(_run_harness(language, command, suite, args))
            results[i] = cmp.combine(runs)
    return bool(unsettled)


def _strict(args: argparse.Namespace) -> frozenset[Status]:
    """What fails the run besides FAIL."""
    choices = {
        Status.IMPROVED: args.fail_on_improvement,
        Status.UNSTABLE: args.fail_on_unstable,
    }
    return frozenset(status for status, chosen in choices.items() if chosen)


def _tell(outcome: Outcome, args: argparse.Namespace) -> None:
    report.show(outcome, report.use_color(args.color))
    if args.junit:
        args.junit.parent.mkdir(parents=True, exist_ok=True)
        args.junit.write_text(report.as_junit(outcome), encoding="utf-8")
    if args.github:
        report.tell_github(outcome)


def _new_file(reference: Path) -> Path:
    return reference.with_suffix(".new.json")


def _read_reference(path: Path) -> Json:
    try:
        return schema.check_reference(schema.read_json(path))
    except SchemaError as error:
        raise SchemaError(f"{path}: {error}") from error


def _is_in(path: Path, place: Path) -> bool:
    """Whether ``path`` is ``place`` or in it, also when the two are spelled apart."""
    path, place = path.resolve(), place.resolve()
    around = (path, *path.parents)
    return place in around or (
        place.exists() and any(p.exists() and p.samefile(place) for p in around)
    )


def _protect(files: Mapping[str, Path | None], places: Mapping[str, Path]) -> None:
    """Refuse ``files``, by option, that would write over ``places``, by what it is."""
    for option, path in files.items():
        for what, place in places.items():
            if path and _is_in(path, place):
                raise SchemaError(f"{option} {path} would write {what}")


def _compare(args: argparse.Namespace) -> int:
    folder = fld.is_folder(args.reference)
    references = fld.read(args.reference) if folder else _read_reference(args.reference)
    if folder and not references:
        raise SchemaError(f"{args.reference}: holds no reference")
    new = fld.new_files(args.reference) if folder else [_new_file(args.reference)]
    path = args.result or (args.reference if folder else new[0])
    if args.result is None and not (new and new[0].exists()):
        raise SchemaError(
            f"{path} holds no {diff.NEW} file: xbench run writes one for what differs"
            if folder
            else f"{path} does not exist: xbench run writes it when something differs"
        )
    _protect(
        {"--junit": args.junit},
        {"into the reference": args.reference, "over the result": path},
    )
    host, strict = provenance.host_name(), _strict(args)
    try:
        saved: Any
        if path.is_dir():
            saved = fld.read(path, new if args.result is None else ())
        else:
            saved = schema.read_json(path)
        if not folder:
            comparison, results, run = cmp.compare_saved(
                references, saved, args.host, host, strict
            )
        elif path.is_dir() or (isinstance(saved, dict) and "results" in saved):
            comparison, results, run = fld.compare_saved(
                args.reference, references, saved, args.host, host, strict
            )
        else:
            raise SchemaError("neither a folder nor a report of --export-json")
    except SchemaError as error:
        raise SchemaError(f"{path}: {error}") from error
    print(f"reference: {args.reference}\nresult: {path}\nmachine: {run.host}")
    _tell(Outcome(results[0]["suite"], comparison, results, run), args)
    return 1 if comparison.failed else 0


def _accept(args: argparse.Namespace) -> int:
    if fld.is_folder(args.reference):
        new = [
            path
            for path in fld.new_files(args.reference)
            if args.filter in path.relative_to(args.reference).as_posix()
        ]
    elif args.filter:
        raise SchemaError("--filter needs a folder")
    else:
        new = [p for p in [_new_file(args.reference)] if p.exists()]
    notes = acc.older_than_reference(new)
    if fld.is_folder(args.reference):
        acc.check_folder(new, args.reference)
    else:
        for path in new:
            notes += acc.check_file(path, args.reference)
    for note in [*notes, *acc.from_several_runs(new)]:
        print(f"note: {note}")
    if args.dry_run:
        for path in new:
            print(path)
        print(f"{len(new)} file(s) can be accepted; nothing was changed")
        return 0
    acc.put_in_place(new)
    print(f"accepted {len(new)} file(s)")
    return 0


def _chart(args: argparse.Namespace) -> int:
    labels = [label for label, _ in args.reports]
    groups = args.group or [("all cases", [""])]
    if len(args.reports) < 2:
        raise SchemaError("chart needs a baseline and at least one more report")
    if len({name for name, _ in groups}) != len(groups):
        raise SchemaError("two groups have one name")
    if len(groups) > chart.MAX_GROUPS:
        raise SchemaError(f"at most {chart.MAX_GROUPS} groups can be told apart")
    if args.svg:
        _protect({"--svg": args.svg}, {f"over {p}": p for _, p in args.reports})
    runs, machines = [], set()
    for _, path in args.reports:
        try:
            report_file = schema.read_json(path)
            times = schema.case_times(report_file)
        except SchemaError as error:
            raise SchemaError(f"{path}: {error}") from error
        machines.add(str(report_file.get("context", {}).get("cpu", "")))
        runs.append({n: t for n, t in times.items() if args.filter in n})
    data = cmp.relative_times(runs, groups)
    if not data.groups:
        raise SchemaError("no case is in every report and in a group")
    print(chart.as_text(labels, data))
    if len(machines) > 1:
        print(f"note: the reports come from different machines: {sorted(machines)}")
    if data.left_out:
        print(f"note: {data.left_out} case(s) are not in every report, or in no group")
    if args.svg:
        args.svg.parent.mkdir(parents=True, exist_ok=True)
        args.svg.write_text(chart.as_svg(labels, data), encoding="utf-8")
        print(f"Chart: {args.svg}")
    return 0


def _run(args: argparse.Namespace) -> int:
    languages = [language for language, _ in args.runner]
    if len(set(languages)) != len(languages):
        raise SchemaError("a language has two runners")
    folder = fld.is_folder(args.reference)
    if folder and args.output and args.output.resolve() == args.reference.resolve():
        args.output = None  # where the new files go anyway
    exports = {"--export-json": args.export_json, "--junit": args.junit}
    into = {"into the reference": args.reference}
    _protect({"--output": args.output, **exports}, into)
    if not folder:
        output = args.output or _new_file(args.reference)
        shown = diff.diff_path(output)
        _protect(exports, {"over the new values": output, "over the diff": shown})
    if args.export_json:
        _protect({"--junit": args.junit}, {"over --export-json": args.export_json})
    for path in exports.values():
        if path:  # a run that fails must not leave the outcome of another
            path.unlink(missing_ok=True)
    saved: Json | None = None
    files: dict[Path, Json] = {}  # of a folder, what each one holds
    if folder:
        saved = fld.read(args.reference, files=files) or None
    elif args.reference.exists():
        saved = _read_reference(args.reference)

    host = args.host or provenance.host_name()
    context = provenance.context(host, args.reference)
    recorded, tolerance = provenance.recorded(context), dict(args.tolerance)
    run = Run(host, args.filter, recorded, _strict(args), tolerance)
    print(f"machine: {host}", flush=True)
    if args.filter:
        print(f"filter: only cases whose name contains {args.filter!r}", flush=True)

    results: list[Json] = []
    errors: dict[str, str] = {}
    suite: str | None = None
    if saved:
        first: Json = next(iter(saved.values())) if folder else saved
        suite = first["suite"]
    for language, command in args.runner:
        try:
            result = _run_harness(language, command, suite, args)
        except (SchemaError, OSError) as error:
            print(f"xbench: {language}: {error}", file=sys.stderr)
            errors[language] = str(error)
        else:
            suite = result["suite"]
            results.append(result)

    if saved is None:
        print(f"note: {args.reference} does not exist yet")
        saved = {} if folder else schema.new_reference(suite or "")
    reference: Json = saved
    if args.filter and not errors and not any(r["cases"] for r in results):
        raise SchemaError(f"no case name contains {args.filter!r}")

    def compare() -> Comparison:
        if folder:
            return fld.compare(args.reference, reference, results, run)
        return cmp.compare(reference, results, run)

    comparison = compare()
    if not errors and args.retries > 0 and _measure_again(comparison, results, args):
        comparison = compare()
    outcome = Outcome(suite or "", comparison, results, run, context, errors)
    _tell(outcome, args)
    if errors:
        print("A runner failed: no new reference was written.", file=sys.stderr)
        return 2
    if args.export_json:
        schema.write_json(args.export_json, report.as_json(outcome))
    if folder:
        _write_new_files(args, files, comparison, results, host)
    else:
        _write_new_file(args, reference, comparison, results)
    return 1 if comparison.failed else 0


def _write_new_files(
    args: argparse.Namespace,
    files: Mapping[Path, Json],
    comparison: Comparison,
    results: Sequence[Json],
    host: str,
) -> None:
    folder = args.output or args.reference
    if args.output is None:
        ran = [result["language"] for result in results]
        fld.remove_new(folder, ran, args.filter)
    written = fld.write_new(folder, comparison, results, host)
    shown = fld.write_diffs(args.reference, folder, files, written, comparison, results)
    if shown:
        print(f"Differences: {len(shown)} file(s) in {folder}")
    if written:
        print(f"New values: {len(written)} file(s) in {folder}")
        if args.output is None:
            print(f"To accept them: xbench accept {args.reference}")


def _write_new_file(
    args: argparse.Namespace,
    reference: Json,
    comparison: Comparison,
    results: Sequence[Json],
) -> None:
    output = args.output or _new_file(args.reference)
    updated = comparison.updated
    if args.filter and args.output is None and output.exists():
        updated = _update_new_file(output, reference, comparison, args.filter)
    elif comparison.changed:
        schema.write_json(output, comparison.updated)
    elif args.output is None:
        output.unlink(missing_ok=True)  # left by an earlier run, now out of date
    if args.reference.exists():
        _write_diff(args, reference, updated, comparison, results)
    if comparison.changed:
        print(f"New values: {output}")
        print(f"To accept them: xbench accept {args.reference}")


def _write_diff(
    args: argparse.Namespace,
    reference: Json,
    updated: Json,
    comparison: Comparison,
    results: Sequence[Json],
) -> None:
    """Show what ``updated`` changes, and the values that it does not take."""
    output = args.output or _new_file(args.reference)
    path = diff.diff_path(output)
    outside: dict[str, list[str]] = {}
    if args.filter and args.output is None and path.exists():
        # The other cases did not run: what an earlier run said of them still holds.
        earlier = schema.read_json(path).get("outside_tolerance", {})
        outside = {x: texts for x, texts in earlier.items() if args.filter not in x}
    for check in comparison.checks:
        texts = [f"{check.language}: {text}" for text in diff.outside([check])]
        if texts:
            outside.setdefault(check.case, []).extend(texts)
    cases = dict(updated["cases"])
    for (_, name), value in reversed(cmp.refused(comparison, results).items()):
        cases[name] = {**cases[name], "value": value}  # that of the first language
    changes = list(diff.changes(reference, {**updated, "cases": cases}))
    if changes:
        document = {
            "kind": diff.DIFF_KIND,
            "schema": diff.DIFF_SCHEMA,
            "suite": reference["suite"],
            "reference": args.reference.name,
            **({"new": output.name} if output.exists() else {}),
            "outside_tolerance": outside,
            "changes": changes,
        }
        schema.write_json(path, document)
        print(f"Differences: {path}")
    elif args.output is None:
        path.unlink(missing_ok=True)


def _update_new_file(
    path: Path, reference: Json, comparison: Comparison, case_filter: str
) -> Json:
    """Bring the new file of an earlier run up to date with a run of some cases.

    Returns the reference that it holds now.
    """
    try:
        candidate = schema.check_reference(schema.read_json(path))
        if candidate["suite"] != reference["suite"]:
            raise SchemaError(f"holds suite {candidate['suite']!r}")
    except SchemaError as error:
        if comparison.changed:
            schema.write_json(path, comparison.updated)
        else:
            print(f"note: {path} cannot be accepted: {error}")
        return comparison.updated
    merged = cmp.keep_other_cases(candidate, comparison.updated, case_filter)
    if schema.same_json(merged, reference):
        path.unlink()
        return reference
    # Its other cases are as old as before: `xbench accept` warns by the time.
    times = path.stat()
    schema.write_json(path, merged)
    os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))
    return merged


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "cmake-dir":
        print((Path(__file__).parent / "cmake").as_posix())
        return 0
    try:
        commands = {
            "run": _run,
            "compare": _compare,
            "accept": _accept,
            "chart": _chart,
        }
        return commands[args.command](args)
    except (SchemaError, OSError) as error:
        print(f"xbench: {error}", file=sys.stderr)
        return 2
