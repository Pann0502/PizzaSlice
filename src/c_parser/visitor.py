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
)

from witness_generator.waypoint import Waypoint, type, action
from witness_generator.location import Location
from witness_generator.segmentList import SegmentList
from witness_generator.segment import Segment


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


class NodeVisitor(NodeVisitor):
    def __init__(self, segmentlists: list[SegmentList]):
        self.assignments = []
        self.segmentlists = segmentlists   # finished lists: only paths that reach the target
        self.active = [SegmentList()]      # active paths, one per control-flow branch
        self.functions = {}               # name -> FuncDef node, for inlining
        self.recursive_funcs = set()      # names of functions that call themselves
        self.called_funcs = set()         # names of functions called from other functions
        self.direct_target_count = 0

    def has_target(self):
        return len(self.segmentlists) > 0

    def add(self, waypoint):
        segment = Segment(waypoint)
        for sl in self.active:
            sl.add_segment(segment)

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
            target = Segment(Waypoint(type.target, loc, action.follow))

            # Finish every active path with the target
            for sl in self.active:
                finished = SegmentList()
                finished.segments = list(sl.segments) + [target]
                self.segmentlists.append(finished)

            self.active = []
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
                
                # Visit the inlined function body
                for item in block_items:
                    self.visit(item)
                
                # Ordinary returns clear active paths, but do not terminate the caller.
                # A direct reach_error call does terminate the path through the callee.
                if self.direct_target_count == targets_before:
                    self.active = saved_active
            return

        self.generic_visit(node)

    def visit_If(self, node):
        print(f"If statement at line {node.coord.line}")
        cond_expr = expr_to_string(node.cond)
        print(f"  Condition: {cond_expr}")
        loc = Location(node.coord.file, node.coord.line, node.coord.column)

        saved = self.active
        active_true = [sl.copy() for sl in saved]
        active_false = [sl.copy() for sl in saved]

        wp_true = Waypoint(type.branching, loc, action.follow, constraint="true")
        wp_false = Waypoint(type.branching, loc, action.follow, constraint="false")
        for sl in active_true:
            sl.add_segment(Segment(wp_true))
        for sl in active_false:
            sl.add_segment(Segment(wp_false))

        self.active = active_true
        if node.iftrue:
            self.visit(node.iftrue)
        true_result = self.active

        self.active = active_false
        if node.iffalse:
            self.visit(node.iffalse)
        false_result = self.active

        self.active = true_result + false_result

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