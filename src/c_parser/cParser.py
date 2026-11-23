from pycparser import c_parser, c_ast
import re

def get_ast(text, filename):
    """Parse C source code text and return the AST."""
    text = strip_comments(text)
    text = strip_attributes(text)

    parser = c_parser.CParser()

    return parser.parse(text, filename=filename)


def analyze_program(source, filename):
    """Analyze a C program by parsing it into an AST."""
    ast = get_ast(source, filename)
    return ast

def strip_comments(text: str) -> str:
    pattern = re.compile(
        r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',
        re.DOTALL,
    )
    def repl(m):
        s = m.group(0)
        if s.startswith(("//", "/*")):
            return " " * len(s) if "\n" not in s else "\n" * s.count("\n")
        return s  # string/char literál: hagyjuk
    return pattern.sub(repl, text)

def strip_attributes(text: str) -> str:
    out = []
    i = 0
    n = len(text)
    while i < n:
        if text.startswith("__attribute__", i):
            j = i + len("__attribute__")
            # szóköz átugrása a nyitó zárójelig
            while j < n and text[j].isspace():
                j += 1
            if j < n and text[j] == "(":
                depth = 0
                while j < n:
                    if text[j] == "(":
                        depth += 1
                    elif text[j] == ")":
                        depth -= 1
                        if depth == 0:
                            j += 1
                            break
                    j += 1
                # sortörések megőrzése, hogy a sorszámok ne csússzanak el
                removed = text[i:j]
                out.append("\n" * removed.count("\n"))
                i = j
                continue
        out.append(text[i])
        i += 1
    return "".join(out)