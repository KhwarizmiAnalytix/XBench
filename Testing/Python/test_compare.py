# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""What is within tolerance, and what the updated reference holds."""

from __future__ import annotations

import copy
from collections.abc import Sequence
from typing import Any

import pytest

from xbench import compare as cmp
from xbench.compare import Check, Comparison, Run, Status
from xbench.schema import new_reference, same_json, SchemaError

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


def compare(
    reference: dict[str, Any],
    results: Sequence[dict[str, Any]],
    host: str = HOST,
    case_filter: str = "",
    **options: Any,
) -> Comparison:
    return cmp.compare(reference, results, Run(host, case_filter, **options))


def reference(*results: dict[str, Any]) -> dict[str, Any]:
    return compare(new_reference("s"), results).updated


def failures(comparison: Comparison) -> list[Check]:
    return [c for c in comparison.checks if c.status is Status.FAIL]


def test_equal_results_pass_and_leave_the_reference() -> None:
    base = reference(result("cpp", {"a": 1.0}), result("python", {"a": 1.0}))
    same = compare(base, [result("cpp", {"a": 1.0}), result("python", {"a": 1.0})])
    assert {c.status for c in same.checks} == {Status.PASS}
    assert len(same.checks) == 4
    assert same.updated == base


def test_values_within_tolerance_do_not_move_the_reference() -> None:
    base = reference(result("cpp", {"a": 1.0}))
    near = compare(base, [result("cpp", {"a": 1.0 + 1e-13}, ns=104)])
    assert not near.failed
    assert near.updated == base


def test_only_what_differs_is_updated() -> None:
    base = reference(result("cpp", {"a": 1.0, "b": 2.0}))
    before = copy.deepcopy(base)
    moved = compare(base, [result("cpp", {"a": 1.0 + 1e-13, "b": 3.0})])
    (failure,) = failures(moved)
    assert (failure.case, failure.kind) == ("b", "value")
    assert moved.updated["cases"]["a"]["value"] == 1.0
    assert moved.updated["cases"]["b"]["value"] == 3.0
    assert base == before


@pytest.mark.parametrize(
    ("ns", "status"),
    [
        (109, Status.PASS),
        (91, Status.PASS),
        (111, Status.FAIL),
        (89, Status.IMPROVED),
    ],
)
def test_only_a_slower_speed_fails(ns: float, status: Status) -> None:
    base = reference(result("cpp", {"a": 1.0}))
    comparison = compare(base, [result("cpp", {"a": 1.0}, ns=ns)])
    check = comparison.checks[-1]
    assert check.status is status
    assert comparison.failed == (status is Status.FAIL)
    if status is Status.PASS:
        assert comparison.updated == base
    else:  # both are candidates for the reference
        speeds = comparison.updated["speed"][HOST]["cpp"]["cpu_time_ns"]
        assert speeds == {"a": ns}
    if status is Status.FAIL:
        assert check.diffs[0].startswith(
            "speed: slower: 111 ns ±0.0%, reference 100 ns"
        )


def test_an_improvement_fails_on_demand() -> None:
    base = reference(result("cpp", {"a": 1.0}))
    faster = [result("cpp", {"a": 1.0}, ns=50)]
    strict = compare(base, faster, strict=frozenset({Status.IMPROVED}))
    assert [c.kind for c in failures(strict)] == ["speed"]
    assert strict.updated == compare(base, faster).updated


def test_a_tolerance_for_each_direction() -> None:
    base = reference(result("cpp", {"a": 1.0}))
    base["tolerance"]["speed"] = {"worse": 0.5, "better": 0.05}
    statuses = [
        compare(base, [result("cpp", {"a": 1.0}, ns=ns)]).checks[-1].status
        for ns in (149, 151, 96, 94)
    ]
    assert statuses == [Status.PASS, Status.FAIL, Status.PASS, Status.IMPROVED]


