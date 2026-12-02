import subprocess
import unittest
from contextlib import redirect_stderr
from io import StringIO
from unittest.mock import patch

from run_pipeline import DEFAULT_VERSION, PROJECT_ROOT, run_pipeline


class RunPipelineTests(unittest.TestCase):
    def setUp(self):
        self.c_file = PROJECT_ROOT / "src" / "test" / "01_unconditional_error.c"
        self.output_dir = PROJECT_ROOT / "output" / "pipeline-test"
        self.prop = PROJECT_ROOT / "unreach-call.prp"

    @patch("run_pipeline.subprocess.run")
    def test_runs_generator_before_validator(self, run):
        run.side_effect = [subprocess.CompletedProcess([], 0), subprocess.CompletedProcess([], 0)]

        result = run_pipeline(self.c_file, self.output_dir, self.prop)

        self.assertEqual(result, 0)
        self.assertEqual(run.call_count, 2)
        generator_call = run.call_args_list[0]
        validator_call = run.call_args_list[1]
        self.assertIn(str(PROJECT_ROOT / "src" / "Start.py"), generator_call.args[0])
        self.assertIn(str(PROJECT_ROOT / "test.py"), validator_call.args[0])
        self.assertIn(str(self.c_file), generator_call.args[0])
        self.assertIn(str(self.c_file), validator_call.args[0])
        self.assertIn("--witness-dir", validator_call.args[0])
        self.assertIn(str(self.output_dir), validator_call.args[0])
        self.assertIn(DEFAULT_VERSION, validator_call.args[0])
        self.assertEqual(generator_call.kwargs["cwd"], PROJECT_ROOT)
        self.assertEqual(validator_call.kwargs["cwd"], PROJECT_ROOT)

    @patch("run_pipeline.subprocess.run")
    def test_does_not_validate_when_generation_fails(self, run):
        run.return_value = subprocess.CompletedProcess([], 1)

        result = run_pipeline(self.c_file, self.output_dir, self.prop)

        self.assertEqual(result, 1)
        run.assert_called_once()

    @patch("run_pipeline.subprocess.run")
    def test_reports_validator_process_failure(self, run):
        run.side_effect = [
            subprocess.CompletedProcess([], 0),
            subprocess.CompletedProcess([], 2),
        ]
        error = StringIO()

        with redirect_stderr(error):
            result = run_pipeline(self.c_file, self.output_dir, self.prop)

        self.assertEqual(result, 2)
        self.assertIn("Witness validator failed (exit code 2)", error.getvalue())


if __name__ == "__main__":
    unittest.main()