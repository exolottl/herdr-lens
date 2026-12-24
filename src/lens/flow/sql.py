"""Raw SQL: the tables a statement reads and writes."""
from __future__ import annotations

import re

_NAME = r'((?:[`"]?[A-Za-z_]\w*[`"]?\.)?[`"]?[A-Za-z_]\w*[`"]?)(?![\w.`"]|\$?\{)'
_STATEMENT = re.compile(r"\s*(?:SELECT\b.*?\bFROM\b|INSERT\s+INTO\b|UPDATE\b.*?\bSET\b|DELETE\s+FROM\b|WITH\b.*?\bAS\s*\()", re.I | re.S)
_VERB = re.compile(r"\s*(SELECT|INSERT|UPDATE|DELETE|WITH)\b")
_WRITES = [re.compile(p, re.I) for p in (rf"\bINSERT\s+INTO\s+{_NAME}", rf"\bDELETE\s+FROM\s+(?:ONLY\s+)?{_NAME}",
                                         rf"\bUPDATE\s+(?:ONLY\s+)?{_NAME}(?:\s+(?:AS\s+)?\w+)?\s+SET\b")]
# A name followed by "(" is a set-returning function such as generate_series(...), not a table.
_READ = re.compile(rf"(?<!\bDELETE )\b(?:FROM|JOIN)\s+(?:ONLY\s+)?{_NAME}(?!\s*\()", re.I)
_CTE = re.compile(r"\b(\w+)\s*(?:\([^()]*\)\s*)?\bAS\s*(?:NOT\s+)?(?:MATERIALIZED\s*)?\(", re.I)
# Comments and quoted values, and the FROM of EXTRACT(x FROM y) and IS DISTINCT FROM, name no table.
_NOISE = re.compile(r"--[^\n]*|/\*.*?\*/|'(?:[^']|'')*'|\b(?:EXTRACT|SUBSTRING|TRIM|OVERLAY)\s*\([^()]*\)|\bDISTINCT\s+FROM\b", re.I | re.S)
_KEYWORDS = {"select", "lateral", "unnest", "values", "set", "where"}
_CATALOG = ("information_schema.", "pg_", "sys.", "sysibm.", "sqlite_", "dual")


def cte_names(text: str) -> set[str]:
    """Names defined by WITH in a file: a query may use one that another string defines."""
    return {c.lower() for c in _CTE.findall(text)}


def sql_tables(sql: str, executed: bool, ctes: set[str] = frozenset()) -> list[tuple[str, str]]:
    """(table, "read" | "write") pairs, without the names in `ctes`. Unless the string is passed to a query call, its verb must be upper case:
    "Select a file from the list" is prose."""
    if not _STATEMENT.match(sql) or not (executed or _VERB.match(sql)):
        return []
    sql = re.sub(r"\s+", " ", _NOISE.sub(" ", sql))
    skip = _KEYWORDS | cte_names(sql) | ctes
    out: dict[tuple[str, str], None] = {}
    for op, pats in (("write", _WRITES), ("read", [_READ])):
        for pat in pats:
            for raw in pat.findall(sql):
                name = re.sub(r'[`"]', "", raw).removeprefix("public.")
                if name.lower() not in skip and not name.lower().startswith(_CATALOG):
                    out[(name, op)] = None
    return list(out)
