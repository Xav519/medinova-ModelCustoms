"""Minimal evaluator for the Deny statements of our S3 bucket policies.

It answers one question: "does any Deny statement in this policy match this
request?". It implements only the condition operators the project uses, with
AWS semantics for missing keys, so the bucket policy can be checked without
sending a real request (for example over plain HTTP, which would expose the
session token) and without iam:SimulateCustomPolicy rights.

Semantics (IAM policy evaluation logic, condition operators):
* All conditions of a statement must match (AND); values in a list are OR.
* Missing key: positive operators do not match; negated operators
  (StringNotEquals, ArnNotEquals, ArnNotLike) match; any "...IfExists"
  operator matches; Null tests key presence.
"""

from __future__ import annotations

from fnmatch import fnmatchcase
from typing import Any

NEGATED = {"StringNotEquals", "ArnNotEquals", "ArnNotLike"}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [value]


def _matches_value(operator: str, actual: str, expected: list[str]) -> bool:
    base = operator.removesuffix("IfExists")
    if base == "Bool":
        return any(actual.lower() == e.lower() for e in expected)
    if base == "StringEquals":
        return actual in expected
    if base in {"StringNotEquals", "ArnNotEquals"}:
        return actual not in expected
    if base == "ArnNotLike":
        return not any(fnmatchcase(actual, e) for e in expected)
    if base == "ArnLike":
        return any(fnmatchcase(actual, e) for e in expected)
    raise NotImplementedError(operator)


def _condition_matches(operator: str, key: str, expected: list[str], ctx: dict[str, str]) -> bool:
    if operator == "Null":
        is_missing = key not in ctx
        return any(is_missing == (e.lower() == "true") for e in expected)
    if key not in ctx:
        return operator.endswith("IfExists") or operator in NEGATED
    return _matches_value(operator, ctx[key], expected)


def statement_matches(
    stmt: dict[str, Any], action: str, resource: str, ctx: dict[str, str]
) -> bool:
    if not any(fnmatchcase(action, a) for a in _as_list(stmt["Action"])):
        return False
    if not any(fnmatchcase(resource, r) for r in _as_list(stmt["Resource"])):
        return False
    for operator, keys in stmt.get("Condition", {}).items():
        for key, expected in keys.items():
            if not _condition_matches(operator, key, _as_list(expected), ctx):
                return False
    return True


def denying_statements(
    policy: dict[str, Any], action: str, resource: str, ctx: dict[str, str]
) -> list[str]:
    return [
        stmt.get("Sid", "?")
        for stmt in policy["Statement"]
        if stmt["Effect"] == "Deny" and statement_matches(stmt, action, resource, ctx)
    ]
