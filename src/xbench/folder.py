# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""A folder reference with separate regression and platform timing files.

A case has one regression file and separate CPU or GPU timing files per platform. A
``/`` in the case name makes a subfolder. In memory, each language has a reference in
the form that :mod:`xbench.compare` reads.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import quote

from xbench import compare as cmp, diff, schema
from xbench.compare import Check, Comparison, Run, Status
from xbench.diff import DIFF, NEW
from xbench.schema import Json, MEASURES, PREVIOUS, SchemaError

CASE_SCHEMA = 1
TIMING_KIND = "timing"
GPU_COLUMNS = {MEASURES["gpu_time"]}
# The order in a file; what else it holds comes last.
FIELDS = (
    *("schema", "suite", "case", "language", "tolerance"),
    *("compare", "independent", "source", "value", "recorded"),
)

References = dict[str, Json]  # language -> its reference


def is_folder(reference: Path) -> bool:
    return reference.is_dir() or reference.suffix != ".json"


def _parts(language: str, case: str) -> list[str]:
    """The path of a case; characters that a file system may refuse become %XX."""
    parts = [quote(part, safe=" ()+,=") for part in [language, *case.split("/")]]
    if any(part in ("", ".", "..") for part in parts):
        raise SchemaError(f"case {case!r} of {language!r} cannot name a file")
    for ending in (".new", ".diff"):  # not what a run writes for another case
        if parts[-1].endswith(ending):
            parts[-1] = parts[-1].removesuffix(ending) + "%2E" + ending[1:]
    return parts


def case_path(folder: Path, language: str, case: str, ending: str = ".json") -> Path:
    """The file of a case."""
    parts = _parts(language, case)
    return folder.joinpath(*parts[:-1], parts[-1] + ending)


def timing_path(
    folder: Path,
    language: str,
    case: str,
    platform: str,
    device: str,
    ending: str = ".json",
) -> Path:
    """The timing sidecar for a case and platform."""
    if device not in ("cpu", "gpu"):
        raise SchemaError(f"unknown timing device {device!r}")
    parts = _parts(language, case)
    leaf = f"{parts[-1]}_{device}_{quote(platform, safe=' ()+,=.-_')}{ending}"
    return folder.joinpath(*parts[:-1], leaf)


def _read_file(path: Path, data: Any | None = None) -> Json:
    try:
        data = schema.read_json(path) if data is None else data
        if not isinstance(data, dict) or data.get("schema") != CASE_SCHEMA:
            raise SchemaError(f"not an xbench case of schema {CASE_SCHEMA}")
        if "speed" in data:
            raise SchemaError("speed belongs in a platform timing file")
        wanted = {"suite", "case", "language", "tolerance", "value"}
        if missing := wanted - set(data):
            raise SchemaError(f"missing {', '.join(sorted(missing))}")
        for key in ("suite", "case", "language"):
            schema.check_text(data[key], key)
        schema.check_tolerance(data["tolerance"], "case", complete=True)
        schema.check_expected(data, "")
    except SchemaError as error:
        raise SchemaError(f"{path}: {error}") from error
    return data


def _read_timing(path: Path, data: Any, folder: Path, ending: str) -> Json:
    try:
        if not isinstance(data, dict) or data.get("schema") != CASE_SCHEMA:
            raise SchemaError(f"not an xbench timing file of schema {CASE_SCHEMA}")
        if data.get("kind") != TIMING_KIND:
            raise SchemaError(f"not an xbench timing file of schema {CASE_SCHEMA}")
        wanted = {
            "suite",
            "case",
            "language",
            "platform",
            "device",
            "environment",
            "timings",
        }
        if missing := wanted - set(data):
            raise SchemaError(f"missing {', '.join(sorted(missing))}")
        for key in (
            "suite",
            "case",
            "language",
            "platform",
            "device",
            "environment",
        ):
            schema.check_text(data[key], key)
        if data["device"] not in ("cpu", "gpu"):
            raise SchemaError("device must be cpu or gpu")
        schema.check_context(data.get("context", {}), "context")
        if "recorded" in data:
            schema.check_text(data["recorded"], "recorded")
        schema.check_object(data["timings"], "timings")
        if unknown := set(data["timings"]) - set(MEASURES.values()):
            raise SchemaError(f"unknown timing {', '.join(sorted(unknown))}")
        schema.check_previous(data.get(PREVIOUS, {}), PREVIOUS, by_case=False)
        device = data["device"]
        if any(
            (column in GPU_COLUMNS) != (device == "gpu")
            for column in [*data["timings"], *data.get(PREVIOUS, {})]
        ):
            raise SchemaError("CPU and GPU timings need separate files")
        for column, amount in data["timings"].items():
            positive = column.endswith("_ns")
            if not schema.is_finite(amount) or (
                amount <= 0 if positive else amount < 0
            ):
                comparison = "> 0" if positive else ">= 0"
                raise SchemaError(
                    f"timings.{column} must be a finite number {comparison}"
                )
        expected = timing_path(
            folder,
            data["language"],
            data["case"],
            data["platform"],
            device,
            ending,
        )
        if path != expected:
            raise SchemaError(
                f"holds timing for {data['case']!r} on {data['platform']!r}, "
                "not its own"
            )
    except SchemaError as error:
        raise SchemaError(f"{path}: {error}") from error
    return data


