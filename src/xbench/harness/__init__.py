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
        self._filter = os.environ.get("XBENCH_FILTER", "")
        self._speed = os.environ.get("XBENCH_VALUES_ONLY", "0") != "1"
        self._repetitions = int(os.environ.get("XBENCH_REPETITIONS", "5"))
        self._min_time_ns = int(os.environ.get("XBENCH_MIN_TIME_MS", "100")) * 1_000_000

    def run(self, name: str, function: Callable[[], Any]) -> None:
        """Record what ``function`` returns, then time it. Do the set-up outside it.

        A case whose name does not contain ``XBENCH_FILTER`` is left out.
        """
        if name in self._names:
            raise ValueError(f"xbench: case {name!r} is defined twice")
        self._names.add(name)
        if self._filter not in name:
            return
        value = _plain(function())
        samples = self._time(function) if self._speed else []
        self._cases[name] = {"value": value, "samples_ns": samples}

    def write(self) -> None:
        """Write the results to ``XBENCH_OUTPUT``, or to standard output without it."""
        text = json.dumps(
            {
                "schema": RESULT_SCHEMA,
                "suite": self._suite,
                "language": self._language,
                "environment": f"{platform.python_implementation()} "
                f"{platform.python_version()}",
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

    def _time(self, function: Callable[[], Any]) -> list[float]:
        collecting = gc.isenabled()
        gc.disable()
        try:
            # Grow the loop until it lasts the minimum time: this is the warm-up too.
            count = 1
            while (elapsed := _elapsed(function, count)) < self._min_time_ns:
                wanted = math.ceil(1.2 * count * self._min_time_ns / max(elapsed, 1))
                count = max(2 * count, min(10 * count, wanted))
            return [_elapsed(function, count) / count for _ in range(self._repetitions)]
        finally:
            if collecting:
                gc.enable()


def _elapsed(function: Callable[[], Any], count: int) -> int:
    """CPU nanoseconds that ``count`` calls take."""
    calls = itertools.repeat(None, count)
    start = time.process_time_ns()
    for _ in calls:
        function()
    return time.process_time_ns() - start
