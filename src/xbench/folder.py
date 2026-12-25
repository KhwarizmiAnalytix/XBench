# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""A reference with one file per case and language: ``<folder>/<language>/<case>.json``.

A ``/`` in the name of a case makes a subfolder. In memory, each language has a
reference of its own, in the form that :mod:`xbench.compare` reads.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.parse import quote

from xbench import compare as cmp
from xbench.compare import Comparison, Json, SchemaError

CASE_SCHEMA = 1
NEW = ".new.json"

References = dict[str, Json]  # language -> its reference


def is_folder(reference: Path) -> bool:
    return reference.is_dir() or reference.suffix != ".json"


def case_path(folder: Path, language: str, case: str, ending: str = ".json") -> Path:
    """The file of a case; characters that a file system may refuse become %XX."""
    parts = [quote(part, safe=" ()+,=") for part in [language, *case.split("/")]]
    if any(part in ("", ".", "..") for part in parts):
        raise SchemaError(f"case {case!r} of {language!r} cannot name a file")
    if parts[-1].endswith(".new"):  # not the new file of another case
        parts[-1] = parts[-1][: -len(".new")] + "%2Enew"
    return folder.joinpath(*parts[:-1], parts[-1] + ending)


def _read_file(path: Path) -> Json:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("schema") != CASE_SCHEMA:
            raise SchemaError(f"not an xbench case of schema {CASE_SCHEMA}")
        wanted = {"suite", "case", "language", "tolerance", "value", "speed"}
        if missing := wanted - set(data):
            raise SchemaError(f"missing {', '.join(sorted(missing))}")
        cmp.check_tolerance(data["tolerance"], "case", complete=True)
    except (SchemaError, json.JSONDecodeError, OSError) as error:
        raise SchemaError(f"{path}: {error}") from error
    return data


def new_files(folder: Path) -> list[Path]:
    return sorted(folder.rglob(f"*{NEW}"))


def read(folder: Path, with_new: bool = False) -> References:
    """The reference of each language; ``with_new`` prefers the new file of a case."""
    paths = {p for p in folder.rglob("*.json") if not p.name.endswith(NEW)}
    if with_new:
        new = new_files(folder)
        paths -= {p.with_name(p.name.removesuffix(NEW) + ".json") for p in new}
        paths.update(new)
    references: References = {}
    environments: dict[tuple[str, str], set[str]] = {}
    suites: set[str] = set()
    for path in sorted(paths):
        data = _read_file(path)
        name, language = data["case"], data["language"]
        ending = NEW if path.name.endswith(NEW) else ".json"
        place = case_path(folder, language, name, ending)
        if path != place:
            raise SchemaError(f"{path}: holds case {name!r} of {language}, not its own")
        suites.add(data["suite"])
        reference = references.setdefault(language, cmp.new_reference(data["suite"]))
        reference["cases"][name] = {
            "languages": [language],
            "value": data["value"],
            "tolerance": data["tolerance"],
        }
        for host, speed in data["speed"].items():
            machine = reference["speed"].setdefault(host, {})
            speeds = machine.setdefault(language, {"cpu_time_ns": {}})
            speeds["cpu_time_ns"][name] = speed["cpu_time_ns"]
            environments.setdefault((language, host), set()).add(speed["environment"])
    if len(suites) > 1:
        raise SchemaError(f"{folder}: holds the suites {', '.join(sorted(suites))}")
    for (language, host), names in environments.items():
        # Files accepted at different times may differ in it.
        speeds = references[language]["speed"][host][language]
        speeds["environment"] = " and ".join(sorted(names))
    return references


def _merge(comparisons: Mapping[str, Comparison]) -> Comparison:
    """One comparison; its ``updated`` holds the reference of each language."""
    return Comparison(
        [check for c in comparisons.values() for check in c.checks],
        list(dict.fromkeys(note for c in comparisons.values() for note in c.notes)),
        {language: c.updated for language, c in comparisons.items()},
    )