def reference_files(folder: Path) -> set[Path]:
    """The files of a folder that hold the reference: not what a run writes."""
    return {p for p in folder.rglob("*.json") if not p.name.endswith((NEW, DIFF))}


def new_files(folder: Path) -> list[Path]:
    return sorted(folder.rglob(f"*{NEW}"))


def accepted_path(new: Path) -> Path:
    """The file that a new file replaces when it is accepted."""
    return new.with_name(new.name.removesuffix(NEW) + ".json")


def read(
    folder: Path, new: Iterable[Path] = (), files: dict[Path, Json] | None = None
) -> References:
    """The reference of each language, as if the files ``new`` were accepted.

    ``files``, when given, receives what each file holds.
    """
    paths = reference_files(folder)
    new = set(new)
    paths -= {accepted_path(p) for p in new}
    paths |= new
    references: References = {}
    # What the speeds of a language were measured with may differ between its files.
    origins: dict[tuple[str, str], dict[str, set[str]]] = {}
    suites: set[str] = set()
    for path in sorted(paths):
        try:
            raw = schema.read_json(path)
        except SchemaError as error:
            raise SchemaError(f"{path}: {error}") from error
        ending = NEW if path.name.endswith(NEW) else ".json"
        if isinstance(raw, dict) and raw.get("kind") == TIMING_KIND:
            data = _read_timing(path, raw, folder, ending)
            name, language = data["case"], data["language"]
            device = data["device"]
            place = timing_path(
                folder, language, name, data["platform"], device, ending
            )
        else:
            data = _read_file(path, raw)
            name, language = data["case"], data["language"]
            place = case_path(folder, language, name, ending)
        if path != place:
            raise SchemaError(f"{path}: holds case or timing for {name!r}, not its own")
        if files is not None:
            files[path] = data
        suites.add(data["suite"])
        reference = references.setdefault(language, schema.new_reference(data["suite"]))
        if data.get("kind") != TIMING_KIND:
            reference["cases"][name] = {**data, "languages": [language]}
            continue
        host = data["platform"]
        measured = data["timings"]
        speeds = reference["speed"].setdefault(host, {}).setdefault(language, {})
        for column, amount in measured.items():
            speeds.setdefault(column, {})[name] = amount
        for column, amount in data.get(PREVIOUS, {}).items():
            speeds.setdefault(PREVIOUS, {}).setdefault(column, {})[name] = amount
        if measured:
            texts = {"": data["environment"], **data.get("context", {})}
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
        merged.kept |= comparison.kept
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
) -> dict[Path, Json]:
    """Write new regression and timing files for cases that changed.

    Returns what each one holds.
    """
    written: dict[str, Path] = {}
    documents: dict[Path, Json] = {}
    for result in results:
        language = result["language"]
        updated = comparison.updated[language]
        kinds: dict[str, set[str]] = {}
        for who, name, kind in comparison.changed:
            if who == language:
                kinds.setdefault(name, set()).add(kind)
        for name, case in updated["cases"].items():
            changed = kinds.get(name, set())
            if "value" in changed:
                path = case_path(folder, language, name, NEW)
                _record_path(written, path)
                data: Json = {
                    **case,
                    "schema": CASE_SCHEMA,
                    "suite": updated["suite"],
                    "case": name,
                    "language": language,
                    "tolerance": {
                        **updated["tolerance"],
                        **case.get("tolerance", {}),
                    },
                }
                data.pop("languages", None)
                data.pop("speed", None)
                ordered = [key for key in FIELDS if key in data]
                ordered += [key for key in data if key not in FIELDS]
                documents[path] = {key: data[key] for key in ordered}

            timing_kinds = changed - {"value"}
            if not timing_kinds:
                continue
            speeds = updated["speed"].get(host, {}).get(language, {})
            for device in ("cpu", "gpu"):
                columns = (
                    GPU_COLUMNS
                    if device == "gpu"
                    else set(MEASURES.values()) - GPU_COLUMNS
                )
                measures = {
                    kind for kind, column in MEASURES.items() if column in columns
                }
                if not timing_kinds & measures:
                    continue
                path = timing_path(folder, language, name, host, device, NEW)
                _record_path(written, path)
                data = {
                    "kind": TIMING_KIND,
                    "schema": CASE_SCHEMA,
                    "suite": updated["suite"],
                    "case": name,
                    "language": language,
                    "platform": host,
                    "device": device,
                    "environment": speeds.get("environment") or result["environment"],
                    "timings": {
                        column: amounts[name]
                        for column in columns
                        if name in (amounts := speeds.get(column, {}))
                    },
                }
                before = speeds.get(PREVIOUS, {})
                if kept := {
                    column: amounts[name]
                    for column in columns
                    if name in (amounts := before.get(column, {}))
                }:
                    data[PREVIOUS] = kept
                if speeds.get("context") or result.get("context"):
                    data["context"] = speeds.get("context", result.get("context", {}))
                if speeds.get("recorded"):
                    data["recorded"] = speeds["recorded"]
                documents[path] = data
    for path, data in documents.items():
        schema.write_json(path, data)
    return documents


