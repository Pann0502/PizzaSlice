import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CORPUS_DIR = PROJECT_ROOT / "src" / "test"
GENERATOR = PROJECT_ROOT / "src" / "Start.py"
EXPECTED_COUNT = re.compile(r"(?m)^count:\s*(\d+)\s*$")
EXPECTED_WITNESS = re.compile(r"(?m)^W\d+:\s*.+$")
VERIFICATION_RESULT = re.compile(r"Verification result:\s*(TRUE|FALSE|UNKNOWN)")
VERDICT_MANIFEST = CORPUS_DIR / "verdicts.json"


def report_progress(message):
    print(f"[corpus] {message}", file=sys.stderr, flush=True)


class CorpusTests(unittest.TestCase):
    def test_each_corpus_file_generates_the_expected_number_of_witnesses(self):
        c_files = sorted(CORPUS_DIR.glob("*.c"))
        expectation_files = sorted(CORPUS_DIR.glob("*.witnesses.txt"))
        c_stems = {path.stem for path in c_files}
        expectation_stems = {
            path.name[: -len(".witnesses.txt")] for path in expectation_files
        }

        self.assertTrue(c_files, f"No C corpus files found in {CORPUS_DIR}")
        self.assertEqual(
            c_stems,
            expectation_stems,
            "Every src/test C file must have exactly one same-stem .witnesses.txt file",
        )

        report_progress(f"Checking witness generation for {len(c_files)} C fixtures.")
        with tempfile.TemporaryDirectory(prefix=".corpus-test-", dir=PROJECT_ROOT) as temp_dir:
            temp_root = Path(temp_dir)
            for index, c_file in enumerate(c_files, start=1):
                with self.subTest(case=c_file.name):
                    expectation_file = c_file.with_name(f"{c_file.stem}.witnesses.txt")
                    expectation = expectation_file.read_text(encoding="utf-8-sig")
                    count_match = EXPECTED_COUNT.search(expectation)
                    self.assertIsNotNone(
                        count_match,
                        f"Missing 'count: N' in {expectation_file}",
                    )
                    if count_match is None:
                        continue

                    expected_count = int(count_match.group(1))
                    listed_witnesses = EXPECTED_WITNESS.findall(expectation)
                    report_progress(
                        f"Generating witnesses {index}/{len(c_files)}: {c_file.name} "
                        f"(expected {expected_count})."
                    )
                    self.assertEqual(
                        len(listed_witnesses),
                        expected_count,
                        f"Witness listing count disagrees with count: in {expectation_file}",
                    )

                    output_dir = temp_root / c_file.stem
                    try:
                        result = subprocess.run(
                            [sys.executable, str(GENERATOR), str(c_file), str(output_dir)],
                            cwd=PROJECT_ROOT,
                            capture_output=True,
                            text=True,
                            encoding="utf-8",
                            errors="replace",
                            timeout=60,
                            check=False,
                        )
                    except subprocess.TimeoutExpired as error:
                        self.fail(f"Witness generation timed out for {c_file}: {error}")

                    generated_witnesses = list(output_dir.glob("witness_*.yml"))
                    report_progress(
                        f"Witness generation {index}/{len(c_files)} finished for "
                        f"{c_file.name}: exit code {result.returncode}, "
                        f"{len(generated_witnesses)} witness(es) generated."
                    )
                    self.assertEqual(
                        result.returncode,
                        0,
                        f"Witness generation failed for {c_file}.\n"
                        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
                    )
                    self.assertEqual(
                        len(generated_witnesses),
                        expected_count,
                        f"Expected {expected_count} witness(es) per {expectation_file}, "
                        f"generated {len(generated_witnesses)}",
                    )
        report_progress("Witness-generation count checks completed.")

    def test_each_corpus_file_matches_its_full_program_verdict(self):
        c_files = sorted(CORPUS_DIR.glob("*.c"))
        expected_verdicts = json.loads(VERDICT_MANIFEST.read_text(encoding="utf-8"))
        self.assertEqual(
            set(expected_verdicts),
            {c_file.name for c_file in c_files},
            f"{VERDICT_MANIFEST} must define one expected verdict per C fixture",
        )

        report_progress(f"Checking full-program verdicts for {len(c_files)} C fixtures.")
        for index, c_file in enumerate(c_files, start=1):
            with self.subTest(case=c_file.name):
                expected_verdict = expected_verdicts[c_file.name]
                self.assertIn(expected_verdict, {"SAFE", "UNSAFE"})
                report_progress(
                    f"Verifying {index}/{len(c_files)}: {c_file.name} "
                    f"(expected {expected_verdict}; CPAchecker 4.0)."
                )
                command = [
                    "fm-weck",
                    "-q",
                    "run",
                    "cpachecker:4.0",
                    c_file.relative_to(PROJECT_ROOT).as_posix(),
                    "--",
                    "--spec",
                    "/home/cwd/unreach-call.prp",
                    "--output-path",
                    "/home/output",
                ]
                try:
                    result = subprocess.run(
                        command,
                        cwd=PROJECT_ROOT,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=180,
                        check=False,
                    )
                except subprocess.TimeoutExpired as error:
                    self.fail(f"Full-program verification timed out for {c_file}: {error}")

                output = (result.stdout or "") + (result.stderr or "")
                matches = VERIFICATION_RESULT.findall(output)
                if matches:
                    actual_verdict = {
                        "TRUE": "SAFE",
                        "FALSE": "UNSAFE",
                        "UNKNOWN": "UNKNOWN",
                    }[matches[-1]]
                    result_summary = f"{actual_verdict}"
                else:
                    actual_verdict = None
                    result_summary = "no verdict reported"
                report_progress(
                    f"Verification {index}/{len(c_files)} finished for {c_file.name}: "
                    f"exit code {result.returncode}, {result_summary}."
                )
                self.assertEqual(
                    result.returncode,
                    0,
                    f"Full-program verification failed for {c_file}.\n{output[-3000:]}",
                )
                self.assertTrue(
                    matches,
                    f"No verification verdict was reported for {c_file}.\n{output[-3000:]}",
                )
                self.assertEqual(
                    actual_verdict,
                    expected_verdict,
                    f"Unexpected full-program verdict for {c_file}:\n{output[-3000:]}",
                )
        report_progress("Full-program verdict checks completed.")


if __name__ == "__main__":
    unittest.main()