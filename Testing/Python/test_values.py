# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""When two values are close enough, and what is said when they are not."""

from __future__ import annotations

import math
from typing import Any

import pytest

from xbench.values import Difference, differences

ZERO = {"absolute": 0.0, "relative": 0.0}


def outside(
    expected: Any, actual: Any, mode: str = "elements", **tolerance: float
) -> list[Difference]:
    found = differences(expected, actual, {**ZERO, **tolerance}, mode)
    return [d for d in found if d.outside]


@pytest.mark.parametrize(
    ("expected", "actual", "count"),
    [
        (1.0, 1.0 + 1e-7, 0),
        (1.0, 1.0 + 1e-5, 1),
        (1e9, 1e9 + 1.0, 0),  # relative
        (0.0, 1e-10, 0),  # absolute
        (0.0, 1e-8, 1),
        (2, 2.0, 0),  # an integer and a real number
        (10**9, 10**9 + 1, 1),  # two integers are exact
        (int("9" * 400), 1.0, 1),  # beyond the range of a real number
        (1.0, "NaN", 1),
        ("NaN", "NaN", 0),
        (True, 1, 1),
        ("a", "b", 1),
        (None, None, 0),
        ([1.0, 2.0, 3.0], [1.1, 2.0, 3.1], 2),  # every difference, not the first
        ([1.0], [1.0, 2.0], 1),
        ({"a": 1.0, "b": 2.0}, {"a": 1.5, "c": 2.0}, 3),
        ({"a": [1.0]}, {"a": [2.0]}, 1),
    ],
)
def test_tolerance(expected: Any, actual: Any, count: int) -> None:
    assert len(outside(expected, actual, absolute=1e-9, relative=1e-6)) == count


def test_a_difference_names_its_place_and_size() -> None:
    (diff,) = outside({"dfs": [1.0, 2.0]}, {"dfs": [1.0, 2.5]}, relative=0.1)
    assert diff.path == "value.dfs[1]"
    assert diff.text.startswith("reference 2.0, got 2.5, difference 0.5")
    assert "relative 0.25" in diff.text


@pytest.mark.parametrize("value", [1.0, 1e300, 1e-300, 5e-324, 0.0, -3.7])
def test_units_in_the_last_place(value: float) -> None:
    near = far = value
    for _ in range(2):
        near = math.nextafter(near, math.inf)
    for _ in range(3):
        far = math.nextafter(far, math.inf)
    assert not outside(value, near, ulps=2)
    assert len(outside(value, far, ulps=2)) == 1
    assert "2 ulps" in outside(value, far, ulps=2)[0].text


def test_the_norm_of_a_matrix() -> None:
    expected = [[3.0, 0.0], [0.0, 4.0]]  # its norm is 5
    # The small element is far off by itself, but not next to the matrix.
    near = [[3.0, 1e-7], [0.0, 4.0]]
    assert outside(expected, near, relative=1e-7)
    assert not outside(expected, near, "norm", relative=1e-7)
    (diff,) = outside(expected, [[3.0, 0.03], [0.04, 4.0]], "norm", relative=1e-3)
    assert "norm of the difference 0.05, relative 0.01" in diff.text
    # Each matrix of an object counts by itself; other shapes are never equal.
    parts = {"l": expected, "rank": 2}
    assert not outside(parts, {"l": near, "rank": 2}, "norm", relative=1e-7)
    assert outside(parts, {"l": near, "rank": 1}, "norm", relative=1e-7)
    assert outside(expected, [[3.0, 0.0], [0.0]], "norm", relative=1.0)
    assert outside(expected, [[3.0, 0.0], [0.0, "NaN"]], "norm", relative=1.0)


def test_a_bound() -> None:
    bounds = {"residual": 1e-12, "steps": 10}
    assert not outside(bounds, {"residual": -9e-13, "steps": 7}, "bound")
    assert not outside(bounds, {"residual": 0.0, "steps": 10}, "bound")
    (diff,) = outside(bounds, {"residual": 2e-12, "steps": 7}, "bound", relative=0.5)
    assert diff.path == "value.residual"
    assert "allows at most 1e-12, got 2e-12" in diff.text
    assert outside(bounds, {"residual": "NaN", "steps": 7}, "bound")
    assert not outside(0.0, 0.0, "bound")


def test_a_list_in_any_order() -> None:
    expected = [{"id": 1, "x": 1.0}, {"id": 2, "x": 2.0}, {"id": 2, "x": 2.0}]
    near = [{"x": 2.0, "id": 2}, {"id": 2, "x": 2.0 + 1e-13}, {"id": 1, "x": 1.0}]
    assert outside(expected, near, relative=1e-12)
    assert not outside(expected, near, "unordered", relative=1e-12)
    # An item counts as often as it occurs.
    diffs = outside(expected, [*expected[:2], {"id": 1, "x": 1.0}], "unordered")
    assert [d.text for d in diffs] == [
        "reference has {'id': 2, 'x': 2.0}, which is missing",
        "{'id': 1, 'x': 1.0} is not in the reference",
    ]
    # The order inside an item counts.
    assert outside([[1, 2], [3]], [[3], [2, 1]], "unordered")


def test_an_estimate() -> None:
    expected = {"mean": 10.0, "standard_error": 0.03, "paths": 1000}
    near = {"mean": 10.19, "standard_error": 0.04, "paths": 1000}
    assert outside(expected, near)
    assert not outside(expected, near, "statistical")  # 3.8 standard errors
    (diff,) = outside(expected, near, "statistical", sigmas=3)
    assert diff.path == "value.mean" and "3.8 standard errors" in diff.text
    # A large error would hide any difference of the mean.
    (diff,) = outside(expected, {**near, "standard_error": 0.07}, "statistical")
    assert diff.path == "value.standard_error"
    # What is not an estimate is compared as usual.
    assert outside(expected, {**near, "paths": 1001}, "statistical")


@pytest.mark.parametrize("mode", ["elements", "norm", "bound", "statistical"])
def test_an_integer_beyond_the_real_numbers(mode: str) -> None:
    huge = 10**400
    assert outside([1.0], [huge], mode, relative=1.0)
    assert outside([huge], [1.0], mode, relative=1.0) or mode == "bound"
    assert not outside(huge, huge) and outside(huge, huge + 1)


def test_the_reference_is_named() -> None:
    (diff,) = differences(1.0, 2.0, ZERO, origin="cpp")
    assert diff.text.startswith("cpp 1.0, got 2.0")
    (diff,) = differences({}, {"a": 1}, ZERO, origin="cpp")
    assert diff.text == "not in the cpp, got 1"


def test_a_long_value_is_cut() -> None:
    (diff,) = outside("a", list(range(1000)))
    assert len(diff.text) < 300