@pytest.mark.parametrize(
    ("samples", "status"),
    [
        ([90.0, 95.0, 120.0, 145.0, 150.0], Status.UNSTABLE),  # +20% ±20.8%
        ([150.0, 160.0, 200.0, 240.0, 250.0], Status.FAIL),  # +100% ±20%: not noise
        ([119.0, 120.0, 121.0], Status.FAIL),
        ([60.0, 65.0, 85.0, 105.0, 110.0], Status.UNSTABLE),  # not faster either
    ],
)
def test_a_difference_within_the_noise_shows_nothing(
    samples: list[float], status: Status
) -> None:
    base = reference(result("cpp", {"a": 1.0}))
    noisy = result("cpp", {"a": 1.0})
    noisy["cases"]["a"]["samples_ns"] = samples
    comparison = compare(base, [noisy])
    assert comparison.checks[-1].status is status
    if status is Status.UNSTABLE:
        assert not comparison.failed and comparison.updated == base
        strict = compare(base, [noisy], strict=frozenset({Status.UNSTABLE}))
        assert strict.failed


def test_speeds_of_another_machine_are_not_compared() -> None:
    base = reference(result("cpp", {"a": 1.0}))
    other = compare(base, [result("cpp", {"a": 1.0}, ns=900)], "other")
    assert not other.failed
    assert other.checks[-1].status is Status.NEW
    assert set(other.updated["speed"]) == {HOST, "other"}


def test_speed_of_a_debug_build_is_not_compared() -> None:
    base = reference(result("cpp", {"a": 1.0}))
    debug = result("cpp", {"a": 1.0}, ns=900, optimized=False)
    comparison = compare(base, [debug])
    assert [c.kind for c in comparison.checks] == ["value"]
    assert "not an optimized build" in comparison.notes[0]
    assert comparison.updated == base


def test_a_case_without_a_reference_fails() -> None:
    base = reference(result("cpp", {"a": 1.0}))
    comparison = compare(base, [result("cpp", {"a": 1.0, "b": 2.0})])
    assert [c.case for c in failures(comparison)] == ["b"]
    assert comparison.updated["cases"]["b"] == {"languages": ["cpp"], "value": 2.0}


def test_a_new_language_with_the_same_value_does_not_fail() -> None:
    base = reference(result("cpp", {"a": 1.0}))
    both = [result("cpp", {"a": 1.0}), result("java", {"a": 1.0})]
    comparison = compare(base, both)
    assert not comparison.failed
    assert comparison.updated["cases"]["a"]["languages"] == ["cpp", "java"]


def test_a_case_that_a_language_stops_running_fails() -> None:
    base = reference(result("cpp", {"a": 1.0, "b": 2.0}), result("java", {"b": 2.0}))
    comparison = compare(base, [result("cpp", {"a": 1.0}), result("java", {"a": 1.0})])
    assert [(c.case, c.language) for c in failures(comparison)] == [
        ("b", "cpp"),
        ("b", "java"),
    ]
    assert set(comparison.updated["cases"]) == {"a"}
    assert "b" not in comparison.updated["speed"][HOST]["cpp"]["cpu_time_ns"]


def test_a_language_that_did_not_run_is_not_missing() -> None:
    base = reference(result("cpp", {"a": 1.0}), result("java", {"a": 1.0}))
    comparison = compare(base, [result("cpp", {"a": 1.0})])
    assert [(c.language, c.kind) for c in comparison.checks] == [
        ("cpp", "value"),
        ("cpp", "speed"),
    ]
    assert comparison.updated == base


def test_languages_that_disagree_are_reported() -> None:
    base = reference(result("cpp", {"a": 1.0}), result("java", {"a": 1.0}))
    one = compare(base, [result("cpp", {"a": 2.0}), result("java", {"a": 1.0})])
    assert one.updated["cases"]["a"]["value"] == 2.0
    assert one.notes == [
        "a: java disagrees with cpp, whose value is the new one",
    ]
    # Accepting the new file does not hide the disagreement.
    again = compare(one.updated, [result("java", {"a": 1.0})])
    assert again.failed


def test_a_case_has_its_own_tolerance() -> None:
    base = reference(result("cpp", {"a": 1.0, "b": 1.0}))
    base["cases"]["a"]["tolerance"] = {"relative": 0.1, "speed": 1.0}
    comparison = compare(base, [result("cpp", {"a": 1.05, "b": 1.05}, 150)])
    assert [(c.case, c.kind) for c in failures(comparison)] == [
        ("b", "value"),
        ("b", "speed"),
    ]


