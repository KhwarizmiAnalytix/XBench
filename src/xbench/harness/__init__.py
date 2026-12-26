# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""The Python harness. The C++, Java and C# ones beside it write the same JSON."""

from __future__ import annotations

import gc
import itertools
import json
import math
import os
import platform
import sys
import time
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

RESULT_SCHEMA = 1


def _plain(value: Any) -> Any:
    """``value`` as JSON data; NaN and infinities, which JSON lacks, become text."""
    if hasattr(value, "tolist"):  # a NumPy array or scalar
        value = value.tolist()
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Infinity" if value > 0 else "-Infinity"
        return value
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, Iterable):
        return [_plain(v) for v in value]
    raise TypeError(f"xbench cannot record a {type(value).__name__}")


class Runner:
    """Runs the benchmark cases of one suite in one language.

    ``language`` names the binding under test. A script that calls the C ABI or an
    Excel add-in from Python passes that name instead of ``python``.
    """

    def __init__(self, suite: str, language: str = "python") -> None:
        self._suite = suite
        self._language = language
        self._names: set[str] = set()
        self._cases: dict[str, dict[str, Any]] = {}
        self._context: dict[str, Any] = {}
        self._counters: dict[str, Callable[[], float]] = {}
        self._filter = os.environ.get("XBENCH_FILTER", "")
        self._speed = os.environ.get("XBENCH_VALUES_ONLY", "0") != "1"
        self._repetitions = int(os.environ.get("XBENCH_REPETITIONS", "5"))
        self._min_time_ns = int(os.environ.get("XBENCH_MIN_TIME_MS", "100")) * 1_000_000

    def context(self, name: str, value: Any) -> None:
        """Record what else the speeds depend on, such as the number of threads."""
        self._context[name] = _plain(value)

    def counter(self, measure: str, total: Callable[[], float]) -> None:
        """Add a measure that the harness cannot take itself.

        It is ``gpu_time_ns``, ``allocations`` or ``allocated_bytes``. ``total`` returns
        the total so far, once the work it counts is done.
        """
        self._counters[measure] = total

    def run(self, name: str, function: Callable[[], Any], items: int = 0) -> None:
        """Record what ``function`` returns, then time it. Do the set-up outside it.

        With ``items``, the number of things that one call handles, the report shows how
        many it handles a second. A case whose name does not contain ``XBENCH_FILTER``
        is left out.
        """
        if name in self._names:
            raise ValueError(f"xbench: case {name!r} is defined twice")
        self._names.add(name)
        if self._filter not in name:
            return
        case = {"value": _plain(function()), "samples_ns": []}
        if self._speed:
            case.update(self._time(function))
        if items:
            case["items"] = items
        self._cases[name] = case

    def write(self) -> None:
        """Write the results to ``XBENCH_OUTPUT``, or to standard output without it."""
        text = json.dumps(
            {
                "schema": RESULT_SCHEMA,
                "suite": self._suite,
                "language": self._language,
                "environment": f"{platform.python_implementation()} "
                f"{platform.python_version()}",
                "context": self._context,
                "optimized": True,
                "cases": self._cases,
            },
            allow_nan=False,
        )
        output = os.environ.get("XBENCH_OUTPUT")
        if output:
            Path(output).write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text + "\n")

    def _time(self, function: Callable[[], Any]) -> dict[str, Any]:
        collecting = gc.isenabled()
        gc.disable()
        try:
            # Grow the loop until it lasts the minimum time: this is the warm-up too.
            count = 1
            while (ns := _progress(self._measure(function, count))) < self._min_time_ns:
                wanted = math.ceil(1.2 * count * self._min_time_ns / max(ns, 1))
                count = max(2 * count, min(10 * count, wanted))
            loops = [self._measure(function, count) for _ in range(self._repetitions)]
        finally:
            if collecting:
                gc.enable()
        cpu, *others = ([total / count for total in totals] for totals in zip(*loops))
        names = ("real_time_ns", *self._counters)
        return {
            "samples_ns": cpu,
            "measures": dict(zip(names, others)),
            "iterations": count,
        }

    def _measure(self, function: Callable[[], Any], count: int) -> list[float]:
        """What ``count`` calls take in total.

        The CPU time, the elapsed time, then what each counter adds.
        """
        calls = itertools.repeat(None, count)
        counters = list(self._counters.values())
        real = time.perf_counter_ns()
        cpu = time.process_time_ns()
        before = [total() for total in counters]
        for _ in calls:
            function()
        after = [total() for total in counters]
        cpu = time.process_time_ns() - cpu
        real = time.perf_counter_ns() - real
        return [cpu, real, *(b - a for a, b in zip(before, after))]


def _progress(loop: list[float]) -> float:
    """How much of the minimum time a loop has lasted.

    Its elapsed time, but only the CPU time when the thread did not run all along. A
    fifth of the elapsed time is enough when it waits.
    """
    cpu, real = loop[:2]
    return min(real, max(cpu, real / 5))
