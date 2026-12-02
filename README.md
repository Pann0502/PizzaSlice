# PizzaSlice

PizzaSlice is a prototype C-program analysis pipeline. It parses a C source
file, searches the syntax tree for paths that reach `reach_error()`, writes a
YAML violation witness for each path it finds, and asks `fm-weck` to validate
those witnesses against the source program and a property file.

This is a partial, syntax-tree-based analyzer—not a complete C interpreter or a
sound proof of program safety. Read [Current analysis limits](#current-analysis-limits)
before interpreting its results.

## Quick start

Install the Python dependencies:

```powershell
python -m pip install -r requirements.txt
```

The validator also needs `fm-weck`'s configured verification backend. The
current validator configuration uses the CPAchecker tool resource provided by
`fm-weck`; ensure the selected backend and its runtime are available.

Run the end-to-end pipeline on a C file:

```powershell
python run_pipeline.py src\test\80_loop_then_gated_error.c
```

By default, generated files are written to `src\output`. To choose another
output directory, property, or `fm-weck` version:

```powershell
python run_pipeline.py path\to\program.c --output-dir path\to\witnesses
python run_pipeline.py path\to\program.c --property path\to\property.prp --version 4.0-validation-violation
```

The property defaults to `unreach-call.prp`, which checks that `reach_error()`
is never called. The command-line entry point is `run_pipeline.py`; use
`python run_pipeline.py --help` for the available options.

## Pipeline overview

The main data flow is:

1. `run_pipeline.py` validates the input paths and starts witness generation.
2. `src/Start.py` clears prior witness outputs, parses the C source, and
   prepares the AST visitor.
3. `src/c_parser/visitor.py` traverses functions and control-flow nodes. Each
   path that reaches `reach_error()` becomes a segment list.
4. `src/witness_generator/` turns those paths into YAML violation witnesses
   with source locations, metadata, and a hash of the input file.
5. `test.py` runs the generated witnesses through `fm-weck` and prints the
   per-witness and overall results.

The generator writes `witness_0.yml`, `witness_1.yml`, and so on, plus a
`summary.md` describing the generated files. Before generating, it removes
existing `summary.md` and `witness_*.yml` files from the selected output
directory; unrelated files in that directory are left alone.

### Result interpretation

- No generated witnesses: the validator reports `UNKNOWN` because there is
  nothing to validate.
- A witness result of `FALSE` from the backend is displayed as `UNSAFE` (the
  violation was reproduced); `TRUE` is displayed as `SAFE`; `UNKNOWN` remains
  `UNKNOWN` for that witness.
- For a non-empty witness set, the overall result is `UNSAFE` if any witness is
  confirmed unsafe; otherwise it is `UNKNOWN`. A `SAFE` result for an individual
  violation candidate means only that this candidate did not reproduce the
  error. It does not prove the whole program safe, particularly with the
  analyzer's loop and data-flow limitations.
- A non-zero exit from `run_pipeline.py` indicates that witness generation or
  the validator script exited unsuccessfully. Backend verdicts—including a
  validation with no parsed verdict—are normally printed in the output and do
  not necessarily change the process exit code.

## Code map

| Path | Purpose |
| --- | --- |
| `run_pipeline.py` | End-to-end command-line entry point; runs generation, then validation. |
| `src/Start.py` | Loads and parses the input, coordinates traversal, and writes witness YAML and the generation summary. |
| `src/c_parser/cParser.py` | Prepares C text and parses it into a `pycparser` AST. |
| `src/c_parser/visitor.py` | Finds target calls, explores supported branches, and inlines eligible helper functions. |
| `src/witness_generator/` | Models locations, waypoints, segments, and serializes violation-witness YAML. |
| `test.py` | Validates each `witness_*.yml` with `fm-weck` and summarizes results. |
| `unreach-call.prp` | Default reachability property used by the pipeline and validator. |
| `tests/` | Python tests for the pipeline, validator, control-flow summaries, and corpus generation/verdicts. |
| `src/test/` | Numbered C examples, expected-witness listings, and whole-program verdict expectations used as fixtures. |
| `notes/results/` | Saved experiment outputs, reports, and example witnesses. |
| `lint/` | Bundled WitnessLint project, schemas, and examples; it is separate from the YAML generation/`fm-weck` pipeline. See `lint/README.md`. |
| `completeness_star.c`, `test_locks_14-2.c`, `src/easycode.c`, `src/file.c` | Additional standalone C examples and experiments. |
| `requirements.txt` | Python package requirements for the repository. |

### Witness representation

The generator emits YAML entries of type `violation_sequence`. Each entry
contains metadata (including the input file hash and property) and ordered
segments. A segment contains one or more waypoints, such as a branch marker, a
function-entry marker, or the final `reach_error()` target. The structures are
implemented by `Waypoint`, `Segment`, `SegmentList`, and `Location` in
`src/witness_generator/`.

## Current analysis limits

- `for`, `while`, and `do-while` loop bodies are summarized once to find
  syntactic `reach_error()` targets, including in eligible helper functions.
  Generated candidates include a generic `true` loop marker and discovered
  branch/call waypoints; loop conditions, initialization, increments, and
  repeated iterations are not modeled. Analysis after the loop continues on the
  original path. This can produce infeasible candidates or miss errors that
  require a specific number of iterations, so rely on `fm-weck` validation.
- `if` statements with unknown conditions split into generic `true` and `false`
  branch waypoints; the source condition itself is not encoded as a constraint.
  Known integer conditions and simple path-local assignments can prune
  impossible branches. When both outcomes of an `if` reach the same target,
  their redundant branch waypoint is removed to avoid duplicate witnesses.
- Simple assignments and declaration initializers are not emitted as
  assumption waypoints. Constant propagation is limited to expressions the
  visitor can evaluate from known integer values; general symbolic data flow is
  not modeled.
- Known, non-recursive functions can be inlined at call sites. Recursive
  functions are summarized by inspecting one call-graph cycle, not unrolled to
  a specific depth; this can miss behavior that depends on deeper recursion or
  exact return/termination properties.
- `switch` statements support direct `case`/`default` labels, including
  fallthrough between cases. More complex or nested switch control flow may not
  be represented faithfully.
- `pycparser` must be able to parse the input text. The parser strips comments
  and GCC-style `__attribute__` annotations, but does not run a C preprocessor.

Treat generated witnesses and verdicts as prototype output, especially for
programs that depend on loops, data constraints, recursion, or unsupported C
control flow.

## Tests

Run the complete Python unit-test suite from the repository root:

```powershell
python -m unittest discover -s tests -v
```

Run focused verdict, control-flow summary, or loop-analysis tests:

```powershell
python -m unittest discover -s tests -p test_validator.py -v
python -m unittest discover -s tests -p test_control_flow_summaries.py -v
python -m unittest discover -s tests -p test_loop_abstraction.py -v
```

Run the corpus test by itself to analyze every `src\test\*.c` file:

```powershell
python -m unittest discover -s tests -p test_corpus.py -v
```

The corpus test checks that every C fixture has a same-stem `.witnesses.txt`
file, then runs `src\Start.py` in an isolated temporary output directory and
compares generated witness counts to each file's `count:` entry. It also checks
the whole-program `unreach-call` verdict for every fixture against
`src\test\verdicts.json`, using CPAchecker 4.0 through `fm-weck`; the corpus
verdict check therefore requires the configured `fm-weck` runtime and Docker.
The test prints flushed progress to stderr as it starts and finishes witness
generation and full-program verification for each fixture, so the current case
and result remain visible during this long run.
The symbolic `W1`, `W2`, etc. path descriptions are not compared
waypoint-by-waypoint. This whole-program oracle is distinct from the pipeline's
candidate-witness summary: a `SAFE` candidate does not prove program safety, so
the pipeline still reports `UNKNOWN` unless a witness confirms `UNSAFE`. The
other unit tests cover pipeline stage ordering and failure handling, verdict
aggregation, control-flow summaries, and loop behavior; external process
execution in those tests is mocked.

## Running components directly

To generate witnesses without invoking the validator:

```powershell
python src\Start.py path\to\program.c path\to\witnesses
```

To validate an existing witness directory:

```powershell
python test.py path\to\program.c --witness-dir path\to\witnesses
```

Both scripts accept `--help`. When `src/Start.py` is run without an output
directory, it writes to a relative `output` directory in the current working
directory; the pipeline instead passes its configured output directory.