def test_another_compiler_is_noted() -> None:
    base = reference(result("cpp", {"a": 1.0}))
    other = result("cpp", {"a": 1.0}, environment="compiler 2")
    (note,) = compare(base, [other]).notes
    assert "compiler 1" in note and "compiler 2" in note


def test_a_case_that_the_filter_leaves_out_is_not_missing() -> None:
    base = reference(result("cpp", {"df_1y": 1.0, "df_5y": 2.0, "npv": 3.0}))
    only = result("cpp", {"df_1y": 1.0})
    comparison = compare(base, [only], HOST, "df")
    assert [c.case for c in failures(comparison)] == ["df_5y"]  # this one is lost
    assert set(comparison.updated["cases"]) == {"df_1y", "npv"}
    assert not compare(base, [only], HOST, "1y").failed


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
    check = compare(base, [result("cpp", {"a": actual})]).checks[0]
    assert check.status is Status.PASS
    assert check.summary.startswith(text)


def test_compare_two_reference_files() -> None:
    old = reference(
        result("cpp", {"a": 1.0, "b": 2.0, "c": 3.0}),
        result("java", {"a": 1.0, "b": 2.0, "c": 3.0}),
    )
    new = compare(
        old,
        [
            result("cpp", {"a": 1.5, "b": 2.0, "c": 3.0}, 150),
            result("java", {"a": 1.5, "b": 2.0}),
        ],
    ).updated
    comparison, results, run = cmp.compare_saved(old, new, None, "this machine")
    assert ([r["language"] for r in results], run.host) == (["cpp", "java"], HOST)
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
        cmp.compare_saved(old, new_reference("t"), None, HOST)


def test_compare_reference_files_of_several_machines() -> None:
    old = reference(result("cpp", {"a": 1.0}))
    new = copy.deepcopy(old)
    new["speed"][HOST]["cpp"]["cpu_time_ns"]["a"] = 200.0
    new["speed"]["other"] = copy.deepcopy(new["speed"][HOST])
    comparison, _, run = cmp.compare_saved(old, new, None, HOST)
    assert run.host == HOST and comparison.failed
    assert "other: choose one with --host" in comparison.notes[0]
    comparison, _, run = cmp.compare_saved(old, new, "other", HOST)
    assert run.host == "other" and not comparison.failed  # a new machine


def test_spread_ignores_an_outlier() -> None:
    assert cmp.spread([100.0, 101.0, 99.0, 100.0, 500.0]) == pytest.approx(0.01)
    assert cmp.spread([100.0]) is None
    assert cmp.spread([0.0, 0.0, 0.0]) is None


def test_a_speed_with_a_wide_spread_is_noted() -> None:
    base = reference(result("cpp", {"a": 1.0}))
    noisy = result("cpp", {"a": 1.0})
    noisy["cases"]["a"]["samples_ns"] = [70.0, 75.0, 100.0, 125.0, 130.0]
    comparison = compare(base, [noisy])
    assert not comparison.failed
    assert "±25.0%" in comparison.checks[-1].summary
    assert "a: cpp speed is unreliable" in comparison.notes[0]


def test_speed_ratios_need_the_baseline_and_another_language() -> None:
    results = [
        result("cpp", {"a": 1.0, "b": 1.0}, 50),
        result("python", {"a": 1.0, "c": 1.0}, 200),
    ]
    assert cmp.speed_ratios(results) == {"a": {"cpp": 1.0, "python": 4.0}}
    # The elapsed time counts when every language has it.
    for r, ns in zip(results, (100.0, 300.0)):
        r["cases"]["a"]["measures"] = {"real_time_ns": [ns]}
    assert cmp.speed_ratios(results) == {"a": {"cpp": 1.0, "python": 3.0}}
    results[0]["optimized"] = False
    assert cmp.speed_ratios(results) == {}


