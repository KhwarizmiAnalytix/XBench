# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""What is within tolerance, and what the updated reference holds."""

from __future__ import annotations

import copy
from typing import Any

import pytest

from xbench import compare as cmp
from xbench.compare import Check, SchemaError, Status

HOST = "test machine"


def result(
    language: str, values: dict[str, Any], ns: float = 100.0, **changes: Any
) -> dict[str, Any]:
    cases = {k: {"value": v, "samples_ns": [ns] * 3} for k, v in values.items()}
    return {
        "schema": 1,
        "suite": "s",
        "language": language,
        "environment": "compiler 1",
        "optimized": True,
        "cases": cases,
        **changes,
    }


def reference(*results: dict[str, Any]) -> dict[str, Any]:
    return cmp.compare(cmp.new_reference("s"), results, HOST).updated


def failures(comparison: cmp.Comparison) -> list[Check]:
    return [c for c in comparison.checks if c.status is Status.FAIL]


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
def test_value_tolerance(expected: Any, actual: Any, count: int) -> None:
    assert len(list(cmp.value_diffs(expected, actual, 1e-9, 1e-6))) == count


def test_a_difference_names_its_place_and_size() -> None:
    (diff,) = cmp.value_diffs({"dfs": [1.0, 2.0]}, {"dfs": [1.0, 2.5]}, 0, 0.1)
    assert diff.startswith("value.dfs[1]: reference 2.0, got 2.5, difference 0.5")
    assert "relative 0.25" in diff


def test_equal_results_pass_and_leave_the_reference() -> None:
    base = reference(result("cpp", {"a": 1.0}), result("python", {"a": 1.0}))
    same = cmp.compare(
        base, [result("cpp", {"a": 1.0}), result("python", {"a": 1.0})], HOST
    )
    assert {c.status for c in same.checks} == {Status.PASS}
    assert len(same.checks) == 4
    assert same.updated == base


def test_values_within_tolerance_do_not_move_the_reference() -> None:
    base = reference(result("cpp", {"a": 1.0}))
    near = cmp.compare(base, [result("cpp", {"a": 1.0 + 1e-13}, ns=104)], HOST)
    assert not near.failed
    assert near.updated == base


def test_only_what_differs_is_updated() -> None:
    base = reference(result("cpp", {"a": 1.0, "b": 2.0}))
    before = copy.deepcopy(base)
    moved = cmp.compare(base, [result("cpp", {"a": 1.0 + 1e-13, "b": 3.0})], HOST)
    (failure,) = failures(moved)
    assert (failure.case, failure.kind) == ("b", "value")
    assert moved.updated["cases"]["a"]["value"] == 1.0
    assert moved.updated["cases"]["b"]["value"] == 3.0
    assert base == before


@pytest.mark.parametrize(
    ("ns", "word"), [(109, None), (91, None), (111, "slower"), (89, "faster")]
)
def test_speed_tolerance_works_both_ways(ns: float, word: str | None) -> None:
    base = reference(result("cpp", {"a": 1.0}))
    comparison = cmp.compare(base, [result("cpp", {"a": 1.0}, ns=ns)], HOST)
    if word is None:
        assert not comparison.failed
        assert comparison.updated == base
    else:
        (failure,) = failures(comparison)
        assert word in failure.diffs[0]
        speeds = comparison.updated["speed"][HOST]["cpp"]["cpu_time_ns"]
        assert speeds == {"a": ns}


def test_speeds_of_another_machine_are_not_compared() -> None:
    base = reference(result("cpp", {"a": 1.0}))
    other = cmp.compare(base, [result("cpp", {"a": 1.0}, ns=900)], "other")
    assert not other.failed
    assert other.checks[-1].status is Status.NEW
    assert set(other.updated["speed"]) == {HOST, "other"}


def test_speed_of_a_debug_build_is_not_compared() -> None:
    base = reference(result("cpp", {"a": 1.0}))
    debug = result("cpp", {"a": 1.0}, ns=900, optimized=False)
    comparison = cmp.compare(base, [debug], HOST)
    assert [c.kind for c in comparison.checks] == ["value"]
    assert "not an optimized build" in comparison.notes[0]
    assert comparison.updated == base


