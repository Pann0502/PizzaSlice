import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from c_parser.cParser import analyze_program
from c_parser.visitor import NodeVisitor
from witness_generator.waypoint import type as waypoint_type


class LoopAbstractionTests(unittest.TestCase):
    def test_return_from_void_helper_preserves_caller_loop_paths(self):
        source = (
            "void reach_error(void);\n"
            "void setup(void) { return; }\n"
            "int main(void) {\n"
            "    setup();\n"
            "    while (1) { reach_error(); }\n"
            "    return 0;\n"
            "}\n"
        )
        ast = analyze_program(source, filename="helper_return_loop.c")
        segmentlists = []
        visitor = NodeVisitor(segmentlists)
        visitor._collect_functions(ast)
        visitor._detect_recursion()

        with redirect_stdout(StringIO()):
            visitor.visit(ast)

        self.assertEqual(len(segmentlists), 1)

    def test_token_ring_loop_summaries_keep_both_reach_error_call_sites(self):
        source_path = Path(__file__).resolve().parents[1] / "Problem05_label40+token_ring.01.cil-1.c"
        source = source_path.read_text(encoding="utf-8-sig")
        ast = analyze_program(source, filename=str(source_path))
        segmentlists = []
        visitor = NodeVisitor(segmentlists)
        visitor._collect_functions(ast)
        visitor._detect_recursion()

        with redirect_stdout(StringIO()):
            visitor.visit(ast)

        target_lines = {
            waypoint.loc["line"]
            for segmentlist in segmentlists
            for segment in segmentlist.segments
            for waypoint in segment.waypoints
            if waypoint.type_ == waypoint_type.target
        }

        self.assertEqual(len(segmentlists), 2)
        self.assertEqual(target_lines, {11016, 11173})

    def test_loop_bodies_are_inspected_once_without_changing_post_loop_paths(self):
        loop_forms = {
            "for": "for (int i = 0; i < 1; ++i) { reach_error(); }",
            "while": "while (1) { reach_error(); }",
            "do-while": "do { reach_error(); } while (1);",
        }

        for loop_kind, loop in loop_forms.items():
            with self.subTest(loop_kind=loop_kind):
                source = (
                    "void reach_error(void);\n"
                    "int main(void) {\n"
                    f"    {loop}\n"
                    "    reach_error();\n"
                    "    return 0;\n"
                    "}\n"
                )
                loop_line = 3
                target_lines = {3, 4}
                ast = analyze_program(source, filename="loop.c")
                segmentlists = []
                visitor = NodeVisitor(segmentlists)
                visitor._collect_functions(ast)
                visitor._detect_recursion()
                visitor.visit(ast)

                self.assertEqual(len(segmentlists), 2)
                witnessed_target_lines = set()
                for segmentlist in segmentlists:
                    waypoints = [waypoint for segment in segmentlist.segments for waypoint in segment.waypoints]
                    targets = [waypoint for waypoint in waypoints if waypoint.type_ == waypoint_type.target]
                    self.assertEqual(len(targets), 1)
                    witnessed_target_lines.add(targets[0].loc["line"])

                    loop_markers = [
                        waypoint
                        for waypoint in waypoints
                        if waypoint.type_ == waypoint_type.branching and waypoint.loc["line"] == loop_line
                    ]
                    if targets[0].loc["line"] == loop_line:
                        self.assertEqual(len(loop_markers), 1)
                        self.assertEqual(loop_markers[0].constraint, "true")
                    else:
                        self.assertEqual(loop_markers, [])

                self.assertEqual(witnessed_target_lines, target_lines)

    def test_error_in_helper_called_from_loop_is_found_once(self):
        source = (
            "void reach_error(void);\n"
            "void fail(void) { reach_error(); }\n"
            "int main(void) {\n"
            "    while (1) {\n"
            "        fail();\n"
            "    }\n"
            "    return 0;\n"
            "}\n"
        )
        ast = analyze_program(source, filename="loop_helper.c")
        segmentlists = []
        visitor = NodeVisitor(segmentlists)
        visitor._collect_functions(ast)
        visitor._detect_recursion()
        visitor.visit(ast)

        self.assertEqual(len(segmentlists), 1)
        waypoints = [waypoint for segment in segmentlists[0].segments for waypoint in segment.waypoints]
        loop_markers = [
            waypoint
            for waypoint in waypoints
            if waypoint.type_ == waypoint_type.branching and waypoint.loc["line"] == 4
        ]
        targets = [waypoint for waypoint in waypoints if waypoint.type_ == waypoint_type.target]

        self.assertEqual(len(loop_markers), 1)
        self.assertEqual(loop_markers[0].constraint, "true")
        function_entries = [
            waypoint for waypoint in waypoints if waypoint.type_ == waypoint_type.function_enter
        ]
        self.assertEqual(len(function_entries), 1)
        self.assertIsNone(function_entries[0].constraint)
        self.assertEqual(len(targets), 1)
        self.assertEqual(targets[0].loc["line"], 2)

    def test_error_in_chained_return_calls_inside_loop_is_found(self):
        source = (
            "void reach_error(void);\n"
            "int fail(void) { reach_error(); return 0; }\n"
            "int wrapper(void) { return fail(); }\n"
            "int main(void) {\n"
            "    while (1) {\n"
            "        int value = wrapper();\n"
            "    }\n"
            "    return 0;\n"
            "}\n"
        )
        ast = analyze_program(source, filename="loop_return_calls.c")
        segmentlists = []
        visitor = NodeVisitor(segmentlists)
        visitor._collect_functions(ast)
        visitor._detect_recursion()
        visitor.visit(ast)

        self.assertEqual(len(segmentlists), 1)
        targets = [
            waypoint
            for segment in segmentlists[0].segments
            for waypoint in segment.waypoints
            if waypoint.type_ == waypoint_type.target
        ]
        self.assertEqual(len(targets), 1)
        self.assertEqual(targets[0].loc["line"], 2)

    def test_calls_in_return_expressions_are_visited_before_returning(self):
        source = (
            "void reach_error(void);\n"
            "int fail(void) { reach_error(); return 0; }\n"
            "int wrapper(void) { return fail(); }\n"
            "int main(void) {\n"
            "    int value = wrapper();\n"
            "    return 0;\n"
            "}\n"
        )
        ast = analyze_program(source, filename="return_calls.c")
        segmentlists = []
        visitor = NodeVisitor(segmentlists)
        visitor._collect_functions(ast)
        visitor._detect_recursion()
        visitor.visit(ast)

        self.assertEqual(len(segmentlists), 1)
        targets = [
            waypoint
            for segment in segmentlists[0].segments
            for waypoint in segment.waypoints
            if waypoint.type_ == waypoint_type.target
        ]
        self.assertEqual(len(targets), 1)
        self.assertEqual(targets[0].loc["line"], 2)


if __name__ == "__main__":
    unittest.main()