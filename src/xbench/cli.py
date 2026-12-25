# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""``xbench`` command line.

xbench run --reference curves.json --runner cpp=build/bench
xbench cmake-dir

Exit status of run: 0 when nothing is outside tolerance, 1 when something is, 2 when a
runner or a file cannot be used.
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

from xbench import compare as cmp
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
    run.add_argument("--reference", type=Path, required=True, help="the reference JSON")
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
        help="the updated reference (default: <reference>.new.json beside it)",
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
    run.add_argument("--color", choices=("auto", "always", "never"), default="auto")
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


def _report(comparison: Comparison, color: bool) -> None:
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


def _run(args: argparse.Namespace) -> int:
    languages = [language for language, _ in args.runner]
    if len(set(languages)) != len(languages):
        raise SchemaError("a language has two runners")
    reference: Json | None = None
    if args.reference.exists():
        try:
            data = json.loads(args.reference.read_text(encoding="utf-8"))
            reference = cmp.check_reference(data)
        except (SchemaError, json.JSONDecodeError) as error:
            raise SchemaError(f"{args.reference}: {error}") from error

    color = args.color == "always" or (
        args.color == "auto" and sys.stdout.isatty() and "NO_COLOR" not in os.environ
    )
    host = args.host or host_name()
    print(f"machine: {host}", flush=True)

    results: list[Json] = []
    broken = False
    suite = reference["suite"] if reference else None
    for language, command in args.runner:
        try:
            result = _run_harness(language, command, suite, args)
        except (SchemaError, json.JSONDecodeError, OSError) as error:
            print(f"xbench: {language}: {error}", file=sys.stderr)
            broken = True
        else:
            suite = result["suite"]
            results.append(result)

    if reference is None:
        print(f"note: {args.reference} does not exist yet")
        reference = cmp.new_reference(suite or "")
    comparison = cmp.compare(reference, results, host)
    if not broken and args.retries > 0 and _measure_again(comparison, results, args):
        comparison = cmp.compare(reference, results, host)
    _report(comparison, color)
    if broken:
        print("A runner failed: no new reference was written.", file=sys.stderr)
        return 2

    output = args.output or args.reference.with_suffix(".new.json")
    if comparison.updated != reference:
        output.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(comparison.updated, indent=2, ensure_ascii=False)
        output.write_text(text + "\n", encoding="utf-8")
        print(f"New values: {output}")
        print(f"To accept them, move that file over {args.reference}")
    elif args.output is None:
        output.unlink(missing_ok=True)  # left by an earlier run, now out of date
    return 1 if comparison.failed else 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "cmake-dir":
        print((Path(__file__).parent / "cmake").as_posix())
        return 0
    try:
        return _run(args)
    except SchemaError as error:
        print(f"xbench: {error}", file=sys.stderr)
        return 2
