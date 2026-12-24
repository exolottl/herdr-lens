"""Rust functions and methods, and the names they call."""
from __future__ import annotations

import re

_TEST = re.compile(r"#\[\s*(cfg\(\s*(all\(\s*)?test\b|([\w:]+::)?test\b|rstest\b)")
# Names nearly every type has: a match by name alone says nothing.
_COMMON = set("""new default clone fmt into try_into try_from from_str unwrap unwrap_or unwrap_or_else unwrap_or_default expect ok err
ok_or ok_or_else map_err and_then or_else collect iter iter_mut into_iter to_owned to_string as_ref as_mut as_str as_deref borrow
is_some is_none is_ok is_err is_empty Some Ok Err Box Arc Rc Vec drop deref eq cmp partial_cmp hash poll take cloned copied await""".split())


def _name(node) -> str | None:
    """The called name: f, m::f, x.repo.load, f::<T>."""
    if node is not None and node.type == "generic_function":
        node = node.child_by_field_name("function")
    if node is not None and node.type == "field_expression":
        node = node.child_by_field_name("field")
    elif node is not None and node.type == "scoped_identifier":
        node = node.child_by_field_name("name")
    return node.text.decode() if node is not None and node.type in ("identifier", "field_identifier") else None


def rust_calls(node, out: set) -> None:
    prev = None
    for c in node.children:
        if c.type == "call_expression" and (n := _name(c.child_by_field_name("function"))):
            out.add(n)
        # Macro arguments are bare tokens: a name followed by (...) is a call.
        elif c.type == "token_tree" and node.type == "token_tree" and c.text.startswith(b"(") and prev is not None and prev.type == "identifier":
            out.add(prev.text.decode())
        rust_calls(c, out)
        prev = c


def _last(node) -> str:
    """A type's name without its path or lifetimes; a trait keeps its type arguments."""
    text = re.sub(r"\s+", " ", node.text.decode())
    head, sep, args = text.partition("<")
    return head.split("::")[-1].lstrip("&") + sep + args


def rust_functions(root) -> list[dict]:
    """Functions and methods outside tests: load, Server.run, Error.From<io::Error>.from, module.load."""
    out: list[dict] = []

    def visit(node, owner: str) -> None:
        attrs: list = []
        for c in node.named_children:
            if c.type == "attribute_item":
                attrs.append(c)
                continue
            if c.type in ("line_comment", "block_comment"):
                continue
            first, test = attrs[0] if attrs else c, any(_TEST.match(a.text.decode()) for a in attrs)
            attrs = []
            if test:
                continue
            body = c.child_by_field_name("body")
            if c.type == "function_item":
                calls: set = set()
                rust_calls(c, calls)
                name = c.child_by_field_name("name").text.decode()
                out.append({"name": name, "qual": owner + name, "start": first.start_point[0] + 1, "end": c.end_point[0] + 1, "calls": calls - _COMMON})
            elif c.type == "impl_item" and body is not None:
                # The trait is part of the name: one type can have many `from`s.
                trait = c.child_by_field_name("trait")
                ty = _last(c.child_by_field_name("type")).split("<")[0]
                visit(body, f"{owner}{ty}." + (f"{_last(trait)}." if trait is not None else ""))
            elif c.type in ("trait_item", "mod_item") and body is not None:
                visit(body, f"{owner}{c.child_by_field_name('name').text.decode()}.")

    visit(root, "")
    return out
