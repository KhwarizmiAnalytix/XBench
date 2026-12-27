# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""What differs between a reference and what a run measured, as a file to read.

It judges nothing: :mod:`xbench.compare` says what is outside tolerance. Nothing reads
such a file again, and ``xbench accept`` removes it with its new file.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from xbench.compare import Check, label, Status
from xbench.schema import is_finite, is_number, Json

DIFF_SCHEMA = 1
DIFF_KIND = "diff"
NEW = ".new.json"
DIFF = ".diff.json"


def diff_path(new: Path) -> Path:
    """The file that shows what ``new`` changes."""
    ending = NEW if new.name.endswith(NEW) else new.suffix
    return new.with_name(new.name.removesuffix(ending) + DIFF)


def _apart(old: Any, new: Any) -> Json:
    """How far apart two numbers are, as far as JSON can hold it."""
    try:
        found = {"difference": new - old}
        if old:
            found["relative"] = (new - old) / abs(old)
    except OverflowError:  # an integer beyond the range of the real numbers
        return {}
    return {key: amount for key, amount in found.items() if is_finite(amount)}


def changes(old: Any, new: Any, path: str = "") -> Iterator[Json]:
    """Every place where ``new`` differs from ``old``, within tolerance or not.

    A place that only one of them has lacks the entry of the other one.
    """
    if isinstance(old, dict) and isinstance(new, dict):
        for key in [*old, *(key for key in new if key not in old)]:
            place = f"{path}.{key}" if path else key
            if key not in new:
                yield {"path": place, "reference": old[key]}
            elif key not in old:
                yield {"path": place, "new": new[key]}
            else:
                yield from changes(old[key], new[key], place)
    elif isinstance(old, list) and isinstance(new, list):
        for i, (before, now) in enumerate(zip(old, new)):
            yield from changes(before, now, f"{path}[{i}]")
        shared = min(len(old), len(new))
        for i, item in enumerate(old[shared:], shared):
            yield {"path": f"{path}[{i}]", "reference": item}
        for i, item in enumerate(new[shared:], shared):
            yield {"path": f"{path}[{i}]", "new": item}
    elif is_number(old) and is_number(new):
        if old != new:
            yield {"path": path, "reference": old, "new": new, **_apart(old, new)}
    elif type(old) is not type(new) or old != new:
        yield {"path": path, "reference": old, "new": new}


def outside(checks: Iterable[Check]) -> list[str]:
    """What the report says of the checks that are outside tolerance."""
    texts: list[str] = []
    for check in checks:
        if check.status in (Status.FAIL, Status.IMPROVED):
            texts += check.diffs or [f"{label(check.kind)}: {check.summary}"]
    return texts