def test_what_changed_is_recorded() -> None:
    base = reference(result("cpp", {"a": True, "b": 2.0, "c": 3.0}))
    same = compare(base, [result("cpp", {"a": True, "b": 2.0, "c": 3.0})])
    assert same.changed == set()
    moved = compare(base, [result("cpp", {"a": 1, "b": 2.0})])
    assert moved.changed == {("cpp", "a", "value"), ("cpp", "c", "value")}
    slower = compare(base, [result("cpp", {"a": True, "b": 2.0, "c": 3.0}, 200)])
    assert slower.changed == {("cpp", name, "speed") for name in "abc"}


def test_a_new_file_keeps_the_speeds_of_the_cases_that_did_not_run() -> None:
    base = reference(result("cpp", {"a": 1.0, "b": 2.0}))
    values = {"a": 1.0, "b": 2.0}
    full = compare(base, [result("cpp", values, 200)]).updated
    only = compare(base, [result("cpp", {"a": 1.0}, 100)], HOST, "a").updated
    merged = cmp.keep_other_cases(full, only, "a")
    speeds = merged["speed"][HOST]["cpp"]["cpu_time_ns"]
    assert speeds == {"a": 100.0, "b": 200.0}
    # A machine that only the earlier run had, for a case that ran again since.
    other = compare(base, [result("cpp", {"a": 1.0}, 100)], "other", "a").updated
    assert same_json(cmp.keep_other_cases(other, only, "a"), base)


def with_measures(ns: float = 100.0, **measures: float) -> dict[str, Any]:
    """A result of cpp for the case ``a`` with other measures than its CPU time."""
    data = result("cpp", {"a": 1.0}, ns)
    data["cases"]["a"]["measures"] = {k: [v] * 3 for k, v in measures.items()}
    return data


def judged(**tolerance: Any) -> dict[str, Any]:
    empty = new_reference("s", tolerance)
    measures = with_measures(real_time_ns=200, allocations=3, allocated_bytes=0)
    return compare(empty, [measures]).updated


def test_other_measures_count_when_they_have_a_tolerance() -> None:
    base = judged(real_time=0.2, allocations=0, allocated_bytes=0)
    speeds = base["speed"][HOST]["cpp"]
    assert speeds["real_time_ns"] == {"a": 200.0}
    assert (speeds["allocations"], speeds["allocated_bytes"]) == ({"a": 3.0}, {"a": 0})
    comparison = compare(
        base, [with_measures(real_time_ns=250, allocations=4, allocated_bytes=16)]
    )
    assert [c.diffs[0] for c in failures(comparison)] == [
        "real time: slower: 250 ns ±0.0%, reference 200 ns, +25.0% (tolerance 20%)",
        "allocations: more: 4, reference 3, +33.3% (tolerance 0%)",
        "allocated bytes: more: 16 bytes, reference 0 (tolerance 0%)",
    ]
    fewer = with_measures(real_time_ns=200, allocations=2, allocated_bytes=0)
    assert [c.status for c in compare(base, [fewer]).checks] == [
        Status.PASS,
        Status.PASS,
        Status.PASS,
        Status.IMPROVED,
        Status.PASS,
    ]


def test_a_measure_without_a_tolerance_is_neither_judged_nor_recorded() -> None:
    base = judged()
    assert set(base["speed"][HOST]["cpp"]) == {"environment", "cpu_time_ns"}
    result = with_measures(real_time_ns=900, allocations=9)
    assert [c.kind for c in compare(base, [result]).checks] == ["value", "speed"]
    no_speed = judged(speed=None, allocations=0)
    assert "cpu_time_ns" not in no_speed["speed"][HOST]["cpp"]
    slower = with_measures(900, allocations=3)
    assert not compare(no_speed, [slower]).failed
    saved, _, _ = cmp.compare_saved(no_speed, no_speed, None, HOST)
    assert [c.kind for c in saved.checks] == ["value", "allocations"]


def test_a_measure_that_is_lost_fails() -> None:
    base = judged(allocations=0)
    lost = compare(base, [with_measures()])
    (failure,) = failures(lost)
    assert failure.diffs == ["allocations: cpp no longer measures it"]
    assert lost.changed == {("cpp", "a", "allocations")}
    assert lost.updated["speed"][HOST]["cpp"]["allocations"] == {}
    # A run that measures nothing does not lose anything.
    values_only = with_measures()
    values_only["cases"]["a"].update(samples_ns=[], measures={})
    assert not compare(base, [values_only]).failed


