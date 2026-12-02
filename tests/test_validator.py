import subprocess
import unittest
from contextlib import redirect_stdout
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

import test as validator


class ValidatorTests(unittest.TestCase):
    @patch("test.Path.glob", return_value=[])
    def test_no_witnesses_are_summarized_as_unknown(self, glob):
        output = StringIO()

        with redirect_stdout(output):
            result = validator.main(["--witness-dir", "unused"])

        self.assertEqual(result, 0)
        self.assertIn("Overall verdict: UNKNOWN", output.getvalue())
        self.assertIn("no witnesses found", output.getvalue())

    @patch("test.Path.glob", return_value=[validator.Path("witness_0.yml"), validator.Path("witness_1.yml")])
    @patch("test.validate", side_effect=["SAFE  (Verification result: TRUE)", "UNSAFE  (Verification result: FALSE)"])
    def test_any_unsafe_witness_makes_overall_verdict_unsafe(self, validate, glob):
        output = StringIO()

        with redirect_stdout(output):
            result = validator.main(["--witness-dir", "unused"])

        self.assertEqual(result, 0)
        self.assertIn("Overall verdict: UNSAFE", output.getvalue())

    @patch("test.Path.glob", return_value=[validator.Path("witness_0.yml"), validator.Path("witness_1.yml")])
    @patch("test.validate", side_effect=["SAFE  (Verification result: TRUE)", "UNKNOWN  (Verification result: UNKNOWN)"])
    def test_no_confirmed_unsafe_witness_means_overall_verdict_unknown(self, validate, glob):
        output = StringIO()

        with redirect_stdout(output):
            result = validator.main(["--witness-dir", "unused"])

        self.assertEqual(result, 0)
        self.assertIn("Overall verdict: UNKNOWN", output.getvalue())
        self.assertIn("does not prove the program safe", output.getvalue())

    @patch("test.Path.glob", return_value=[validator.Path("witness_0.yml"), validator.Path("witness_1.yml")])
    @patch("test.validate", side_effect=["SAFE  (Verification result: TRUE)", "SAFE  (Verification result: TRUE)"])
    def test_only_safe_candidate_witnesses_still_mean_overall_unknown(self, validate, glob):
        output = StringIO()

        with redirect_stdout(output):
            result = validator.main(["--witness-dir", "unused"])

        self.assertEqual(result, 0)
        self.assertIn("Overall verdict: UNKNOWN", output.getvalue())
        self.assertIn("does not prove the program safe", output.getvalue())

    @patch("subprocess.run")
    @patch("test.run_guided")
    def test_runs_assembled_command_once_and_captures_its_output(self, run_guided, run):
        was_dry_run = validator.config.is_dry_run()
        validator.config.set_dry_run(False)
        self.addCleanup(validator.config.set_dry_run, was_dry_run)

        def assemble_command(**kwargs):
            self.assertTrue(validator.config.is_dry_run())
            return SimpleNamespace(command=["already-ran"], exit_code=0, raw_output="Dry run")

        run_guided.side_effect = assemble_command
        run.return_value = subprocess.CompletedProcess(
            args=["already-ran"],
            returncode=0,
            stdout="Verification result: FALSE. Property violation found.",
            stderr="",
        )

        verdict = validator.validate(
            witness=validator.DEFAULT_WITNESS_DIR / "witness_0.yml",
            c_file=validator.DEFAULT_C_FILE,
            prop=validator.DEFAULT_PROP,
            version=validator.VERSION,
        )

        self.assertTrue(verdict.startswith("UNSAFE"))
        run_guided.assert_called_once()
        run.assert_called_once()
        self.assertFalse(validator.config.is_dry_run())


if __name__ == "__main__":
    unittest.main()