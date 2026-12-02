"""Generate witnesses for a C file, then validate them with fm-weck."""

import argparse
import subprocess
import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "src" / "output"
DEFAULT_PROPERTY = PROJECT_ROOT / "unreach-call.prp"
DEFAULT_VERSION = "4.0-validation-violation"


def resolve_path(path):
    return Path(path).expanduser().resolve()


def run_pipeline(c_file, output_dir=DEFAULT_OUTPUT_DIR, prop=DEFAULT_PROPERTY, version=DEFAULT_VERSION):
    c_file = resolve_path(c_file)
    output_dir = resolve_path(output_dir)
    prop = resolve_path(prop)

    if not c_file.is_file():
        print(f"C source file does not exist: {c_file}", file=sys.stderr)
        return 2
    if not prop.is_file():
        print(f"Property file does not exist: {prop}", file=sys.stderr)
        return 2

    generator = PROJECT_ROOT / "src" / "Start.py"
    validator = PROJECT_ROOT / "test.py"

    print("=== Generate witnesses ===", flush=True)
    generated = subprocess.run(
        [sys.executable, str(generator), str(c_file), str(output_dir)],
        cwd=PROJECT_ROOT,
    )
    if generated.returncode != 0:
        print(f"Witness generation failed (exit code {generated.returncode}).", file=sys.stderr)
        return generated.returncode

    print("\n=== Validate witnesses with fm-weck ===", flush=True)
    validated = subprocess.run(
        [
            sys.executable,
            str(validator),
            str(c_file),
            "--witness-dir",
            str(output_dir),
            "--property",
            str(prop),
            "--version",
            version,
        ],
        cwd=PROJECT_ROOT,
    )
    if validated.returncode != 0:
        print(f"Witness validator failed (exit code {validated.returncode}).", file=sys.stderr)
    return validated.returncode


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Generate witnesses for a C file and validate them with fm-weck."
    )
    parser.add_argument("c_file", type=Path, help="C source file to analyze")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help=f"where to write witnesses (default: {DEFAULT_OUTPUT_DIR})",
    )
    parser.add_argument(
        "--property",
        dest="prop",
        type=Path,
        default=DEFAULT_PROPERTY,
        help=f"verification property file (default: {DEFAULT_PROPERTY})",
    )
    parser.add_argument(
        "--version",
        default=DEFAULT_VERSION,
        help="fm-weck tool version (default: %(default)s)",
    )
    args = parser.parse_args(argv)
    return run_pipeline(args.c_file, args.output_dir, args.prop, args.version)


if __name__ == "__main__":
    raise SystemExit(main())