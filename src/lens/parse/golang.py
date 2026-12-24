"""Go functions and methods, and the names they call."""
from __future__ import annotations


def _name(node) -> str | None:
    """The called or declared name: f, pkg.F, x.repo.Load, F[int]."""
    while node is not None and node.type in ("generic_type", "pointer_type", "parenthesized_type", "type_instantiation_expression"):
        node = node.child_by_field_name("type") or (node.named_children[0] if node.named_children else None)
    if node is None:
        return None
    if node.type == "selector_expression":
        node = node.child_by_field_name("field")
    elif node.type == "qualified_type":
        node = node.child_by_field_name("name")
    return node.text.decode() if node.type in ("identifier", "field_identifier", "type_identifier") else None


def go_calls(node, out: set) -> None:
    called = None
    if node.type == "call_expression":
        called = node.child_by_field_name("function")
    elif node.type == "type_conversion_expression":
        # The grammar reads the generic call F[int](x) as a conversion.
        ty = node.child_by_field_name("type")
        called = ty if ty is not None and ty.type == "generic_type" else None
    if called is not None and (n := _name(called)):
        out.add(n)
    for c in node.children:
        go_calls(c, out)


def go_functions(root) -> list[dict]:
    """Functions, methods (qualified by receiver type: Server.Run) and package-level `var f = func`."""
    out: list[dict] = []

    def add(name: str, node, body, recv: str | None = None) -> None:
        calls: set = set()
        go_calls(body, calls)
        out.append({"name": name, "qual": f"{recv}.{name}" if recv else name,
                    "start": node.start_point[0] + 1, "end": node.end_point[0] + 1, "calls": calls})

    def specs(node):
        for c in node.named_children:
            if c.type == "var_spec":
                yield c
            elif c.type == "var_spec_list":
                yield from specs(c)

    for c in root.named_children:
        if c.type == "function_declaration":
            add(c.child_by_field_name("name").text.decode(), c, c)
        elif c.type == "method_declaration":
            params = c.child_by_field_name("receiver").named_children
            add(c.child_by_field_name("name").text.decode(), c, c, _name(params[0].child_by_field_name("type")) if params else None)
        elif c.type == "var_declaration":
            for s in specs(c):
                names, values = s.children_by_field_name("name"), s.child_by_field_name("value")
                if len(names) == 1 and values is not None and len(values.named_children) == 1 and values.named_children[0].type == "func_literal":
                    add(names[0].text.decode(), s, values)
    return out
