from pycparser.c_ast import (
    NodeVisitor,
    UnaryOp,
    BinaryOp,
    Constant,
    ID,
    FuncCall,
    Decl,
    DeclList,
    FuncDef,
    For,
    While,
    DoWhile,
    If,
    Return,
    Switch,
    Case,
    Default,
    Break,
)

from witness_generator.waypoint import Waypoint, type, action
from witness_generator.location import Location
from witness_generator.segmentList import SegmentList
from witness_generator.segment import Segment


_UNKNOWN = object()


def expr_to_string(node):
    """Convert a pycparser expression node back to a C expression string."""
    if node is None:
        return "1"
    if isinstance(node, Constant):
        return node.value
    if isinstance(node, ID):
        return node.name
    if isinstance(node, UnaryOp):
        operand = expr_to_string(node.expr)
        return f"{node.op} {operand}"
    if isinstance(node, BinaryOp):
        left = expr_to_string(node.left)
        right = expr_to_string(node.right)
        return f"({left} {node.op} {right})"
    if isinstance(node, FuncCall):
        name = expr_to_string(node.name)
        if node.args:
            args = ", ".join(expr_to_string(arg) for arg in node.args.exprs)
            return f"{name}({args})"
        return f"{name}()"
    return str(node)

def is_simple(node):
    """Mellékhatás- és hívásmentes kifejezés (konstans, változó, +,-,!,~, bináris)."""
    if isinstance(node, (Constant, ID)):
        return True
    if isinstance(node, UnaryOp):
        return node.op in ("-", "+", "!", "~") and is_simple(node.expr)
    if isinstance(node, BinaryOp):
        return is_simple(node.left) and is_simple(node.right)
    return False


def ids_in(node):
    if node is None:
        return set()
    if isinstance(node, ID):
        return {node.name}
    names = set()
    for _, child in node.children():
        names |= ids_in(child)
    return names


def constant_value(node, variables):
    """Evaluate a side-effect-free expression when its inputs are known."""
    if node is None:
        return _UNKNOWN
    if isinstance(node, Constant):
        if node.type in ("int", "unsigned int", "long", "unsigned long", "long long", "unsigned long long"):
            value = node.value.rstrip("uUlL")
            try:
                return int(value, 0)
            except ValueError:
                return _UNKNOWN
        return _UNKNOWN
    if isinstance(node, ID):
        return variables.get(node.name, _UNKNOWN)
    if isinstance(node, UnaryOp):
        value = constant_value(node.expr, variables)
        if value is _UNKNOWN:
            return _UNKNOWN
        try:
            if node.op == "!":
                return not bool(value)
            if node.op == "+":
                return +value
            if node.op == "-":
                return -value
            if node.op == "~":
                return ~value
        except (TypeError, ValueError):
            return _UNKNOWN
        return _UNKNOWN
    if isinstance(node, BinaryOp):
        left = constant_value(node.left, variables)
        if node.op == "&&" and left is not _UNKNOWN and not bool(left):
            return False
        if node.op == "||" and left is not _UNKNOWN and bool(left):
            return True
        right = constant_value(node.right, variables)
        if left is _UNKNOWN or right is _UNKNOWN:
            return _UNKNOWN
        try:
            operations = {
                "+": lambda: left + right,
                "-": lambda: left - right,
                "*": lambda: left * right,
                "/": lambda: int(left / right),
                "%": lambda: left % right,
                "==": lambda: left == right,
                "!=": lambda: left != right,
                "<": lambda: left < right,
                "<=": lambda: left <= right,
                ">": lambda: left > right,
                ">=": lambda: left >= right,
                "&&": lambda: bool(left) and bool(right),
                "||": lambda: bool(left) or bool(right),
                "&": lambda: left & right,
                "|": lambda: left | right,
                "^": lambda: left ^ right,
                "<<": lambda: left << right,
                ">>": lambda: left >> right,
            }
            operation = operations.get(node.op)
            return operation() if operation else _UNKNOWN
        except (ArithmeticError, TypeError, ValueError):
            return _UNKNOWN
    if node.__class__.__name__ == "Cast":
        return constant_value(node.expr, variables)
    return _UNKNOWN


