# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""``xbench`` command line.

xbench run --reference curves.json --runner cpp=build/bench
xbench compare curves.json [report.json]
xbench accept curves.json
xbench cmake-dir

Exit status of run and compare: 0 when nothing is outside tolerance, 1 when something
is, 2 when a runner or a file cannot be used.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shlex
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

from xbench import compare as cmp, folder as fld
from xbench.compare import Comparison, Json, SchemaError, Status

RED, GREEN, YELLOW = "31", "32", "33"
STYLE = {
    Status.PASS: ("PASS", GREEN),
    Status.NEW: ("NEW ", YELLOW),
    Status.FAIL: ("FAIL", RED),
}


def host_name() -> str:
    """The processor and the system: speeds are only compared between equal ones."""
    cpu = ""
    if sys.platform == "darwin":
        command = ["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"]
        cpu = subprocess.run(command, capture_output=True, text=True).stdout.strip()
    elif sys.platform == "win32":
        cpu = os.environ.get("PROCESSOR_IDENTIFIER", "")
    elif Path("/proc/cpuinfo").exists():
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                cpu = line.partition(":")[2].strip()
                break
    return f"{cpu or 'unknown processor'}, {platform.system()} {platform.machine()}"


def _runner(text: str) -> tuple[str, list[str]]:
    language, separator, command = text.partition("=")
    words = shlex.split(command)
    if not language or not separator or not words:
        raise argparse.ArgumentTypeError(f"{text!r} is not LANGUAGE=COMMAND")
    return language, words


def _positive(text: str) -> int:
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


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
        "folder, <case>.new.json beside each file that differs)",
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
        data = json.loads(output.read_text(encoding="utf-8"))
        return cmp.check_result(data, language, suite)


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
        if c.kind == "speed" and c.status is not Status.PASS
    }
    commands = dict(args.runner)
    for result in results:
        language = result["language"]
        if language not in unsettled:
            continue
        print(f"measuring {language} again", flush=True)
        runs = [result]
        for _ in range(args.retries):
            runs.append(
                _run_harness(language, commands[language], result["suite"], args)
            )
        for name, case in result["cases"].items():
            case["samples_ns"] = [
                statistics.median(run["cases"][name]["samples_ns"]) for run in runs
            ]
    return bool(unsettled)


def _print_ratios(comparison: Comparison, languages: list[str]) -> None:
    """What each binding costs: its times relative to those of the first runner."""
    baseline, *others = languages
    ratios = cmp.speed_ratios(comparison.checks, baseline)
    others = [o for o in others if any(o in row for row in ratios.values())]
    if not others:
        return
    title = f"time / {baseline}"
    width = max(len(title), *map(len, ratios))
    print("  ".join([f"{title:{width}}", *(f"{o:>8}" for o in others)]))
    for case, row in sorted(ratios.items()):
        cells = [f"{row[o]:.2f}x" if o in row else "-" for o in others]
        print("  ".join([f"{case:{width}}", *(f"{cell:>8}" for cell in cells)]))


def _report(comparison: Comparison, languages: list[str], color: bool) -> None:
    def paint(text: str, code: str) -> str:
        return f"\033[{code}m{text}\033[0m" if color else text

    checks = sorted(comparison.checks, key=lambda c: c.case)
    case_width = max((len(c.case) for c in checks), default=0)
    language_width = max((len(c.language) for c in checks), default=0)
    for c in checks:
        word, code = STYLE[c.status]
        print(
            f"{paint(word, code)}  {c.case:{case_width}}  "
            f"{c.language:{language_width}}  {c.kind}  {c.summary}"
        )
        for diff in c.diffs:
            print(f"        {paint(diff, code)}")
    _print_ratios(comparison, languages)
    for note in comparison.notes:
        print(paint(f"note: {note}", YELLOW))
    failed = [c for c in checks if c.status is Status.FAIL]
    new = sum(c.status is Status.NEW for c in checks)
    if failed:
        values = sum(c.kind == "value" for c in failed)
        text = f"FAIL: {values} value(s) and {len(failed) - values} speed(s) differ"
        print(paint(f"{text}, of {len(checks)} checks", RED))
    else:
        text = f"PASS: {len(checks) - new} checks within tolerance"
        print(paint(text + (f", {new} new" if new else ""), GREEN))


def _write_json(path: Path, data: Json) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=2, ensure_ascii=False)
    path.write_text(text + "\n", encoding="utf-8")


def _use_color(choice: str) -> bool:
    return choice == "always" or (
        choice == "auto" and sys.stdout.isatty() and "NO_COLOR" not in os.environ
    )


def _new_file(reference: Path) -> Path:
    return reference.with_suffix(".new.json")


def _read_reference(path: Path) -> Json:
    try:
        return cmp.check_reference(json.loads(path.read_text(encoding="utf-8")))
    except (SchemaError, json.JSONDecodeError, OSError) as error:
        raise SchemaError(f"{path}: {error}") from error


