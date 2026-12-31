# XBench

Checks the **values** and the **speed** of a C++ library and of its language bindings
against a JSON reference, in one file or in one per case and language. Within tolerance, the
run is green. Otherwise it lists every difference and writes the new values as JSON, ready to
accept.

It works with C++, the C ABI, Python, Java, C# and Excel add-ins, and fits libraries
bound with [XBind](https://github.com/KhwarizmiAnalytix/XBind).

```text
PASS  annuity_30y       cpp     value  equal to the reference
PASS  annuity_30y       cpp     speed  58.76 ns ±0.4%, reference 58.84 ns, -0.1%
FAIL  annuity_30y       python  value  outside tolerance
        value: reference 19.48577972544781, got 19.48577972644781, difference 1e-09, relative 5.13e-11 (tolerance 1e-15 absolute, 1e-12 relative)
FAIL: 1 value(s) and 0 speed(s) differ, of 34 checks
New values: reference/discounting.new.json
```

## How it works

Each language has a small benchmark program that uses the harness of that language. The
harness calls each case once for its value, times it, and writes both as JSON.
`xbench run` starts the programs and compares what they wrote with the reference. Only
`xbench` decides what is within tolerance, so every language is judged alike.

## Quick start

XBench needs Python 3.10+, and has no other dependency.

```bash
python -m pip install .
```

Write the cases once per language, with the same names. Do the set-up outside the case.

```cpp
#include <xbench/xbench.h>

int main()
{
    xbench::runner bench("curves", "cpp");
    bench.run("df_5y", [&] { return curve.df(xbench::opaque(date)); });
    bench.write();
}
```

```python
import xbench

bench = xbench.Runner("curves")
bench.run("df_5y", lambda: curve.df(date))
bench.write()
```

Java has `xbench.Runner` and C# has `XBench.Runner`, with the same three calls. A case may
return a number, a boolean, text, a list, or named values. In C++, pass constant inputs
through `xbench::opaque`, or the compiler may compute the result at build time.

Run them:

```bash
xbench run --reference reference/curves.json --runner cpp=build/curves_benchmark --runner "python=python curves_benchmark.py"
```

The first run has no reference, so it fails and writes `reference/curves.new.json`. Review
that file, then put it in place with `xbench accept reference/curves.json`. Do the same after an
intended change.

### Compare a result with a reference

Every run shows how far each result is from the reference, also when it passes. To see the
differences again without running anything:

```bash
xbench compare reference/curves.json                # with reference/curves.new.json
xbench compare reference/curves.json report.json    # with a run saved by --export-json
xbench compare reference/curves.json older.json     # with another reference file
```

The first one shows what you are about to accept. The tolerances are those of the first file,
the report and the exit status are those of `xbench run`, and nothing is written. Speeds are
compared for the machine that the result comes from; choose another with `--host`. A reference
file has one value for all languages, so its value lines say `all`.

### The chart of what failed

When a speed, or another measure, is outside tolerance, the report of `run` and `compare` also
draws it: a bar for each, the run divided by the reference, with `|` at the reference. The
20 farthest from it are drawn and the others counted. Values are not drawn.

### Run some of the cases

`--filter df` runs only the cases whose name contains `df`, in every language. The others are
not reported as lost, and what an earlier run wrote for them in `.new.json` files stays.
Through ctest, set the variable instead:

```bash
XBENCH_FILTER=df ctest -L benchmark -V
```

Java and C# may compile a case differently when it runs alone, so accept new speeds from a
full run.

### See what a binding costs

With several languages, the report ends with their times relative to the first runner:

```text
time / cpp            capi    python      java    csharp     excel
annuity_30y          1.02x     1.76x     1.40x     1.79x    29.59x
discount_factor      1.58x    21.89x    10.65x    21.93x   754.26x
discount_factors         -     6.62x     6.52x     7.67x   221.83x
```

This table is information only: it never fails a run.

### Use the results in another tool

`xbench run --export-json report.json` also writes the outcome: every check with its status, the
notes, the results of each language, and a `benchmarks` list with the `name`, `cpu_time` and `time_unit` fields of Google Benchmark. It
has no `real_time`, because XBench measures only CPU time. A run that ends with status 2 writes
no such file. Neither `--export-json` nor `--output` may name the reference or a file inside a
reference folder.

### Chart several runs

`xbench chart` draws the speed of saved runs relative to the first one: for each, the median
over the cases of its CPU time divided by that of the baseline. Lower is faster. Save a report
of each version on the same machine, then name the baseline first:

```bash
xbench run --reference reference/curves --runner cpp=build/bench --export-json v1.json
xbench chart v1=v1.json v2=v2.json --group overnight=ESTR,SOFR --group swaps=swap --svg speed.svg
```

A `--group` takes the cases whose name contains one of its texts, and a case goes to the first
group that takes it. There are at most four. Without one, all cases make one group. Only cases
that every report has are counted, and the others are reported. The chart is printed, and
`--svg` also writes it as an image with a tooltip on each bar. It judges nothing: the exit
status is 0, or 2 when a file cannot be used.

## Use it from CMake

```cmake
find_package(XBench REQUIRED)   # -DXBench_DIR="$(xbench cmake-dir)"
target_link_libraries(CurvesBenchmark PRIVATE Curves XBench::XBench)

xbench_add_suite(curves
  REFERENCE reference/curves.json
  CPP       CurvesBenchmark
  BINDINGS  Curves                       # the target given to xbind_add_bindings()
  PYTHON    benchmarks/curves_benchmark.py
  JAVA      benchmarks/CurvesBenchmark.java
  CSHARP    benchmarks/CurvesBenchmark.cs
  EXCEL     benchmarks/curves_excel.py)
```

This compiles the Java and C# programs and adds the test `curves.xbench`. A language that the
build does not bind is left out. Run it with `ctest -L benchmark --output-on-failure`, or `-V`
to see the timings of a green run too.

[Examples/Discounting](Examples/Discounting) does this for all six:

```bash
cmake -S Examples/Discounting -B build/example -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DXBench_DIR="$(xbench cmake-dir)" -DXBind_DIR="$(xbind cmake-dir)" \
  "-DDISCOUNTING_LANGUAGES=capi;python;java;csharp;excel"
cmake --build build/example
ctest --test-dir build/example -L benchmark -V
```

Leave out `XBind_DIR` and `DISCOUNTING_LANGUAGES` to run C++ alone.

## The reference file

```json
{
  "schema": 1,
  "suite": "curves",
  "tolerance": {"absolute": 1e-15, "relative": 1e-12, "speed": 0.1},
  "cases": {
    "df_5y": {
      "languages": ["cpp", "python"],
      "value": 0.8607079764250578,
      "tolerance": {"relative": 1e-10}
    }
  },
  "speed": {
    "Apple M4 Pro, Darwin arm64": {
      "cpp": {"environment": "clang 23.1.7", "cpu_time_ns": {"df_5y": 2.19753}}
    }
  }
}
```

- **Values are shared** by every language and machine. A number passes when
  `|got - reference| <= max(absolute, relative * |reference|)`. Two integers, text and
  booleans must be equal.
- **Speeds are kept per machine and language**, because they mean nothing elsewhere. On a
  machine without speeds, such as a CI runner, they are shown as `NEW` and do not fail.
- **Set `tolerance` by hand**, for the suite or for one case. The defaults for values suit
  well-conditioned closed formulas; loosen a case for an iterative or ill-conditioned one.
- **Speed passes within 10% by default.** Unchanged Java, C# and mock Excel code moved by 5 to
  9% between runs on a busy Apple M4 Pro laptop. For a C++ case on a quiet machine, set
  `"speed": 0.05`. Run your suite a few times before you choose.
- `languages` records who runs a case, so that a binding that loses one fails.
- **`NaN` and infinities are text**, `"NaN"` and `"Infinity"`, as the harnesses write them. A
  file with a number that is not finite, or a speed that is not above zero, is refused.

### One file per case and language

Name a folder instead of a `.json` file, `--reference reference/curves`, and each case of each
language has a regression file of its own, `reference/curves/cpp/df_5y.json`:

```json
{
  "schema": 1,
  "suite": "curves",
  "case": "df_5y",
  "language": "cpp",
  "tolerance": {"absolute": 1e-15, "relative": 1e-12, "speed": 0.1},
  "value": 0.8607079764250578
}
```

A `/` in the name of a case makes a subfolder. Each language is compared with its own value. A run
writes `df_5y.new.json` beside each regression file whose value differs. Platform timings live in
separate files, for example `df_5y_cpu_Apple M4 Pro, Darwin arm64.json`:

```json
{
  "kind": "timing",
  "schema": 1,
  "suite": "curves",
  "case": "df_5y",
  "language": "cpp",
  "platform": "Apple M4 Pro, Darwin arm64",
  "device": "cpu",
  "environment": "clang 23.1.7",
  "timings": {"cpu_time_ns": 2.19753}
}
```

GPU measurements use a corresponding `_gpu_<platform>.json` file. Timing changes write
`<case>_cpu_<platform>.new.json` or `<case>_gpu_<platform>.new.json`, independently of regression
files. When a case is gone on purpose, delete its files. `xbench compare` and `REFERENCE` in CMake
take the folder too.

### See what differs

A run also writes a `.diff.json` file beside each new file, `df_5y.diff.json` beside
`df_5y.new.json`, with only what the new file changes:

```json
{
  "kind": "diff",
  "schema": 1,
  "suite": "curves",
  "case": "df_5y",
  "language": "cpp",
  "platform": "Apple M4 Pro, Darwin arm64",
  "device": "cpu",
  "reference": "df_5y_cpu_Apple M4 Pro, Darwin arm64.json",
  "new": "df_5y_cpu_Apple M4 Pro, Darwin arm64.new.json",
  "outside_tolerance": ["speed: slower: 3 ns ±0.4%, reference 2 ns, +50.0% (tolerance 10%)"],
  "changes": [
    {
      "path": "timings.cpu_time_ns",
      "reference": 2.0,
      "new": 3.0,
      "difference": 1.0,
      "relative": 0.5
    }
  ]
}
```

- `changes` lists every place that differs, also within tolerance: `value[3].date` is a place in a
  value. A place that only one file has lacks `reference` or `new`.
- `outside_tolerance` says what made the case differ, as the report does. For a single reference
  file, it has the texts of each case under its name.
- A new case has no such file. A value that has a `source` or is a bound has one without `new`,
  because a run never replaces it.
- The next run of the case, or `xbench accept`, removes it. Ignore `*.new.json` and `*.diff.json`
  in git.

### Accept new values

```bash
xbench compare reference/curves             # what is about to change
xbench accept reference/curves --dry-run    # check and list the new files
xbench accept reference/curves              # put every .new.json file in place
```

`xbench accept` does the same for a single file. For a folder, `--filter python/` accepts only
the files whose path contains that text.

It checks every file first: one that cannot be read, or that belongs to another suite, case or
language, ends it with status 2 and nothing changes. If a file cannot be moved, those already
moved go back. It warns when a reference changed after the run that wrote its new file, and when
a single file drops cases.

## A degraded speed keeps the old one

When you accept a speed that is slower, or a count that is bigger, than the reference by more
than the tolerance, the old figure stays beside the new one, as `previous`:

```json
"timings": {"cpu_time_ns": 3.0},
"previous": {"cpu_time_ns": 2.0}
```

In a single reference file, `previous` is inside the speeds of a language, by case. Every later
run is judged against both:

| The run is | Status |
| --- | --- |
| Worse than the accepted figure | `FAIL` |
| Within it, but still worse than `previous` | `WARN`: the run passes |
| Back within `previous` | As usual |

Degrading again keeps the first `previous`, so that small losses do not add up unseen. A new
file drops `previous` once the figure it records is back within it.

## What counts as a difference

| Result | Exit status |
| --- | --- |
| Everything within tolerance, or only `NEW` and `WARN` entries | 0 |
| A value or a speed outside tolerance, a case without a reference value, or a lost case | 1 |
| A program that fails, or a file that cannot be read | 2, and no new file |

A speed fails in both directions: accept a faster one, or later slowdowns go unnoticed.
The new file changes only what differs. When two languages return different new values, it
takes the first runner's (put `cpp` first) and the report names the others.

## How speed is measured

Each case runs for at least 100 ms per repetition, after a warm-up, and the median CPU time of
five repetitions counts. When a speed is new or outside tolerance, the program runs twice more
and the median of the three processes counts, because one process can be off by several percent
for its whole life. The `±` after a time is the median distance of the samples to their median.
When it exceeds the speed tolerance, a note calls the speed unreliable: quiet the machine or
raise `--min-time-ms` before you trust it.

Change the measurement with `--min-time-ms`, `--repetitions` and `--retries`, or skip speed with
`--values-only`.

Limits:

- Build in Release. The C++ harness marks a build without `NDEBUG`, and its speed is ignored.
- CPU time adds up the threads of a C++, Python or C# program, and covers only the calling
  thread in Java. It is not the latency of parallel code.
- Windows counts CPU time in steps of about 16 ms: use `--min-time-ms 500` there.
- The Excel speed includes XBind's mock host. Compare it only with itself.

## Development

```bash
python -m pip install -e ".[dev]"
python -m pytest
python -m mypy --config-file mypy-strict.ini src Testing/Python
ruff check src Testing Examples && ruff format --check src Testing Examples
```

Tests that need a missing C++ compiler, CMake, Ninja, JDK (`JAVA_HOME`) or .NET SDK are
skipped. `XBENCH_NO_SKIP=1` turns those skips into failures, as in CI.

## License

<!-- license:begin (managed by lint-tool license) -->
Dual licensed:

- **Free for noncommercial use**, including research, study and academic work, under [PolyForm-Noncommercial-1.0.0](LICENSE).
- **Commercial use requires a commercial licence** from XSigma: <licensing@xsigma.co.uk>.

Third-party material keeps its own licence.
<!-- license:end -->