class NodeVisitor(NodeVisitor):
    def __init__(self, segmentlists: list[SegmentList]):
        self.assignments = []
        self.segmentlists = segmentlists   # finished lists: only paths that reach the target
        self.active = [SegmentList()]      # active paths, one per control-flow branch
        self.functions = {}               # name -> FuncDef node, for inlining
        self.recursive_funcs = set()      # names of functions that call themselves
        self.called_funcs = set()         # names of functions called from other functions
        self.direct_target_count = 0
        self.recursive_summary_stack = set()

    def has_target(self):
        return len(self.segmentlists) > 0

    def add(self, waypoint):
        segment = Segment(waypoint)
        for sl in self.active:
            sl.add_segment(segment)

    @staticmethod
    def _waypoint_key(waypoint):
        return (
            waypoint.type_.value,
            tuple(sorted(waypoint.loc.items())),
            waypoint.action.value,
            waypoint.constraint,
            waypoint.thread_id,
        )

    def _finish_target_paths(self, loc):
        target = Segment(Waypoint(type.target, loc, action.follow))
        paths = []
        for active_path in self.active:
            finished = active_path.copy()
            finished.add_segment(target)
            paths.append(finished)

        branch_outcomes = {}
        for path in paths:
            for segment in path.segments:
                for waypoint in segment.waypoints:
                    if waypoint.type_ == type.branching and waypoint.constraint in ("true", "false"):
                        branch_loc = tuple(sorted(waypoint.loc.items()))
                        branch_outcomes.setdefault(branch_loc, set()).add(waypoint.constraint)

        merged_locations = {
            branch_loc
            for branch_loc, outcomes in branch_outcomes.items()
            if outcomes == {"true", "false"}
        }
        unique_paths = {}
        for path in paths:
            filtered_segments = []
            for segment in path.segments:
                retained = [
                    waypoint
                    for waypoint in segment.waypoints
                    if not (
                        waypoint.type_ == type.branching
                        and tuple(sorted(waypoint.loc.items())) in merged_locations
                        and waypoint.constraint in ("true", "false")
                    )
                ]
                if retained:
                    filtered_segments.append(Segment(*retained))
            path.segments = filtered_segments
            path_key = tuple(
                tuple(self._waypoint_key(waypoint) for waypoint in segment.waypoints)
                for segment in path.segments
            )
            unique_paths.setdefault(path_key, path)
        self.segmentlists.extend(unique_paths.values())

    def printSegmentList(self):
        for i, segmentlist in enumerate(self.segmentlists):
            print(f"--- SegmentList {i} ---")
            for segment in segmentlist.segments:
                for waypoint in segment.waypoints:
                    print(f"Waypoint: {waypoint.getWaypoint()}")

    def _collect_functions(self, node):
        """First pass: collect all function definitions for inlining."""
        if isinstance(node, FuncDef):
            func_name = node.decl.name
            self.functions[func_name] = node
        for _, child in node.children():
            self._collect_functions(child)

    def _find_func_calls(self, node):
        """Recursively find all function calls in a node tree."""
        calls = set()
        if isinstance(node, FuncCall):
            name = getattr(node.name, "name", None)
            if name:
                calls.add(name)
        for _, child in node.children():
            calls |= self._find_func_calls(child)
        return calls

    def _detect_recursion(self):
        """Detect functions that call themselves (directly or indirectly)."""
        # Build a call graph: func_name -> set of called func names
        call_graph = {}
        for func_name, func_node in self.functions.items():
            called_names = self._find_func_calls(func_node)
            called = {name for name in called_names if name in self.functions}
            self.called_funcs.update(called)  # Track which functions are called
            call_graph[func_name] = called
        
        # Detect recursion using DFS
        for start_func in call_graph:
            visited = set()
            stack = [start_func]
            while stack:
                func = stack.pop()
                if func in visited:
                    if func == start_func and len(visited) > 0:
                        self.recursive_funcs.add(start_func)
                    continue
                visited.add(func)
                if func in call_graph:
                    for called in call_graph[func]:
                        stack.append(called)

    def visit_FuncDef(self, node):
        func_name = node.decl.name
        print(f"Function: {func_name} at line {node.decl.coord.line}")

        # Skip functions that are called from other functions (they are inlined)
        if func_name in self.called_funcs:
            print(f"  Skipping {func_name} (called from another function, will be inlined)")
            return

        block_items = getattr(node.body, 'block_items', None)
        if block_items is None or len(block_items) == 0:
            print("  Skipping empty function body")
            return

        # Reset active paths for each function
        self.active = [SegmentList()]
        self.generic_visit(node)

    def visit_Assignment(self, node):
        print(f"Assignment at line {node.coord.line}")
        if isinstance(node.lvalue, ID):
            for path in self.active:
                value = constant_value(node.rvalue, path.variables) if node.op == "=" else _UNKNOWN
                if value is _UNKNOWN:
                    path.variables.pop(node.lvalue.name, None)
                else:
                    path.variables[node.lvalue.name] = value
        safe = (
                node.op == "="
                and isinstance(node.lvalue, ID)
                and is_simple(node.rvalue)
                and not (ids_in(node.lvalue) & ids_in(node.rvalue))  # i = i + 1 kizárása
        )
        if safe:
            loc = Location(node.coord.file, node.coord.line, node.coord.column)
            constraint = f"{expr_to_string(node.lvalue)} == {expr_to_string(node.rvalue)}"
            print(f"  Constraint: {constraint}")
        else:
            print("  Skipping assumption (not a simple, side-effect-free assignment)")
        self.generic_visit(node)

    def visit_FuncCall(self, node):
        name = getattr(node.name, "name", None)
        print(f"Function call: {name} at line {node.coord.line}")

        if name == "reach_error":
            self.direct_target_count += 1
            loc = Location(node.coord.file, node.coord.line, node.coord.column)
            self._finish_target_paths(loc)
            self.active = []
            return

        if name in self.recursive_funcs:
            if name not in self.recursive_summary_stack:
                self._summarize_recursive_call(node, name)
            return

        # Inline the function body if it's a known non-recursive function
        if name in self.functions and name not in self.recursive_funcs:
            func_node = self.functions[name]
            block_items = getattr(func_node.body, 'block_items', None)
            if block_items:
                print(f"  Inlining function {name}")
                # Add the function call as a segment
                loc = Location(node.coord.file, node.coord.line, node.coord.column)
                call_wp = Waypoint(type.function_enter, loc, action.follow)
                self.add(call_wp)
                
                # Save current state before inlining
                saved_active = self.active
                targets_before = self.direct_target_count
                self.active = [path.copy() for path in saved_active]
                
                # Visit the inlined function body
                for item in block_items:
                    self.visit(item)
                
                # Ordinary returns clear active paths, but do not terminate the caller.
                # A direct reach_error call does terminate the path through the callee.
                if self.direct_target_count == targets_before:
                    self.active = saved_active
            return

        self.generic_visit(node)

    def _summarize_recursive_call(self, node, name):
        """Inspect one recursive-function cycle without recursively unrolling it."""
        func_node = self.functions.get(name)
        block_items = getattr(getattr(func_node, "body", None), "block_items", None)
        if not block_items:
            return

        saved_active = self.active
        self.active = [path.copy() for path in saved_active]
        call_loc = Location(node.coord.file, node.coord.line, node.coord.column)
        call_marker = Segment(Waypoint(type.function_enter, call_loc, action.follow))
        for path in self.active:
            path.add_segment(call_marker)

        self.recursive_summary_stack.add(name)
        try:
            for item in block_items:
                self.visit(item)
        finally:
            self.recursive_summary_stack.remove(name)
            self.active = saved_active

    def visit_If(self, node):
        print(f"If statement at line {node.coord.line}")
        cond_expr = expr_to_string(node.cond)
        print(f"  Condition: {cond_expr}")
        loc = Location(node.coord.file, node.coord.line, node.coord.column)

        active_true = []
        active_false = []
        for path in self.active:
            value = constant_value(node.cond, path.variables)
            if value is not _UNKNOWN:
                (active_true if bool(value) else active_false).append(path)
                continue

            true_path = path.copy()
            false_path = path.copy()
            true_path.add_segment(
                Segment(Waypoint(type.branching, loc, action.follow, constraint="true"))
            )
            false_path.add_segment(
                Segment(Waypoint(type.branching, loc, action.follow, constraint="false"))
            )
            active_true.append(true_path)
            active_false.append(false_path)

        self.active = active_true
        if node.iftrue:
            self.visit(node.iftrue)
        true_result = self.active

        self.active = active_false
        if node.iffalse:
            self.visit(node.iffalse)
        false_result = self.active

        self.active = true_result + false_result

    def visit_Switch(self, node):
        print(f"Switch statement at line {node.coord.line}")
        switch_items = getattr(node.stmt, "block_items", None)
        if switch_items is None:
            self.generic_visit(node)
            return

        cases = [item for item in switch_items if isinstance(item, (Case, Default))]
        if not cases:
            self.generic_visit(node)
            return

        case_paths = {index: [] for index in range(len(cases))}
        unmatched_paths = []
        for path in self.active:
            switch_value = constant_value(node.cond, path.variables)
            if switch_value is _UNKNOWN:
                selected = list(range(len(cases)))
                if not any(isinstance(case, Default) for case in cases):
                    unmatched_paths.append(path.copy())
            else:
                selected = []
                default_index = None
                for index, case in enumerate(cases):
                    if isinstance(case, Default):
                        default_index = index
                        continue
                    case_value = constant_value(case.expr, path.variables)
                    if case_value is not _UNKNOWN and case_value == switch_value:
                        selected = [index]
                        break
                if not selected and default_index is not None:
                    selected = [default_index]
                if not selected and default_index is None:
                    unmatched_paths.append(path.copy())

            for index in selected:
                case_path = path.copy()
                if switch_value is _UNKNOWN:
                    case = cases[index]
                    constraint = "default" if isinstance(case, Default) else expr_to_string(case.expr)
                    case_loc = Location(node.coord.file, node.coord.line, node.coord.column)
                    case_path.add_segment(
                        Segment(Waypoint(type.branching, case_loc, action.follow, constraint=constraint))
                    )
                case_paths[index].append(case_path)

        switch_continuations = list(unmatched_paths)
        for start_index, starting_paths in case_paths.items():
            self.active = starting_paths
            for case in cases[start_index:]:
                stopped_by_break = False
                for statement in case.stmts or []:
                    if isinstance(statement, Break):
                        stopped_by_break = True
                        break
                    self.visit(statement)
                    if not self.active:
                        break
                if stopped_by_break or not self.active:
                    break
            switch_continuations.extend(self.active)

        self.active = switch_continuations

    def _find_loop_target_paths(self, node, path, call_stack=frozenset()):
        if node is None:
            return []

        if isinstance(node, FuncCall):
            name = getattr(node.name, "name", None)
            if name == "reach_error":
                loc = Location(node.coord.file, node.coord.line, node.coord.column)
                return [path + [Segment(Waypoint(type.target, loc, action.follow))]]

            paths = []
            if node.args:
                paths.extend(self._find_loop_target_paths(node.args, path, call_stack))

            if (
                name in self.functions
                and name not in self.recursive_funcs
                and name not in call_stack
            ):
                loc = Location(node.coord.file, node.coord.line, node.coord.column)
                call_marker = Segment(Waypoint(type.function_enter, loc, action.follow))
                func_node = self.functions[name]
                paths.extend(
                    self._find_loop_target_paths(
                        func_node.body,
                        path + [call_marker],
                        call_stack | {name},
                    )
                )
            return paths

        if isinstance(node, If):
            loc = Location(node.coord.file, node.coord.line, node.coord.column)
            paths = self._find_loop_target_paths(node.cond, path, call_stack)
            if node.iftrue is not None:
                true_marker = Segment(
                    Waypoint(type.branching, loc, action.follow, constraint="true")
                )
                paths.extend(self._find_loop_target_paths(node.iftrue, path + [true_marker], call_stack))
            if node.iffalse is not None:
                false_marker = Segment(
                    Waypoint(type.branching, loc, action.follow, constraint="false")
                )
                paths.extend(self._find_loop_target_paths(node.iffalse, path + [false_marker], call_stack))
            return paths

        if isinstance(node, (For, While, DoWhile)):
            loc = Location(node.coord.file, node.coord.line, node.coord.column)
            loop_marker = Segment(
                Waypoint(type.branching, loc, action.follow, constraint="true")
            )
            return self._find_loop_target_paths(node.stmt, path + [loop_marker], call_stack)

        if isinstance(node, Return):
            return self._find_loop_target_paths(node.expr, path, call_stack)

        paths = []
        for _, child in node.children():
            paths.extend(self._find_loop_target_paths(child, path, call_stack))
        return paths

    def _visit_loop_body_once(self, node, label):
        print(f"Summarizing {label} loop body at line {node.coord.line} (without unrolling)")
        for segmentlist in self.active:
            loc = Location(node.coord.file, node.coord.line, node.coord.column)
            loop_marker = Segment(
                Waypoint(type.branching, loc, action.follow, constraint="true")
            )
            prefix = list(segmentlist.segments) + [loop_marker]
            for path in self._find_loop_target_paths(node.stmt, prefix):
                witness = SegmentList()
                witness.segments = path
                self.segmentlists.append(witness)

    def visit_For(self, node):
        self._visit_loop_body_once(node, "for")

    def visit_While(self, node):
        self._visit_loop_body_once(node, "while")

    def visit_DoWhile(self, node):
        self._visit_loop_body_once(node, "do-while")

    def visit_Decl(self, node):
        print(f"Declaration: {node.name} at line {node.coord.line}")
        if node.name:
            for path in self.active:
                value = constant_value(node.init, path.variables) if node.init is not None else _UNKNOWN
                if value is _UNKNOWN:
                    path.variables.pop(node.name, None)
                else:
                    path.variables[node.name] = value
        if node.init is not None:
            if is_simple(node.init):
                init_expr = expr_to_string(node.init)
                print(f"  Initializer: {init_expr}")
            else:
                print("  Skipping assumption (initializer is not a simple expression)")
        self.generic_visit(node)

    def visit_DeclList(self, node):
        for decl in node.decls:
            self.visit(decl)

    def visit_Return(self, node):
        print(f"Return statement at line {node.coord.line}")
        self.generic_visit(node)
        # Evaluate calls in the return expression before discarding the path.
        self.active = []