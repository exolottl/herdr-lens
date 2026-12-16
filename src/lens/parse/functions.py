"""tree-sitter: the functions in a source file and the names they call."""
from __future__ import annotations

CODE_EXT = {".ts": "ts", ".mts": "ts", ".cts": "ts", ".tsx": "tsx", ".js": "tsx", ".jsx": "tsx", ".mjs": "tsx", ".cjs": "tsx", ".py": "py"}
STOP = set("""get set run main init handle render constructor then catch finally map filter reduce forEach push pop shift
unshift slice splice join split replace trim toString valueOf keys values entries assign log error warn info debug
resolve reject all race next send json status use emit on off once call apply bind length includes indexOf find some
every sort concat parse stringify append extend update items format len print str int float list dict super range open
close read write create delete add remove has setState useState useEffect useMemo useCallback useRef require import
__init__ isArray from of toFixed toLowerCase toUpperCase startsWith endsWith match test exec""".split())
_parsers: dict = {}


def parser(lang: str):
    if lang not in _parsers:
        from tree_sitter import Language, Parser
        if lang == "py":
            import tree_sitter_python as m
            _parsers[lang] = Parser(Language(m.language()))
        else:
            import tree_sitter_typescript as m
            _parsers[lang] = Parser(Language(m.language_typescript() if lang == "ts" else m.language_tsx()))
    return _parsers[lang]


def _calls(node, lang: str, out: dict, first: dict | None = None):
    """Called names -> number of call sites; first (when given) gets each name's first call line, 1-based."""
    t = node.type
    n = None
    if lang == "py" and t == "call":
        f = node.child_by_field_name("function")
        if f is not None:
            n = f.child_by_field_name("attribute") if f.type == "attribute" else f
            n = n if n is not None and n.type == "identifier" else None
    elif lang != "py" and t == "call_expression":
        f = node.child_by_field_name("function")
        if f is not None:
            n = f.child_by_field_name("property") if f.type == "member_expression" else f
            n = n if n is not None and n.type in ("identifier", "property_identifier") else None
    if n is not None:
        k = n.text.decode()
        out[k] = out.get(k, 0) + 1
        if first is not None and k not in first:
            first[k] = node.start_point[0] + 1
    for c in node.children:
        _calls(c, lang, out, first)


FN_VALUES = {"arrow_function", "function_expression", "function", "generator_function"}


def functions(src: bytes, lang: str, calls: bool = True, classes: bool = False, root=None) -> list[dict]:
    """Top-level and class-member functions: name, qualified name, 1-based line span, names they call.

    Each entry also has kind (function|method, or class when classes=True), exported, callsites
    (name -> count) and calllines (name -> first call line). Nested classes are qualified: Outer.Meta.
    calls=False skips walking function bodies, the slow part, when only the outline is wanted.
    """
    out: list[dict] = []
    try:
        root = root if root is not None else parser(lang).parse(src).root_node
    except Exception:
        return out
    named_exports: set = set()

    def add(name, node, cls, exported, kind=None):
        sites: dict = {}
        first: dict = {}
        if calls and kind != "class":
            _calls(node, lang, sites, first)
        out.append({"name": name, "qual": f"{cls}.{name}" if cls else name,
                    "start": node.start_point[0] + 1, "end": node.end_point[0] + 1, "calls": set(sites), "callsites": sites,
                    "calllines": first,
                    "kind": kind or ("method" if cls else "function"), "exported": exported})

    def visit(node, cls=None, exp=False):
        for c in node.children:
            t = c.type
            if lang == "py":
                inner = c.child_by_field_name("definition") if t == "decorated_definition" else c
                if inner is None:
                    continue
                if inner.type == "function_definition":
                    name = inner.child_by_field_name("name").text.decode()
                    add(name, c, cls, (cls is None or exp) and not name.startswith("_"))
                elif inner.type == "class_definition":
                    name = inner.child_by_field_name("name").text.decode()
                    pub = cls is None and not name.startswith("_")
                    if classes:
                        add(name, c, cls, pub, "class")
                    # A nested class (Django's Meta) is qualified by its outer class, so ids stay unique.
                    visit(inner.child_by_field_name("body"), f"{cls}.{name}" if cls else name, pub)
                continue
            if t in ("export_statement",):
                visit(c, cls, True)
                v = c.child_by_field_name("value")
                if v is not None and v.type == "identifier":  # export default foo
                    named_exports.add(v.text.decode())
                for ec in c.children:
                    if ec.type == "export_clause":
                        for sp in ec.children:
                            n = sp.child_by_field_name("name") if sp.type == "export_specifier" else None
                            if n is not None:
                                named_exports.add(n.text.decode())
            elif t in ("function_declaration", "generator_function_declaration"):
                n = c.child_by_field_name("name")
                if n is not None:
                    add(n.text.decode(), c, cls, exp)
            elif t in ("class_declaration", "abstract_class_declaration", "class"):
                n = c.child_by_field_name("name")
                body = c.child_by_field_name("body")
                if classes and n is not None and cls is None:
                    add(n.text.decode(), c, None, exp, "class")
                if body is not None:
                    visit(body, n.text.decode() if n is not None else cls, exp)
            elif t == "method_definition":
                n = c.child_by_field_name("name")
                if n is not None:
                    add(n.text.decode(), c, cls, exp and n.type != "private_property_identifier")
            elif t in ("public_field_definition", "field_definition"):
                v, n = c.child_by_field_name("value"), c.child_by_field_name("name")
                if v is not None and n is not None and v.type in FN_VALUES:
                    add(n.text.decode(), c, cls, exp and n.type != "private_property_identifier")
            elif t in ("lexical_declaration", "variable_declaration"):
                for d in c.children:
                    if d.type == "variable_declarator":
                        v, n = d.child_by_field_name("value"), d.child_by_field_name("name")
                        while v is not None and v.type in ("call_expression",) and v.child_by_field_name("arguments") is not None:
                            # const handler = asyncHandler(async (req, res) => ...): the wrapped function is the body.
                            args = [a for a in v.child_by_field_name("arguments").children if a.type in FN_VALUES]
                            v = args[0] if args else None
                        if v is not None and n is not None and n.type == "identifier" and v.type in FN_VALUES:
                            add(n.text.decode(), c, cls, exp)
    visit(root)
    for f in out:
        if f["name"] in named_exports and f["kind"] != "method":
            f["exported"] = True
    return out