def _compare_folder(args: argparse.Namespace) -> int:
    references = fld.read(args.reference)
    if not references:
        raise SchemaError(f"{args.reference}: holds no reference")
    path = args.result or args.reference
    if args.result is None and not fld.new_files(path):
        raise SchemaError(
            f"{path} holds no {fld.NEW} file: xbench run writes one when a case "
            "differs. Name the result to compare"
        )
    try:
        saved = (
            fld.read(path, with_new=args.result is None)
            if path.is_dir()
            else json.loads(path.read_text(encoding="utf-8"))
        )
        if not path.is_dir() and not (isinstance(saved, dict) and "results" in saved):
            raise SchemaError("neither a folder nor a report of --export-json")
        comparison, languages, host = fld.compare_saved(
            references, saved, args.host, host_name()
        )
    except (SchemaError, json.JSONDecodeError, OSError) as error:
        raise SchemaError(f"{path}: {error}") from error
    print(f"reference: {args.reference}\nresult: {path}\nmachine: {host}")
    _report(comparison, languages, _use_color(args.color))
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
    for path in new:
        path.replace(path.with_name(path.name.removesuffix(fld.NEW) + ".json"))
    print(f"accepted {len(new)} file(s)")
    return 0


def _compare(args: argparse.Namespace) -> int:
    if fld.is_folder(args.reference):
        return _compare_folder(args)
    reference = _read_reference(args.reference)
    path = args.result or _new_file(args.reference)
    if args.result is None and not path.exists():
        raise SchemaError(
            f"{path} does not exist: xbench run writes it when something differs. "
            "Name the result to compare"
        )
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        comparison, languages, host = cmp.compare_saved(
            reference, saved, args.host, host_name()
        )
    except (SchemaError, json.JSONDecodeError, OSError) as error:
        raise SchemaError(f"{path}: {error}") from error
    print(f"reference: {args.reference}\nresult: {path}\nmachine: {host}")
    _report(comparison, languages, _use_color(args.color))
    return 1 if comparison.failed else 0


def _run(args: argparse.Namespace) -> int:
    languages = [language for language, _ in args.runner]
    if len(set(languages)) != len(languages):
        raise SchemaError("a language has two runners")
    if args.export_json:
        if args.export_json.resolve() == args.reference.resolve():
            raise SchemaError("--export-json names the reference")
        # A run that fails must not leave the outcome of another.
        args.export_json.unlink(missing_ok=True)
    folder = fld.is_folder(args.reference)
    saved: Json | None = None
    if folder:
        saved = fld.read(args.reference) or None
    elif args.reference.exists():
        saved = _read_reference(args.reference)

    host = args.host or host_name()
    print(f"machine: {host}", flush=True)
    if args.filter:
        print(f"filter: only cases whose name contains {args.filter!r}", flush=True)

    results: list[Json] = []
    broken = False
    suite: str | None = None
    if saved:
        first: Json = next(iter(saved.values())) if folder else saved
        suite = first["suite"]
    for language, command in args.runner:
        try:
            result = _run_harness(language, command, suite, args)
        except (SchemaError, json.JSONDecodeError, OSError) as error:
            print(f"xbench: {language}: {error}", file=sys.stderr)
            broken = True
        else:
            suite = result["suite"]
            results.append(result)

    if saved is None:
        print(f"note: {args.reference} does not exist yet")
        saved = {} if folder else cmp.new_reference(suite or "")
    reference: Json = saved
    if args.filter and not broken and not any(r["cases"] for r in results):
        raise SchemaError(f"no case name contains {args.filter!r}")

    def compare() -> Comparison:
        if folder:
            return fld.compare(args.reference, reference, results, host, args.filter)
        return cmp.compare(reference, results, host, args.filter)

    comparison = compare()
    if not broken and args.retries > 0 and _measure_again(comparison, results, args):
        comparison = compare()
    _report(comparison, languages, _use_color(args.color))
    if args.export_json and not broken:
        outcome = cmp.report(comparison, results, host, args.filter)
        _write_json(args.export_json, outcome)
    if broken:
        print("A runner failed: no new reference was written.", file=sys.stderr)
        return 2

    if folder:
        if args.output is None and not args.filter:
            fld.remove_new(args.reference, [r["language"] for r in results])
        written = fld.write_new(
            args.reference, reference, comparison, results, args.output
        )
        if written:
            print(
                f"New values: {len(written)} file(s) in {args.output or args.reference}"
            )
        if written and args.output is None:
            print(f"To accept them: xbench accept {args.reference}")
        return 1 if comparison.failed else 0

    output = args.output or _new_file(args.reference)
    if comparison.updated != reference:
        _write_json(output, comparison.updated)
        print(f"New values: {output}")
        print(f"To accept them, move that file over {args.reference}")
    elif args.output is None and not args.filter:
        output.unlink(missing_ok=True)  # left by an earlier run, now out of date
    return 1 if comparison.failed else 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "cmake-dir":
        print((Path(__file__).parent / "cmake").as_posix())
        return 0
    try:
        command = {"run": _run, "compare": _compare, "accept": _accept}[args.command]
        return command(args)
    except SchemaError as error:
        print(f"xbench: {error}", file=sys.stderr)
        return 2
