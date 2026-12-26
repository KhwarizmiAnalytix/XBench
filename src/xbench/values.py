# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Compares the value of a case with the one expected.

A number is within tolerance when it is no farther from the expected one than the
largest of ``absolute``, ``relative * |expected|`` and ``ulps`` units in the last place
of it. Two integers, text and booleans must be equal. ``compare`` in the reference of a
case selects another rule:

norm
    A vector or matrix of numbers counts as one: the Euclidean (Frobenius) norm of the
    difference against the norm of the expected one.
bound
    The expected number is the largest size allowed, for a residual that should be zero.
unordered
    The outermost lists hold the same items in any order.
statistical
    Objects with ``mean`` and ``standard_error`` are estimates: the means may be
    ``sigmas`` standard errors of their difference apart.
"""

from __future__ import annotations

import json
import math
import sys
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from xbench.schema import is_number, Json

SIGMAS = 4.0  # by chance alone, one run in 16,000 is farther away
# An estimate whose error grows more than this no longer shows much about the mean.
LARGEST_ERROR_GROWTH = 2.0


@dataclass(frozen=True)
class Difference:
    """A place where two values differ."""

    path: str
    outside: bool  # of the tolerance
    share: float  # of the tolerance that it takes, to find the worst place
    text: str  # both sides and the tolerance
    size: str = ""  # how far apart they are


def differences(
    expected: Any,
    actual: Any,
    tolerance: Json,
    mode: str = "elements",
    origin: str = "reference",
    path: str = "value",
) -> Iterator[Difference]:
    """Every place where ``actual`` differs, within tolerance or not.

    ``origin`` says in the texts where ``expected`` comes from.
    """

    def inner(e: Any, a: Any, place: str) -> Iterator[Difference]:
        return differences(e, a, tolerance, mode, origin, place)

    if isinstance(expected, list) and isinstance(actual, list):
        if mode == "norm" and _same_shape(expected, actual):
            yield from _norm(expected, actual, tolerance, origin, path)
            return
        if mode == "unordered":
            yield from _unordered(expected, actual, tolerance, origin, path)
            return
        if len(expected) != len(actual):
            text = f"{origin} has {len(expected)} items, got {len(actual)}"
            yield Difference(path, True, math.inf, text)
        for i, (e, a) in enumerate(zip(expected, actual)):
            if type(e) is type(a) and not isinstance(e, (list, dict)) and e == a:
                continue  # most items of most values
            yield from inner(e, a, f"{path}[{i}]")
    elif isinstance(expected, dict) and isinstance(actual, dict):
        done: tuple[str, ...] = ()
        if mode == "statistical" and _is_estimate(expected) and _is_estimate(actual):
            yield from _estimate(expected, actual, tolerance, origin, path)
            done = ("mean", "standard_error")
        for key in [*expected, *(k for k in actual if k not in expected)]:
            place = f"{path}.{key}"
            if key in done:
                continue
            if key not in actual:
                text = f"{origin} {_show(expected[key])}, got nothing"
                yield Difference(place, True, math.inf, text)
            elif key not in expected:
                text = f"not in the {origin}, got {_show(actual[key])}"
                yield Difference(place, True, math.inf, text)
            else:
                yield from inner(expected[key], actual[key], place)
    elif is_number(expected) and is_number(actual) and mode == "bound":
        yield _bound(expected, actual, origin, path)
    elif (
        is_number(expected)
        and is_number(actual)
        and (isinstance(expected, float) or isinstance(actual, float))
    ):
        if distance := _distance(expected, actual):
            allowed = _allowed(expected, tolerance)
            size = _size(distance, abs(_real(expected)))
            text = f"{origin} {expected!r}, got {actual!r}, {size} {_limits(tolerance)}"
            yield _numeric(path, distance, allowed, text, size)
    elif type(expected) is not type(actual) or expected != actual:
        text = f"{origin} {_show(expected)}, got {_show(actual)}"
        yield Difference(path, True, math.inf, text)


def summary(found: Iterable[Difference]) -> str:
    """How far a value within tolerance is: the place that takes most of it."""
    worst = max(found, key=lambda d: d.share, default=None)
    if worst is None:
        return "equal to the reference"
    place = "" if worst.path == "value" else f" at {worst.path}"
    return f"{worst.size}{place}, within tolerance"


def _numeric(
    path: str, distance: float, allowed: float, text: str, size: str
) -> Difference:
    share = distance / allowed if allowed else math.inf
    return Difference(path, not distance <= allowed, share, text, size)


def _real(number: float) -> float:
    """``number`` as a real one: an integer beyond their range is infinite."""
    try:
        return float(number)
    except OverflowError:
        return math.inf if number > 0 else -math.inf


def _distance(expected: float, actual: float) -> float:
    return abs(_real(actual) - _real(expected))


def _allowed(expected: float, tolerance: Json) -> float:
    size = min(abs(expected), sys.float_info.max)
    limit = max(tolerance["absolute"], tolerance["relative"] * size)
    if ulps := tolerance.get("ulps", 0):
        limit = max(limit, ulps * math.ulp(size))
    return float(limit)


def _size(distance: float, of: float) -> str:
    ratio = f", relative {distance / of:.3g}" if of else ""
    return f"difference {distance:.3g}{ratio}"


def _limits(tolerance: Json) -> str:
    ulps = f", {tolerance['ulps']:g} ulps" if tolerance.get("ulps") else ""
    absolute, relative = tolerance["absolute"], tolerance["relative"]
    return f"(tolerance {absolute:g} absolute, {relative:g} relative{ulps})"


def _show(value: Any) -> str:
    """``value`` in a text; a long list or object is cut."""
    text = repr(value)
    cut = isinstance(value, (list, dict)) and len(text) > 200
    return text[:200] + "..." if cut else text


def _same_shape(a: Any, b: Any) -> bool:
    """Whether both are numbers, or lists of the same shape that hold only numbers."""
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(_same_shape, a, b))
    return is_number(a) and is_number(b)


def _flat(value: Any) -> Iterator[float]:
    if isinstance(value, list):
        for item in value:
            yield from _flat(item)
    else:
        yield value


def _norm(
    expected: Any, actual: Any, tolerance: Json, origin: str, path: str
) -> Iterator[Difference]:
    distance = math.hypot(*map(_distance, _flat(expected), _flat(actual)))
    if distance:
        norm = math.hypot(*map(_real, _flat(expected)))
        size = f"norm of the {_size(distance, norm)}"
        text = f"{origin} has norm {norm:.6g}, {size} {_limits(tolerance)}"
        yield _numeric(path, distance, _allowed(norm, tolerance), text, size)


def _bound(expected: float, actual: float, origin: str, path: str) -> Difference:
    distance, bound = abs(_real(actual)), _real(expected)
    size = f"{distance:.3g}, bound {bound:g}"
    text = f"{origin} allows at most {expected!r}, got {actual!r}"
    if not distance:
        return Difference(path, False, 0.0, text, size)
    return _numeric(path, distance, bound, text, size)


def _is_estimate(value: Json) -> bool:
    return is_number(value.get("mean")) and is_number(value.get("standard_error"))


def _estimate(
    expected: Json, actual: Json, tolerance: Json, origin: str, path: str
) -> Iterator[Difference]:
    before, now = expected["standard_error"], actual["standard_error"]
    if before and now > LARGEST_ERROR_GROWTH * before:
        growth = now / before
        text = f"{origin} {before!r}, got {now!r}, {growth:.3g} times as large"
        share = growth / LARGEST_ERROR_GROWTH
        yield Difference(f"{path}.standard_error", True, share, text)
    if distance := _distance(expected["mean"], actual["mean"]):
        error = math.hypot(before, now)
        sigmas = tolerance.get("sigmas", SIGMAS)
        allowed = max(_allowed(expected["mean"], tolerance), sigmas * error)
        size = _size(distance, abs(_real(expected["mean"])))
        size += f", {distance / error:.2g} standard errors" if error else ""
        text = f"{origin} {expected['mean']!r}, got {actual['mean']!r}, {size} "
        text += f"(tolerance {sigmas:g} standard errors)"
        yield _numeric(f"{path}.mean", distance, allowed, text, size)


def _unordered(
    expected: list[Any], actual: list[Any], tolerance: Json, origin: str, path: str
) -> Iterator[Difference]:
    """Pair equal items first, then each other one with the first within tolerance."""

    def key(item: Any) -> str:
        return json.dumps(item, sort_keys=True)

    spare = Counter(map(key, actual))
    lost: list[Any] = []
    for item in expected:
        if spare[key(item)]:
            spare[key(item)] -= 1
        else:
            lost.append(item)
    rest: list[Any] = []
    for item in actual:
        if spare[key(item)]:
            spare[key(item)] -= 1
            rest.append(item)
    for item in lost:
        for i, candidate in enumerate(rest):
            found = list(differences(item, candidate, tolerance, path=path))
            if not any(d.outside for d in found):
                yield from found
                del rest[i]
                break
        else:
            text = f"{origin} has {_show(item)}, which is missing"
            yield Difference(path, True, math.inf, text)
    for item in rest:
        text = f"{_show(item)} is not in the {origin}"
        yield Difference(path, True, math.inf, text)
