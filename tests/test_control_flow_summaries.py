import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from c_parser.cParser import analyze_program
from c_parser.visitor import NodeVisitor
from witness_generator.waypoint import type as waypoint_type


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CORPUS_DIR = PROJECT_ROOT / "src" / "test"


def generate_segmentlists(case):
    source_path = CORPUS_DIR / case
    source = source_path.read_text(encoding="utf-8-sig")
    ast = analyze_program(source, filename=str(source_path))
    segmentlists = []
    visitor = NodeVisitor(segmentlists)
    visitor._collect_functions(ast)
    visitor._detect_recursion()

    with redirect_stdout(StringIO()):
        visitor.visit(ast)

    return segmentlists


def waypoints(segmentlist):
    return [waypoint for segment in segmentlist.segments for waypoint in segment.waypoints]


class ControlFlowSummaryTests(unittest.TestCase):
    def test_constant_false_branch_does_not_generate_a_witness(self):
        self.assertEqual(generate_segmentlists("03_dead_branch_error.c"), [])

    def test_irrelevant_if_branches_are_merged_at_the_target(self):
        cases = {
            "13_error_after_if.c": [],
            "40_independent_branch_irrelevant.c": [(16, "true")],
            "42_two_independent_irrelevant.c": [],
        }

        for case, expected_branches in cases.items():
            with self.subTest(case=case):
                segmentlists = generate_segmentlists(case)
                self.assertEqual(len(segmentlists), 1)
                branches = [
                    (point.loc["line"], point.constraint)
                    for point in waypoints(segmentlists[0])
                    if point.type_ == waypoint_type.branching
                ]
                self.assertEqual(branches, expected_branches)

    def test_assignment_guard_keeps_only_the_feasible_preceding_branch(self):
        segmentlists = generate_segmentlists("41_data_gated_merge.c")

        self.assertEqual(len(segmentlists), 1)
        branches = [
            (waypoint.loc["line"], waypoint.constraint)
            for waypoint in waypoints(segmentlists[0])
            if waypoint.type_ == waypoint_type.branching
        ]
        self.assertEqual(branches, [(14, "true")])

    def test_switch_fallthrough_generates_witnesses_for_both_case_entries(self):
        segmentlists = generate_segmentlists("51_switch_fallthrough.c")

        self.assertEqual(len(segmentlists), 2)
        case_constraints = {
            waypoint.constraint
            for segmentlist in segmentlists
            for waypoint in waypoints(segmentlist)
            if waypoint.type_ == waypoint_type.branching
        }
        self.assertEqual(case_constraints, {"1", "2"})

    def test_recursive_base_case_target_is_summarized_without_unrolling(self):
        cases = {
            "90_recursion_error_in_base.c": (20, 17, "false", 25),
            "92_mutual_recursion_error_in_base.c": (22, 21, "true", 30),
        }

        for case, (target_line, branch_line, branch_value, call_line) in cases.items():
            with self.subTest(case=case):
                segmentlists = generate_segmentlists(case)
                self.assertEqual(len(segmentlists), 1)
                points = waypoints(segmentlists[0])
                self.assertEqual(
                    [point.loc["line"] for point in points if point.type_ == waypoint_type.target],
                    [target_line],
                )
                self.assertIn(
                    (branch_line, branch_value),
                    [
                        (point.loc["line"], point.constraint)
                        for point in points
                        if point.type_ == waypoint_type.branching
                    ],
                )
                self.assertIn(
                    call_line,
                    [point.loc["line"] for point in points if point.type_ == waypoint_type.function_enter],
                )

    def test_error_after_recursive_call_does_not_pin_recursion_or_call_site(self):
        segmentlists = generate_segmentlists("91_recursion_error_after.c")

        self.assertEqual(len(segmentlists), 1)
        points = waypoints(segmentlists[0])
        self.assertEqual(
            [point.loc["line"] for point in points if point.type_ == waypoint_type.target],
            [25],
        )
        self.assertFalse(
            any(point.type_ in (waypoint_type.branching, waypoint_type.function_enter) for point in points)
        )


if __name__ == "__main__":
    unittest.main()