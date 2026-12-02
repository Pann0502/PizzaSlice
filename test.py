import argparse
import re
import subprocess
import sys
from importlib.resources import files
from pathlib import Path

from fm_weck import Config
from fm_weck.serve import run_guided

# --- Configuration -----------------------------------------------------------
PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_C_FILE = PROJECT_ROOT / "src" / "test" / "80_loop_then_gated_error.c"
DEFAULT_WITNESS_DIR = PROJECT_ROOT / "src" / "output"
WITNESS_GLOB = "witness_*.yml"
DEFAULT_PROP = PROJECT_ROOT / "unreach-call.prp"
VERSION = "4.0-validation-violation"
# ------------------------------------------------------------------------------

RESULT_RE = re.compile(r"Verification result:\s*(TRUE|FALSE|UNKNOWN)[^\n]*")
# For a violation witness, FALSE means the error was reproduced and the witness
# was confirmed.
MEANING = {"FALSE": "UNSAFE", "TRUE": "SAFE", "UNKNOWN": "UNKNOWN"}

tool_yml = Path(str(files("fm_weck.resources.fm_tools") / "cpachecker.yml"))
config = Config()


def fix_cmd(command) -> list[str]:
    """Normalize the generated command for direct execution on Windows."""
    cmd = []
    for argument in command:
        value = str(argument)
        if value == "sudo":
            continue
        if value.endswith((".c", ".prp")):
            value = value.replace("\\", "/")
        cmd.append(value)
    return cmd


def validate(witness: Path, c_file: Path, prop: Path, version: str) -> str:
    was_dry_run = config.is_dry_run()
    config.set_dry_run(True)
    try:
        result = run_guided(
            fm_tool=tool_yml,
            version=version,
            configuration=config,
            prop=prop,
            program_files=[c_file],
            witness=witness,
            additional_args=[],
            print_tool_output_to_console=False,
        )
    finally:
        config.set_dry_run(was_dry_run)

    if result.command:
        process = subprocess.run(
            fix_cmd(result.command),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        text = (process.stdout or "") + (process.stderr or "")
        return_code = process.returncode
    else:
        text = result.raw_output or ""
        return_code = result.exit_code

    m = RESULT_RE.search(text)
    if m:
        return f"{MEANING[m.group(1)]}  ({m.group(0).strip()})"
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    cause = [l for l in lines if not l.startswith("at ")]
    return f"No verdict (rc={return_code}): " + " | ".join(cause)[-600:]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate generated violation witnesses with fm-weck.")
    parser.add_argument("c_file", nargs="?", type=Path, default=DEFAULT_C_FILE, help="C source file to verify")
    parser.add_argument("--witness-dir", type=Path, default=DEFAULT_WITNESS_DIR, help="directory containing witness_*.yml")
    parser.add_argument("--property", dest="prop", type=Path, default=DEFAULT_PROP, help="verification property file")
    parser.add_argument("--version", default=VERSION, help="fm-weck tool version")
    args = parser.parse_args(argv)

    c_file = args.c_file.expanduser().resolve()
    witness_dir = args.witness_dir.expanduser().resolve()
    prop = args.prop.expanduser().resolve()
    if not c_file.is_file():
        parser.error(f"C source file does not exist: {c_file}")
    if not prop.is_file():
        parser.error(f"Property file does not exist: {prop}")

    witnesses = sorted(witness_dir.glob(WITNESS_GLOB))
    if not witnesses:
        print(f"No witnesses found in {witness_dir}; nothing to validate.")
        print("Overall verdict: UNKNOWN (no witnesses found).")
        return 0

    print(f"C source: {c_file}")
    rows = []
    for i, witness in enumerate(witnesses, 1):
        print(f"[{i}/{len(witnesses)}] {witness.name} ...", flush=True)
        try:
            verdict = validate(witness, c_file, prop, args.version)
        except Exception as e:
            verdict = f"Exception: {type(e).__name__}: {e}"
        rows.append((witness.name, verdict))
        print(f"      -> {verdict}", flush=True)

    print("\n=== Results ===")
    for name, verdict in rows:
        print(f"{name:<16}{verdict}")

    overall_verdict = "UNSAFE" if any(verdict.startswith("UNSAFE") for _, verdict in rows) else "UNKNOWN"
    print(f"\nOverall verdict: {overall_verdict}")
    if overall_verdict == "UNKNOWN":
        print("No witness was confirmed UNSAFE; this does not prove the program safe.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())