def compare(
    folder: Path,
    references: References,
    results: Sequence[Json],
    host: str,
    case_filter: str,
) -> Comparison:
    """Compare each language with its own files."""
    comparisons: dict[str, Comparison] = {}
    for result in results:
        language = result["language"]
        reference = references.get(language) or cmp.new_reference(result["suite"])
        comparison = cmp.compare(reference, [result], host, case_filter)
        for name in reference["cases"]:
            if name not in comparison.updated["cases"]:
                path = case_path(folder, language, name)
                comparison.notes.append(f"if {name} is gone on purpose, delete {path}")
        comparisons[language] = comparison
    return _merge(comparisons)


def compare_saved(
    references: References, saved: Any, host: str | None, default_host: str
) -> tuple[Comparison, list[str], str]:
    """Compare a saved report, or the references of another folder.

    Returns what :func:`xbench.compare.compare_saved` does.
    """
    suite = next(iter(references.values()))["suite"]
    empty = cmp.new_reference(suite)
    others: dict[str, Any]
    if isinstance(saved, dict) and "results" in saved:
        others = {r["language"]: {**saved, "results": [r]} for r in saved["results"]}
    else:
        others = {
            language: saved.get(language, empty)
            for language in dict.fromkeys([*references, *saved])
        }
        if host is None:
            changed = {
                machine
                for language, other in others.items()
                for machine, speed in other["speed"].items()
                if speed != references.get(language, empty)["speed"].get(machine)
            }
            host = default_host
            if changed and default_host not in changed:
                host = min(changed)
    comparisons: dict[str, Comparison] = {}
    for language, other in others.items():
        reference = references.get(language, empty)
        comparison, _, host = cmp.compare_saved(reference, other, host, default_host)
        # Files hold the value of one language, never of all.
        comparison.checks = [replace(c, language=language) for c in comparison.checks]
        comparisons[language] = comparison
    return _merge(comparisons), list(comparisons), host or default_host


def write_new(
    folder: Path,
    references: References,
    comparison: Comparison,
    results: Iterable[Json],
    output: Path | None = None,
) -> list[Path]:
    """Write a new file for each case that changed, in ``output`` or beside the old one.

    Returns the files.
    """
    written: dict[str, Path] = {}
    for result in results:
        language = result["language"]
        updated = comparison.updated[language]
        old = references.get(language) or cmp.new_reference(updated["suite"])
        for name, case in updated["cases"].items():
            before = old["cases"].get(name, {})
            speed: Json = {}
            changed = "value" not in before or before["value"] != case["value"]
            for host, machine in updated["speed"].items():
                ns = machine.get(language, {}).get("cpu_time_ns", {}).get(name)
                if ns is None:
                    continue
                was = old["speed"].get(host, {}).get(language, {})
                environment = machine[language]["environment"]
                if was.get("cpu_time_ns", {}).get(name) == ns:
                    environment = _environment(folder, language, name, host)
                else:
                    changed = True
                speed[host] = {"environment": environment, "cpu_time_ns": ns}
            if not changed:
                continue
            path = case_path(output or folder, language, name, NEW)
            if written.setdefault(str(path).casefold(), path) != path:
                raise SchemaError(f"{path}: another case differs only in upper case")
            tolerance = {**updated["tolerance"], **case.get("tolerance", {})}
            data = {
                "schema": CASE_SCHEMA,
                "suite": updated["suite"],
                "case": name,
                "language": language,
                "tolerance": tolerance,
                "value": case["value"],
                "speed": speed,
            }
            path.parent.mkdir(parents=True, exist_ok=True)
            text = json.dumps(data, indent=2, ensure_ascii=False)
            path.write_text(text + "\n", encoding="utf-8")
    return list(written.values())


def _environment(folder: Path, language: str, name: str, host: str) -> str:
    """What a speed that did not change was measured with."""
    data = _read_file(case_path(folder, language, name))
    return str(data["speed"][host]["environment"])


def remove_new(folder: Path, languages: Iterable[str]) -> None:
    """Remove the new files of an earlier run, which are out of date."""
    for language in languages:
        for path in new_files(folder / quote(language, safe=" ()+,=")):
            path.unlink()