def test_a_case_that_does_not_use_the_gpu() -> None:
    base = compare(
        new_reference("s", {"gpu_time": 0.1}), [with_measures(gpu_time_ns=0)]
    )
    assert "gpu_time_ns" not in base.updated["speed"][HOST]["cpp"]
    assert base.notes == []
    used = compare(base.updated, [with_measures(gpu_time_ns=5)]).updated
    assert used["speed"][HOST]["cpp"]["gpu_time_ns"] == {"a": 5.0}
    (failure,) = failures(compare(used, [with_measures(gpu_time_ns=0)]))
    assert failure.diffs == ["gpu time: cpp no longer measures it"]


def test_what_the_cpu_time_does_not_show() -> None:
    base = judged()
    parallel = with_measures(100, real_time_ns=25)
    parallel["cases"]["a"]["items"] = 1000
    summary = compare(base, [parallel]).checks[-1].summary
    assert summary.endswith("+0.0%, wall 25 ns, 4e+10 items/s")
    assert (
        "wall" not in compare(base, [with_measures(real_time_ns=95)]).checks[1].summary
    )


def test_where_the_entries_come_from_is_recorded() -> None:
    first = result("cpp", {"a": 1.0, "b": 2.0}, context={"simd": "neon", "threads": 8})
    base = compare(new_reference("s"), [first], recorded="run 1").updated
    assert base["cases"]["a"]["recorded"] == "run 1"
    assert base["speed"][HOST]["cpp"] == {
        "environment": "compiler 1",
        "context": {"simd": "neon", "threads": 8},
        "recorded": "run 1",
        "cpu_time_ns": {"a": 100.0, "b": 100.0},
    }
    changes = {"context": {"simd": "sve"}, "environment": "compiler 2"}
    second = result("cpp", {"a": 1.0, "b": 3.0}, 100, **changes)
    comparison = compare(base, [second], recorded="run 2")
    # Only what changes gets the new run.
    assert comparison.updated["cases"]["a"]["recorded"] == "run 1"
    assert comparison.updated["cases"]["b"]["recorded"] == "run 2"
    assert comparison.updated["speed"] == base["speed"]
    # Neither a compiler nor a context is another machine: they are noted.
    assert comparison.notes == [
        "cpp: speed reference measured with compiler 1, this run used compiler 2",
        "cpp: speed reference measured with simd neon, this run used simd sve",
        "cpp: speed reference measured with threads 8, this run used threads nothing",
    ]
    faster = result("cpp", {"a": 1.0, "b": 2.0}, 50, environment="compiler 2")
    speeds = compare(base, [faster], recorded="run 2").updated["speed"][HOST]["cpp"]
    assert "context" not in speeds
    assert (speeds["environment"], speeds["recorded"]) == ("compiler 2", "run 2")


def test_the_language_of_a_new_value_is_recorded() -> None:
    results = [result("cpp", {"a": 1.0}), result("java", {"a": 1.0, "b": 2.0})]
    cases = compare(new_reference("s"), results, recorded="run 1").updated["cases"]
    assert cases["a"]["recorded"] == "run 1, cpp"
    assert cases["b"]["recorded"] == "run 1, java"


@pytest.mark.parametrize(
    "given", [{"source": "Strata 2.12"}, {"compare": "bound"}], ids=["source", "bound"]
)
def test_a_run_does_not_replace_a_value_from_elsewhere(given: dict[str, str]) -> None:
    base = reference(result("cpp", {"a": 1.0, "b": 1.0}))
    base["cases"]["a"].update(given)
    comparison = compare(base, [result("cpp", {"a": 1.5, "b": 1.5})])
    assert [c.case for c in failures(comparison)] == ["a", "b"]
    assert comparison.changed == {("cpp", "b", "value")}
    assert comparison.updated["cases"]["a"] == base["cases"]["a"]
    assert comparison.notes[0].startswith("a: no new file replaces a value that has")
    # Another language is still recorded when it agrees.
    java = compare(base, [result("java", {"a": 1.0})]).updated["cases"]["a"]
    assert (java["languages"], java["value"]) == (["cpp", "java"], 1.0)