def write_diffs(
    folder: Path,
    output: Path,
    files: Mapping[Path, Json],
    new: Mapping[Path, Json],
    comparison: Comparison,
    results: Iterable[Json],
) -> list[Path]:
    """Show in a file what each file of ``new``, in ``output``, changes in ``folder``.

    ``files`` and ``new`` say what the files hold: see :func:`read`, :func:`write_new`.
    A value that no new file replaces, because it has a source or is a bound, has such a
    file too when it is outside tolerance. A new case has none: it changes nothing.
    """
    checks: dict[tuple[str, str], list[Check]] = {}
    for check in comparison.checks:
        checks.setdefault((check.language, check.case), []).append(check)
    written: list[Path] = []

    def write(path: Path, place: Path, data: Json, new_name: str | None) -> None:
        old = files[place]
        if not (changes := list(diff.changes(old, data))):
            return
        timings = data.get("timings", {}) | old.get("timings", {})
        kinds = {kind for kind, column in MEASURES.items() if column in timings}
        about = ("suite", "case", "language", "platform", "device")
        judged = checks.get((data["language"], data["case"]), [])
        document = {
            "kind": diff.DIFF_KIND,
            "schema": diff.DIFF_SCHEMA,
            **{key: data[key] for key in about if key in data},
            "reference": place.name,
            **({"new": new_name} if new_name else {}),
            "outside_tolerance": diff.outside(
                c for c in judged if c.kind in (kinds or {"value"})
            ),
            "changes": changes,
        }
        schema.write_json(path, document)
        written.append(path)

    for path, data in new.items():
        place = accepted_path(folder / path.relative_to(output))
        if place in files:
            write(diff.diff_path(path), place, data, path.name)
    for (language, name), value in cmp.refused(comparison, results).items():
        place = case_path(folder, language, name)
        data = {**files[place], "value": value}
        write(case_path(output, language, name, DIFF), place, data, None)
    return written


def _record_path(written: dict[str, Path], path: Path) -> None:
    if written.setdefault(str(path).casefold(), path) != path:
        raise SchemaError(f"{path}: another case differs only in upper case")


def remove_new(folder: Path, languages: Iterable[str], case_filter: str) -> None:
    """Remove what an earlier run wrote for the cases that ran again.

    They are out of date. With ``case_filter``, those of the other cases stay.
    """
    for language in languages:
        root = folder / quote(language, safe=" ()+,=")
        for path in [*new_files(root), *sorted(root.rglob(f"*{DIFF}"))]:
            try:
                data = schema.read_json(path)
            except SchemaError as error:
                raise SchemaError(f"{path}: {error}") from error
            kinds = (TIMING_KIND, diff.DIFF_KIND)
            if isinstance(data, dict) and data.get("kind") in kinds:
                name = data.get("case", "")
            else:
                name = path.relative_to(root).as_posix().removesuffix(NEW)
            if case_filter in name:
                path.unlink()
