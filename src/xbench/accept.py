# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Puts new files in the place of the reference, all of them or none.

Everything is checked before the first file moves. If the process is killed on the way,
each reference is still a whole file, old or new, and accepting again does the rest.
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Iterable, Sequence
from pathlib import Path

from xbench import folder as fld
from xbench.diff import diff_path
from xbench.schema import check_reference, read_json, SchemaError


def check_file(new: Path, reference: Path) -> list[str]:
    """Refuse a new file that cannot be the reference. Returns what to warn about."""
    try:
        data = check_reference(read_json(new))
    except SchemaError as error:
        raise SchemaError(f"{new}: {error}") from error
    if not reference.exists():
        return []
    try:
        old = check_reference(read_json(reference))
    except SchemaError as error:
        raise SchemaError(f"{reference}: {error}") from error
    if data["suite"] != old["suite"]:
        raise SchemaError(f"{new}: holds suite {data['suite']!r}, not {old['suite']!r}")
    gone = [name for name in old["cases"] if name not in data["cases"]]
    return [f"{new} drops {', '.join(gone)}"] if gone else []


def check_folder(new: Sequence[Path], folder: Path) -> None:
    """Refuse new files that would leave a folder that ``xbench run`` cannot read."""
    fld.read(folder, new)
    places: dict[str, Path] = {}
    kept = fld.reference_files(folder)
    for path in sorted({*kept, *map(fld.accepted_path, new)}):
        other = places.setdefault(str(path).casefold(), path)
        if other != path:
            raise SchemaError(f"{path} and {other} differ only in upper case")


def older_than_reference(new: Iterable[Path]) -> list[str]:
    """Warnings for the new files whose reference changed after the run."""
    return [
        f"{path} is older than {place}, which changed after that run"
        for path in new
        if (place := fld.accepted_path(path)).exists()
        and path.stat().st_mtime_ns < place.stat().st_mtime_ns
    ]


def from_several_runs(new: Iterable[Path]) -> list[str]:
    """A warning when what the new files add does not come from one run."""
    runs: set[str] = set()
    for path in new:
        place = fld.accepted_path(path)
        runs |= _runs(path) - (_runs(place) if place.exists() else set())
    if len(runs) < 2:
        return []
    first, *_, last = sorted(runs)
    return [f"the new values come from {len(runs)} runs, from {first} to {last}"]


def _runs(path: Path) -> set[str]:
    """The runs that the entries of a file say they come from."""
    found: set[str] = set()
    todo = [read_json(path)]
    while todo:
        entry = todo.pop()
        if isinstance(entry, dict):
            if isinstance(text := entry.get("recorded"), str):
                found.add(text.partition(",")[0])  # without the language
            todo += [value for key, value in entry.items() if key != "value"]
    return found


def put_in_place(new: Sequence[Path]) -> None:
    """Move each new file over its reference; when one fails, move all of them back.

    What showed the difference to the old reference goes, once all of them are in place.
    """
    with tempfile.TemporaryDirectory(prefix="xbench-") as backups:
        moves = [
            (path, fld.accepted_path(path), Path(backups) / str(i))
            for i, path in enumerate(new)
        ]
        for _, place, backup in moves:
            if place.exists():
                shutil.copy2(place, backup)
        done: list[tuple[Path, Path, Path]] = []
        try:
            for move in moves:
                move[0].replace(move[1])
                done.append(move)
        except OSError as error:
            stuck = _move_back(done)
            left = f"accepted all the same: {', '.join(stuck)}" if stuck else ""
            raise SchemaError(f"{error}; {left or 'nothing was accepted'}") from error
    for path in new:
        diff_path(path).unlink(missing_ok=True)


def _move_back(done: Iterable[tuple[Path, Path, Path]]) -> list[str]:
    """Undo moves. Returns the references that could not be restored."""
    stuck: list[str] = []
    for path, place, backup in done:
        try:
            shutil.copy2(place, path)
            if backup.exists():
                shutil.copy2(backup, place)
            else:
                place.unlink()
        except OSError:
            stuck.append(str(place))
    return stuck
