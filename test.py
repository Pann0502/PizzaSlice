import os
import re
import subprocess
import sys
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path

from fm_weck import Config
from fm_weck.serve import run_guided

# --- Beállítások -------------------------------------------------------------
C_FILE = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("src/test/60_one_error_two_gated_paths.c")
WITNESS_DIR = Path("src/output")
WITNESS_GLOB = "witness_*.yml"
PROP = Path("unreach-call.prp")
VERSION = "4.0-validation-violation"
# ------------------------------------------------------------------------------

RESULT_RE = re.compile(r"Verification result:\s*(TRUE|FALSE|UNKNOWN)[^\n]*")
# Violation witness validálásnál a FALSE azt jelenti: a hiba reprodukálható,
# vagyis a witness megerősítést nyert.
MEANING = {"FALSE": "UNSAFE", "TRUE": "SAFE", "UNKNOWN": "UNKNOWN"}

tool_yml = Path(str(files("fm_weck.resources.fm_tools") / "cpachecker.yml"))
config = Config()


@contextmanager
def silence_fds():
    """stdout/stderr elnyelése fájlleíró szinten (a child processzekére is)."""
    sys.stdout.flush()
    sys.stderr.flush()
    devnull = os.open(os.devnull, os.O_WRONLY)
    saved = os.dup(1), os.dup(2)
    try:
        os.dup2(devnull, 1)
        os.dup2(devnull, 2)
        yield
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        os.dup2(saved[0], 1)
        os.dup2(saved[1], 2)
        for fd in (*saved, devnull):
            os.close(fd)


def fix_cmd(command) -> list[str]:
    """sudo elhagyása, és a .c / .prp útvonalakban a \\ cseréje /-re."""
    cmd = []
    for a in command:
        s = str(a)
        if s == "sudo":
            continue
        if s.endswith((".c", ".prp")):
            s = s.replace("\\", "/")
        cmd.append(s)
    return cmd


def validate(witness: Path) -> str:
    with silence_fds():
        result = run_guided(
            fm_tool=tool_yml,
            version=str(VERSION),
            configuration=config,
            prop=PROP,
            program_files=[C_FILE],
            witness=witness,
            additional_args=[],
        )
    p = subprocess.run(fix_cmd(result.command), capture_output=True, text=True)
    text = (p.stdout or "") + (p.stderr or "")
    m = RESULT_RE.search(text)
    if m:
        return f"{MEANING[m.group(1)]}  ({m.group(0).strip()})"
    err = next((l for l in text.splitlines() if "Error" in l or "SEVERE" in l), "")
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    cause = [l for l in lines if not l.startswith("at ")]
    return f"nincs verdikt (rc={p.returncode}): " + " | ".join(cause)[-600:]


witnesses = sorted(WITNESS_DIR.glob(WITNESS_GLOB))
if not witnesses:
    raise SystemExit(f"Nincs witness: {WITNESS_DIR}/{WITNESS_GLOB}")

print(f"C fájl: {C_FILE}")
rows = []
for i, witness in enumerate(witnesses, 1):
    print(f"[{i}/{len(witnesses)}] {witness.name} ...", flush=True)
    try:
        verdict = validate(witness)
    except Exception as e:
        verdict = f"kivétel: {type(e).__name__}: {e}"
    rows.append((witness.name, verdict))
    print(f"      -> {verdict}", flush=True)

print("\n=== Result ===")
for name, verdict in rows:
    print(f"{name:<16}{verdict}")