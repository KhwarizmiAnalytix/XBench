# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""A reference with one file per case and language: ``<folder>/<language>/<case>.json``.

A ``/`` in the name of a case makes a subfolder. In memory, each language has a
reference of its own, in the form that :mod:`xbench.compare` reads. Its cases hold all
that their files do, so that a new file keeps what a run does not change.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

from xbench import compare as cmp, schema
from xbench.compare import Comparison, Run, Status
from xbench.schema import Json, MEASURES, SchemaError

CASE_SCHEMA = 1
NEW = ".new.json"
# The order in a file; what else it holds comes last.
FIELDS = (
    *("schema", "suite", "case", "language", "tolerance"),
    *("compare", "independent", "source", "value", "recorded", "speed"),
)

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
        data = schema.read_json(path)
        if not isinstance(data, dict) or data.get("schema") != CASE_SCHEMA:
            raise SchemaError(f"not an xbench case of schema {CASE_SCHEMA}")
        wanted = {"suite", "case", "language", "tolerance", "value", "speed"}
        if missing := wanted - set(data):
            raise SchemaError(f"missing {', '.join(sorted(missing))}")
        for key in ("suite", "case", "language"):
            schema.check_text(data[key], key)
        schema.check_tolerance(data["tolerance"], "case", complete=True)
        schema.check_expected(data, "")
        schema.check_object(data["speed"], "speed")
        for host, speeds in data["speed"].items():
            schema.check_speeds(speeds, f"speed.{host}", by_case=False)
    except SchemaError as error:
        raise SchemaError(f"{path}: {error}") from error
    return data


def new_files(folder: Path) -> list[Path]:
    return sorted(folder.rglob(f"*{NEW}"))


def accepted_path(new: Path) -> Path:
    """The file that a new file replaces when it is accepted."""
    return new.with_name(new.name.removesuffix(NEW) + ".json")


def read(folder: Path, new: Iterable[Path] = ()) -> References:
    """The reference of each language, as if the files ``new`` were accepted."""
    paths = {p for p in folder.rglob("*.json") if not p.name.endswith(NEW)}
    new = set(new)
    paths -= {accepted_path(p) for p in new}
    paths |= new
    references: References = {}
    # What the speeds of a language were measured with may differ between its files.
    origins: dict[tuple[str, str], dict[str, set[str]]] = {}
    suites: set[str] = set()
    for path in sorted(paths):
        data = _read_file(path)
        name, language = data["case"], data["language"]
        ending = NEW if path.name.endswith(NEW) else ".json"
        place = case_path(folder, language, name, ending)
        if path != place:
            raise SchemaError(f"{path}: holds case {name!r} of {language}, not its own")
        suites.add(data["suite"])
        reference = references.setdefault(language, schema.new_reference(data["suite"]))
        reference["cases"][name] = {**data, "languages": [language]}
        for host, measured in data["speed"].items():
            speeds = reference["speed"].setdefault(host, {}).setdefault(language, {})
            for column in MEASURES.values():
                if column in measured:
                    speeds.setdefault(column, {})[name] = measured[column]
            texts = {"": measured["environment"], **measured.get("context", {})}
            for key, text in texts.items():
                origin = origins.setdefault((language, host), {})
                origin.setdefault(key, set()).add(str(text))
    if len(suites) > 1:
        raise SchemaError(f"{folder}: holds the suites {', '.join(sorted(suites))}")
    for (language, host), origin in origins.items():
        joined = {key: " and ".join(sorted(texts)) for key, texts in origin.items()}
        speeds = references[language]["speed"][host][language]
        speeds["environment"] = joined.pop("")
        speeds["context"] = joined
    return references


def compare(
    folder: Path, references: References, results: Sequence[Json], run: Run
) -> Comparison:
    """Compare each language with its own files, and with the first one of the run.

    ``updated`` of the comparison holds the reference of each language.
    """
    own = {
        result["language"]: references.get(result["language"])
        or schema.new_reference(result["suite"])
        for result in results
    }
    merged = Comparison([], [], {})
    for result in results:
        language = result["language"]
        comparison = cmp.compare(own[language], [result], run)
        merged.checks += comparison.checks
        merged.notes += [n for n in comparison.notes if n not in merged.notes]
        merged.updated[language] = comparison.updated
        merged.changed |= comparison.changed
        for name in own[language]["cases"]:
            if name not in comparison.updated["cases"]:
                path = case_path(folder, language, name)
                merged.notes.append(f"if {name} is gone on purpose, delete {path}")
    if len(results) > 1:
        cmp.check_agreement(merged.checks, results, own, run)
    return merged


