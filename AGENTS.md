# XBench engineering guidance

XBench checks the values and the speed of a C++ library and its bindings against a JSON
reference. `README.md` describes the behaviour.

- Harnesses (`src/xbench/harness/`) only call, time and write JSON. Every decision about
  tolerance, statistics or status is in `src/xbench/compare.py`, so all languages are judged alike.
- The four harnesses write the same JSON for the same value and time in the same way. Change
  them together, with `Testing/{Cxx,Java,CSharp}/HarnessValues.*` and `test_harness.py`.
- Raise `RESULT_SCHEMA`, `REFERENCE_SCHEMA` or `REPORT_SCHEMA` when the meaning of a file changes.
- Never overwrite a reference in a run: write the `.new.json` file and let the user accept it
  (`xbench accept`). `compare.py` records what changed in `Comparison.changed`: decide by that,
  never by `==`, for which `True` and `1` are equal.
- `diff.py` shows what a run changes, in a `.diff.json` file beside each new file. It judges
  nothing, and nothing reads it as a reference.
- A reference is one file, or a folder with a file per language and case (`folder.py`). Keep both
  judged by `compare.py`.
- Keep the package free of dependencies, and the harnesses to the standard library.
- `mypy-strict.ini` and the other lint files are managed by the shared lint policy.
- `Examples/Discounting/reference/discounting.json` holds measured speeds: update it from a run,
  never by hand.
- Tests are in `Testing/`, one subfolder per language. Before reporting, run the commands of
  the Development section of the README, and report anything skipped.