def test_a_case_without_a_reference_fails() -> None:
    base = reference(result("cpp", {"a": 1.0}))
    comparison = cmp.compare(base, [result("cpp", {"a": 1.0, "b": 2.0})], HOST)
    assert [c.case for c in failures(comparison)] == ["b"]
    assert comparison.updated["cases"]["b"] == {"languages": ["cpp"], "value": 2.0}


def test_a_new_language_with_the_same_value_does_not_fail() -> None:
    base = reference(result("cpp", {"a": 1.0}))
    both = [result("cpp", {"a": 1.0}), result("java", {"a": 1.0})]
    comparison = cmp.compare(base, both, HOST)
    assert not comparison.failed
    assert comparison.updated["cases"]["a"]["languages"] == ["cpp", "java"]


def test_a_case_that_a_language_stops_running_fails() -> None:
    base = reference(result("cpp", {"a": 1.0, "b": 2.0}), result("java", {"b": 2.0}))
    comparison = cmp.compare(
        base, [result("cpp", {"a": 1.0}), result("java", {"a": 1.0})], HOST
    )
    assert [(c.case, c.language) for c in failures(comparison)] == [
        ("b", "cpp"),
        ("b", "java"),
    ]
    assert set(comparison.updated["cases"]) == {"a"}
    assert "b" not in comparison.updated["speed"][HOST]["cpp"]["cpu_time_ns"]


def test_a_language_that_did_not_run_is_not_missing() -> None:
    base = reference(result("cpp", {"a": 1.0}), result("java", {"a": 1.0}))
    comparison = cmp.compare(base, [result("cpp", {"a": 1.0})], HOST)
    assert [(c.language, c.kind) for c in comparison.checks] == [
        ("cpp", "value"),
        ("cpp", "speed"),
    ]
    assert comparison.updated == base


def test_languages_that_disagree_are_reported() -> None:
    base = reference(result("cpp", {"a": 1.0}), result("java", {"a": 1.0}))
    one = cmp.compare(
        base, [result("cpp", {"a": 2.0}), result("java", {"a": 1.0})], HOST
    )
    assert one.updated["cases"]["a"]["value"] == 2.0
    assert one.notes == [
        "a: java disagrees with cpp, whose value is the new one",
    ]
    # Accepting the new file does not hide the disagreement.
    again = cmp.compare(one.updated, [result("java", {"a": 1.0})], HOST)
    assert again.failed


def test_a_case_has_its_own_tolerance() -> None:
    base = reference(result("cpp", {"a": 1.0, "b": 1.0}))
    base["cases"]["a"]["tolerance"] = {"relative": 0.1, "speed": 1.0}
    comparison = cmp.compare(base, [result("cpp", {"a": 1.05, "b": 1.05}, 150)], HOST)
    assert [(c.case, c.kind) for c in failures(comparison)] == [
        ("b", "value"),
        ("b", "speed"),
    ]


def test_another_compiler_is_noted() -> None:
    base = reference(result("cpp", {"a": 1.0}))
    other = result("cpp", {"a": 1.0}, environment="compiler 2")
    (note,) = cmp.compare(base, [other], HOST).notes
    assert "compiler 1" in note and "compiler 2" in note


def test_a_case_that_the_filter_leaves_out_is_not_missing() -> None:
    base = reference(result("cpp", {"df_1y": 1.0, "df_5y": 2.0, "npv": 3.0}))
    only = result("cpp", {"df_1y": 1.0})
    comparison = cmp.compare(base, [only], HOST, "df")
    assert [c.case for c in failures(comparison)] == ["df_5y"]  # this one is lost
    assert set(comparison.updated["cases"]) == {"df_1y", "npv"}
    assert not cmp.compare(base, [only], HOST, "1y").failed


@pytest.mark.parametrize(
    ("expected", "actual", "text"),
    [
        (1.0, 1.0, "equal to the reference"),
        ("a", "a", "equal to the reference"),
        (2.0, 2.0 + 2**-40, "difference 9.09e-13, relative 4.55e-13, within"),
        # The largest share of its tolerance counts, not the largest difference.
        (
            {"x": [1e6, 1.0]},
            {"x": [1e6 + 2**-30, 1.0 + 2**-41]},
            "difference 4.55e-13, relative 4.55e-13 at value.x[1], within",
        ),
        (0.0, 5e-16, "difference 5e-16, within"),
    ],
)
def test_a_value_that_passes_shows_its_difference(
    expected: Any, actual: Any, text: str
) -> None:
    base = reference(result("cpp", {"a": expected}))
    check = cmp.compare(base, [result("cpp", {"a": actual})], HOST).checks[0]
    assert check.status is Status.PASS
    assert check.summary.startswith(text)