def compare_saved(
    folder: Path,
    references: References,
    saved: Any,
    host: str | None,
    default_host: str,
    strict: frozenset[Status] = frozenset(),
) -> tuple[Comparison, list[Json], Run]:
    """Compare a saved report, or the references of another folder.

    Returns what :func:`xbench.compare.compare_saved` does.
    """
    empty = schema.new_reference(next(iter(references.values()))["suite"])
    if isinstance(saved, dict) and "results" in saved:
        results, host, case_filter, _ = cmp.saved_results(
            empty, saved, host, default_host
        )
        run = Run(host, case_filter, strict=strict)
        return compare(folder, references, results, run), results, run
    # `xbench run` changes the speeds of the machine it runs on.
    changed = {
        machine
        for language, other in saved.items()
        for machine, speeds in other["speed"].items()
        if speeds != references.get(language, empty)["speed"].get(machine)
    }
    if not host:
        elsewhere = changed and default_host not in changed
        host = min(changed) if elsewhere else default_host
    results = []
    # The others are compared with the first language, which is the native one.
    for language in sorted({*references, *saved}, key=lambda x: (x != "cpp", x)):
        other = saved.get(language, empty)
        if other["suite"] != empty["suite"]:
            raise SchemaError(f"holds suite {other['suite']!r}, not {empty['suite']!r}")
        results += cmp.as_results(references.get(language, empty), other, host)
    run = Run(host, strict=strict)
    return compare(folder, references, results, run), results, run


def write_new(
    folder: Path, comparison: Comparison, results: Iterable[Json], host: str
) -> list[Path]:
    """Write in ``folder`` a new file for each case that changed. Returns the files."""
    written: dict[str, Path] = {}
    for result in results:
        language = result["language"]
        updated = comparison.updated[language]
        kinds: dict[str, set[str]] = {}
        for who, name, kind in comparison.changed:
            if who == language:
                kinds.setdefault(name, set()).add(kind)
        for name, case in updated["cases"].items():
            if name not in kinds:
                continue
            path = case_path(folder, language, name, NEW)
            if written.setdefault(str(path).casefold(), path) != path:
                raise SchemaError(f"{path}: another case differs only in upper case")
            data: Json = {
                **case,
                "schema": CASE_SCHEMA,
                "suite": updated["suite"],
                "case": name,
                "language": language,
                "tolerance": {**updated["tolerance"], **case.get("tolerance", {})},
                "speed": copy.deepcopy(case.get("speed", {})),
            }
            del data["languages"]
            speeds = updated["speed"].get(host, {}).get(language, {})
            for kind, column in MEASURES.items():
                if kind in kinds[name]:
                    _set_speed(data["speed"], host, speeds, column, name)
            ordered = [key for key in FIELDS if key in data]
            ordered += [key for key in data if key not in FIELDS]
            schema.write_json(path, {key: data[key] for key in ordered})
    return list(written.values())


def _set_speed(speed: Json, host: str, speeds: Json, column: str, name: str) -> None:
    """Give the file of a case the new amount of one measure, or drop it."""
    if name in speeds.get(column, {}):
        about = ("environment", "context", "recorded")
        old = {k: v for k, v in speed.get(host, {}).items() if k not in about}
        now = {key: speeds[key] for key in about if speeds.get(key)}
        speed[host] = {**now, **old, column: speeds[column][name]}
    else:
        speed[host].pop(column)
        if not any(measure in speed[host] for measure in MEASURES.values()):
            del speed[host]


def remove_new(folder: Path, languages: Iterable[str], case_filter: str) -> None:
    """Remove the new files of an earlier run for the cases that ran again.

    They are out of date. With ``case_filter``, those of the other cases stay.
    """
    for language in languages:
        root = folder / quote(language, safe=" ()+,=")
        for path in new_files(root):
            name = unquote(path.relative_to(root).as_posix().removesuffix(NEW))
            if case_filter in name:
                path.unlink()