def test_a_tolerance_for_new_cases() -> None:
    base = reference(result("cpp", {"a": 1.0}))
    results = [result("cpp", {"a": 1.0, "b": 2.0}, 130)]
    comparison = compare(base, results, tolerance={"speed": 0.5})
    assert [(c.case, c.kind) for c in failures(comparison)] == [
        ("a", "speed"),
        ("b", "value"),
    ]
    assert "tolerance" not in comparison.updated["cases"]["a"]
    assert comparison.updated["cases"]["b"]["tolerance"] == {"speed": 0.5}
    assert not compare(
        comparison.updated, [result("cpp", {"b": 2.0}, 190)], "", "b"
    ).failed


def test_the_way_to_compare_is_that_of_the_case() -> None:
    base = reference(result("cpp", {"a": [1.0, 2.0]}))
    swapped = [result("cpp", {"a": [2.0, 1.0]})]
    assert compare(base, swapped).failed
    base["cases"]["a"]["compare"] = "unordered"
    assert not compare(base, swapped).failed


def test_combine_takes_the_median_of_each_run() -> None:
    runs = [with_measures(ns, real_time_ns=2 * ns) for ns in (100.0, 130.0, 101.0)]
    runs[0]["cases"]["a"]["samples_ns"] = [99.0, 100.0, 900.0]
    case = cmp.combine(runs)["cases"]["a"]
    assert case["samples_ns"] == [100.0, 130.0, 101.0]
    assert case["measures"] == {"real_time_ns": [200.0, 260.0, 202.0]}
    with pytest.raises(SchemaError, match="cpp: another run measured other cases"):
        cmp.combine([runs[0], with_measures()])


def test_languages_must_agree_with_the_first() -> None:
    values: dict[str, dict[str, Any]] = {
        "cpp": {"same": 1.0, "off": 1.0, "own": 1.0, "bound": 1e-13, "cpp only": 1.0},
        "java": {"same": 1.0, "off": 1.1, "own": 1.1, "bound": 2e-13, "java only": 1.0},
    }
    results = [result(language, x) for language, x in values.items()]
    references = {r["language"]: reference(r) for r in results}
    references["java"]["cases"]["own"]["independent"] = True
    references["java"]["cases"]["bound"].update(compare="bound", value=1e-12)
    run = Run(HOST)
    checks = [
        c
        for r in results
        for c in cmp.compare(references[r["language"]], [r], run).checks
    ]
    assert not any(c.status is Status.FAIL for c in checks)
    cmp.check_agreement(checks, results, references, run)
    (failure,) = [c for c in checks if c.status is Status.FAIL]
    assert (failure.case, failure.language, failure.kind) == ("off", "java", "value")
    assert failure.summary == "differs from cpp in this run"
    assert failure.diffs[0].startswith("value: cpp 1.0, got 1.1, difference 0.1")
    assert cmp.missing_cases(results) == {"java": ["cpp only"]}


def speed(comparison: Comparison) -> Check:
    return next(c for c in comparison.checks if c.kind == "speed")


def test_a_degraded_speed_keeps_the_old_one_and_is_judged_against_both() -> None:
    base = reference(result("cpp", {"a": 1.0}, ns=100.0))
    degraded = compare(base, [result("cpp", {"a": 1.0}, ns=150.0)])
    assert speed(degraded).status is Status.FAIL
    accepted = degraded.updated
    machine = accepted["speed"][HOST]["cpp"]
    assert machine["cpu_time_ns"] == {"a": 150.0}
    assert machine["previous"] == {"cpu_time_ns": {"a": 100.0}}

    still = compare(accepted, [result("cpp", {"a": 1.0}, ns=150.0)])
    assert speed(still).status is Status.WARN
    assert not still.failed
    assert still.updated == accepted

    worse = compare(accepted, [result("cpp", {"a": 1.0}, ns=200.0)])
    assert speed(worse).status is Status.FAIL
    assert worse.updated["speed"][HOST]["cpp"]["previous"] == machine["previous"]

    back = compare(accepted, [result("cpp", {"a": 1.0}, ns=100.0)])
    assert speed(back).status is Status.IMPROVED
    assert "previous" not in back.updated["speed"][HOST]["cpp"]
