"""tree-sitter: the functions in a source file and the names they call."""
from __future__ import annotations

from .golang import go_functions
from .rust import rust_functions

CODE_EXT = {".ts": "ts", ".mts": "ts", ".cts": "ts", ".tsx": "tsx", ".js": "tsx", ".jsx": "tsx", ".mjs": "tsx", ".cjs": "tsx",
            ".py": "py", ".go": "go", ".rs": "rust"}
STOP = set("""get set run main init handle render constructor then catch finally map filter reduce forEach push pop shift
unshift slice splice join split replace trim toString valueOf keys values entries assign log error warn info debug
resolve reject all race next send json status use emit on off once call apply bind length includes indexOf find some
every sort concat parse stringify append extend update items format len print str int float list dict super range open
close read write create delete add remove has setState useState useEffect useMemo useCallback useRef require import
__init__ Error Errorf String Printf Println Sprintf isArray from of toFixed toLowerCase toUpperCase startsWith endsWith match test exec""".split())
_parsers: dict = {}


def parser(lang: str):
    if lang not in _parsers:
        from tree_sitter import Language, Parser
        if lang == "py":
            import tree_sitter_python as m
            _parsers[lang] = Parser(Language(m.language()))
        elif lang == "go":
            import tree_sitter_go as m
            _parsers[lang] = Parser(Language(m.language()))
        elif lang == "rust":
            import tree_sitter_rust as m
            _parsers[lang] = Parser(Language(m.language()))
        else:
            import tree_sitter_typescript as m
            _parsers[lang] = Parser(Language(m.language_typescript() if lang == "ts" else m.language_tsx()))
    return _parsers[lang]


def _calls(node, lang: str, out: set):
    t = node.type
    if lang == "py" and t == "call":
        f = node.child_by_field_name("function")
        if f is not None:
            n = f.child_by_field_name("attribute") if f.type == "attribute" else f
            if n is not None and n.type == "identifier":
                out.add(n.text.decode())
    elif lang != "py" and t == "call_expression":
        f = node.child_by_field_name("function")
        if f is not None:
            n = f.child_by_field_name("property") if f.type == "member_expression" else f
            if n is not None and n.type in ("identifier", "property_identifier"):
                out.add(n.text.decode())
    for c in node.children:
        _calls(c, lang, out)


FN_VALUES = {"arrow_function", "function_expression", "function", "generator_function"}


def functions(src: bytes, lang: str) -> list[dict]:
    """Top-level and class-member functions: name, qualified name, 1-based line span, names they call."""
    out: list[dict] = []
    try:
        root = parser(lang).parse(src).root_node
    except Exception:
        return out
    if lang == "go":
        return go_functions(root)
    if lang == "rust":
        return rust_functions(root)

    def add(name, node, cls):
        calls: set = set()
        _calls(node, lang, calls)
        out.append({"name": name, "qual": f"{cls}.{name}" if cls else name,
                    "start": node.start_point[0] + 1, "end": node.end_point[0] + 1, "calls": calls})

    def visit(node, cls=None):
        for c in node.children:
            t = c.type
            if lang == "py":
                inner = c.child_by_field_name("definition") if t == "decorated_definition" else c
                if inner is None:
                    continue
                if inner.type == "function_definition":
                    add(inner.child_by_field_name("name").text.decode(), c, cls)
                elif inner.type == "class_definition":
                    visit(inner.child_by_field_name("body"), inner.child_by_field_name("name").text.decode())
                continue
            if t in ("export_statement",):
                visit(c, cls)
            elif t in ("function_declaration", "generator_function_declaration"):
                n = c.child_by_field_name("name")
                if n is not None:
                    add(n.text.decode(), c, cls)
            elif t in ("class_declaration", "abstract_class_declaration", "class"):
                n = c.child_by_field_name("name")
                body = c.child_by_field_name("body")
                if body is not None:
                    visit(body, n.text.decode() if n is not None else cls)
            elif t == "method_definition":
                n = c.child_by_field_name("name")
                if n is not None:
                    add(n.text.decode(), c, cls)
            elif t in ("public_field_definition", "field_definition"):
                v, n = c.child_by_field_name("value"), c.child_by_field_name("name")
                if v is not None and n is not None and v.type in FN_VALUES:
                    add(n.text.decode(), c, cls)
            elif t in ("lexical_declaration", "variable_declaration"):
                for d in c.children:
                    if d.type == "variable_declarator":
                        v, n = d.child_by_field_name("value"), d.child_by_field_name("name")
                        while v is not None and v.type in ("call_expression",) and v.child_by_field_name("arguments") is not None:
                            # const handler = asyncHandler(async (req, res) => ...): the wrapped function is the body.
                            args = [a for a in v.child_by_field_name("arguments").children if a.type in FN_VALUES]
                            v = args[0] if args else None
                        if v is not None and n is not None and n.type == "identifier" and v.type in FN_VALUES:
                            add(n.text.decode(), c, cls)
    visit(root)
    return out