def test_compare_two_reference_files() -> None:
    old = reference(
        result("cpp", {"a": 1.0, "b": 2.0, "c": 3.0}),
        result("java", {"a": 1.0, "b": 2.0, "c": 3.0}),
    )
    new = cmp.compare(
        old,
        [
            result("cpp", {"a": 1.5, "b": 2.0, "c": 3.0}, 150),
            result("java", {"a": 1.5, "b": 2.0}),
        ],
        HOST,
    ).updated
    comparison, languages, host = cmp.compare_saved(old, new, None, "this machine")
    assert (languages, host) == (["cpp", "java"], HOST)
    assert [(c.case, c.language, c.kind) for c in failures(comparison)] == [
        ("a", "all", "value"),  # once: the file has one value for every language
        ("a", "cpp", "speed"),
        ("b", "cpp", "speed"),
        ("c", "cpp", "speed"),
        ("c", "java", "value"),  # lost
    ]
    same, _, _ = cmp.compare_saved(old, old, None, HOST)
    assert not same.failed and not same.notes
    with pytest.raises(SchemaError, match="holds suite 't'"):
        cmp.compare_saved(old, cmp.new_reference("t"), None, HOST)


def test_compare_reference_files_of_several_machines() -> None:
    old = reference(result("cpp", {"a": 1.0}))
    new = copy.deepcopy(old)
    new["speed"][HOST]["cpp"]["cpu_time_ns"]["a"] = 200.0
    new["speed"]["other"] = copy.deepcopy(new["speed"][HOST])
    comparison, _, host = cmp.compare_saved(old, new, None, HOST)
    assert host == HOST and comparison.failed
    assert "other: choose one with --host" in comparison.notes[0]
    comparison, _, host = cmp.compare_saved(old, new, "other", HOST)
    assert host == "other" and not comparison.failed  # a new machine


def test_spread_ignores_an_outlier() -> None:
    assert cmp.spread([100.0, 101.0, 99.0, 100.0, 500.0]) == pytest.approx(0.01)
    assert cmp.spread([100.0]) is None
    assert cmp.spread([0.0, 0.0, 0.0]) is None


def test_a_speed_with_a_wide_spread_is_noted() -> None:
    base = reference(result("cpp", {"a": 1.0}))
    noisy = result("cpp", {"a": 1.0})
    noisy["cases"]["a"]["samples_ns"] = [70.0, 75.0, 100.0, 125.0, 130.0]
    comparison = cmp.compare(base, [noisy], HOST)
    assert not comparison.failed
    assert "±25.0%" in comparison.checks[-1].summary
    assert "a: cpp speed is unreliable" in comparison.notes[0]


def test_speed_ratios_need_the_baseline_and_another_language() -> None:
    results = [
        result("cpp", {"a": 1.0, "b": 1.0}, 50),
        result("python", {"a": 1.0, "c": 1.0}, 200),
    ]
    checks = cmp.compare(cmp.new_reference("s"), results, HOST).checks
    assert cmp.speed_ratios(checks, "cpp") == {"a": {"cpp": 1.0, "python": 4.0}}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"schema": 2}, "schema 1"),
        ({"tolerance": {"relative": 1}}, "missing tolerance absolute, speed"),
        (
            {"tolerance": {"absolute": -1, "relative": 0, "speed": 0}},
            "absolute must be",
        ),
        ({"cases": {"a": {"value": 1}}}, "case a"),
        (
            {"cases": {"a": {"value": 1, "languages": [], "tolerance": {"ratio": 1}}}},
            "unknown tolerance ratio",
        ),
    ],
)
def test_a_bad_reference_is_refused(change: dict[str, Any], message: str) -> None:
    with pytest.raises(SchemaError, match=message):
        cmp.check_reference({**cmp.new_reference("s"), **change})
