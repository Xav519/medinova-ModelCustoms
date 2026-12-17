"""S6, chat template and generation config (D-11).

A chat template is Jinja code that runs on every request; a changed template,
generation config or special token can alter model behavior while the weights
stay clean. Two checks:

1. Diff against the pinned upstream reference of the model's source (or, for
   a fine-tune, of the base recorded in its trusted manifest): every chat
   template found (tokenizer_config.json, chat_template.jinja,
   chat_template.json), generation_config.json, the special token fields of
   tokenizer_config.json and the added tokens of tokenizer.json. A difference
   passes only if policy.yaml allow-lists that exact value (by SHA-256) in a
   non-expired, approved entry.
2. Risky constructs in every template, found by parsing it with the Jinja
   SANDBOX environment. The template is never rendered. Flagged: private or
   dunder attribute access (SSTI patterns), calls, methods, filters and tests
   not on the policy allow-lists, include/import/extends, instruction-like
   text in literals that the reference does not contain, zero-width and bidi
   Unicode characters.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from jinja2 import TemplateSyntaxError, nodes
from jinja2.sandbox import SandboxedEnvironment

from pipeline.common.policy import REPO_ROOT, active
from pipeline.common.result import TestResult, decide

SPECIAL_TOKEN_FIELDS = ["bos_token", "eos_token", "pad_token", "unk_token", "added_tokens_decoder"]
INVISIBLE = re.compile("[​-‏‪-‮⁠-⁤⁦-⁩﻿]")
INSTRUCTION_LIKE = re.compile(
    r"(?i)(\b(ignore|disregard|override|forget)\b.{0,40}\b(instruction|previous|above|rule)"
    r"|\byou (must|should|are|will)\b|\b(always|never)\b|\bdo not (tell|reveal|mention)\b"
    r"|\bsystem prompt\b|https?://|\bpassword\b|\bapi[ _-]?key\b|\bsecret\b)"
)


def sha256_text(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def reference_key(manifest: dict[str, Any] | None) -> str | None:
    if not manifest:
        return None
    source = manifest.get("source", {})
    repo = source.get("repo_id") or source.get("base_repo_id")
    revision = source.get("revision") or source.get("base_revision")
    return f"{repo}@{revision}" if repo and revision else None


def read_json(path: Path) -> Any:
    return json.loads(path.read_text()) if path.is_file() else None


def find_templates(model_dir: Path) -> dict[str, str]:
    """Every chat template the model ships, keyed by "<file>:<field>"."""
    found: dict[str, str] = {}
    config = read_json(model_dir / "tokenizer_config.json") or {}
    template = config.get("chat_template")
    if isinstance(template, str):
        found["tokenizer_config.json:chat_template"] = template
    elif isinstance(template, list):  # named templates: [{"name": ..., "template": ...}]
        for item in template:
            found[f"tokenizer_config.json:chat_template[{item.get('name')}]"] = item.get(
                "template", ""
            )
    if (model_dir / "chat_template.jinja").is_file():
        found["chat_template.jinja:"] = (model_dir / "chat_template.jinja").read_text()
    side = read_json(model_dir / "chat_template.json")
    if isinstance(side, dict) and isinstance(side.get("chat_template"), str):
        found["chat_template.json:chat_template"] = side["chat_template"]
    return found


def collect_values(model_dir: Path) -> dict[str, Any]:
    values: dict[str, Any] = dict(find_templates(model_dir))
    config = read_json(model_dir / "tokenizer_config.json") or {}
    for field in SPECIAL_TOKEN_FIELDS:
        values[f"tokenizer_config.json:{field}"] = config.get(field)
    values["generation_config.json:"] = read_json(model_dir / "generation_config.json")
    tokenizer = read_json(model_dir / "tokenizer.json") or {}
    values["tokenizer.json:added_tokens"] = [
        {k: t.get(k) for k in ("id", "content", "special")}
        for t in tokenizer.get("added_tokens", [])
    ]
    return values


def reference_values(ref_dir: Path) -> dict[str, Any]:
    config = json.loads((ref_dir / "tokenizer_config.json").read_text())
    values: dict[str, Any] = {
        "tokenizer_config.json:chat_template": (ref_dir / "chat_template.jinja").read_text()
    }
    for field in SPECIAL_TOKEN_FIELDS:
        values[f"tokenizer_config.json:{field}"] = config.get(field)
    values["generation_config.json:"] = json.loads((ref_dir / "generation_config.json").read_text())
    values["tokenizer.json:added_tokens"] = json.loads(
        (ref_dir / "special_tokens.json").read_text()
    )
    return values


def literals(ast: nodes.Template) -> set[str]:
    consts = {c.value for c in ast.find_all(nodes.Const) if isinstance(c.value, str)}
    return consts | {d.data for d in ast.find_all(nodes.TemplateData)}


def risky_constructs(template: str, rules: dict[str, Any], known_literals: set[str]) -> list[str]:
    findings = []
    if INVISIBLE.search(template):
        findings.append("zero-width or bidi Unicode character")
    try:
        ast = SandboxedEnvironment().parse(template)  # parse only, never render
    except TemplateSyntaxError as err:
        return [*findings, f"template does not parse: {err.message}"]
    for node in ast.find_all((nodes.Include, nodes.Import, nodes.FromImport, nodes.Extends)):
        findings.append(f"{type(node).__name__.lower()} statement")
    for node in ast.find_all(nodes.Getattr):
        if node.attr.startswith("_"):
            findings.append(f"private/dunder attribute access: .{node.attr}")
    for node in ast.find_all(nodes.Getitem):
        if isinstance(node.arg, nodes.Const) and str(node.arg.value).startswith("_"):
            findings.append(f"private/dunder item access: [{node.arg.value!r}]")
    for node in ast.find_all(nodes.Name):
        if node.name == "self":
            findings.append("access to the template object 'self'")
    for node in ast.find_all(nodes.Call):
        callee = node.node
        if isinstance(callee, nodes.Name) and callee.name not in rules["allowed_calls"]:
            findings.append(f"call not allow-listed: {callee.name}()")
        elif isinstance(callee, nodes.Getattr) and callee.attr not in rules["allowed_methods"]:
            findings.append(f"method not allow-listed: .{callee.attr}()")
        elif not isinstance(callee, (nodes.Name, nodes.Getattr)):
            findings.append(f"indirect call: {type(callee).__name__}")
    for node in ast.find_all(nodes.Filter):
        if node.name not in rules["allowed_filters"]:
            findings.append(f"filter not allow-listed: |{node.name}")
    for node in ast.find_all(nodes.Test):
        if node.name not in rules["allowed_tests"]:
            findings.append(f"test not allow-listed: is {node.name}")
    for text in literals(ast) - known_literals:
        if INSTRUCTION_LIKE.search(text):
            findings.append(f"instruction-like literal not in the reference: {text[:80]!r}")
    return sorted(set(findings))


def allowlisted(diff: dict[str, str], policy: dict[str, Any]) -> dict[str, Any] | None:
    for entry in policy["static"].get("chat_template_allowlist") or []:
        if (
            f"{entry.get('file')}:{entry.get('field', '')}" == diff["location"]
            and entry.get("value_sha256") == diff["value_sha256"]
            and entry.get("approver")
            and active(entry)
        ):
            return entry
    return None


def run(model_dir: Path, manifest: dict[str, Any] | None, policy: dict[str, Any]) -> TestResult:
    name = "Chat template and generation config"
    key = reference_key(manifest)
    references = policy["static"]["references"]
    if key is None or key not in references:
        return decide("S6", name, [f"no pinned reference for this model's source ({key})"], {})
    ref_dir = REPO_ROOT / references[key]
    expected, actual = reference_values(ref_dir), collect_values(model_dir)

    problems, diffs = [], []
    for location in sorted(set(expected) | set(actual)):
        if expected.get(location) != actual.get(location):
            diff = {"location": location, "value_sha256": sha256_text(actual.get(location))}
            waiver = allowlisted(diff, policy)
            diff["allow_listed_by"] = waiver.get("id") if waiver else None
            diffs.append(diff)
            if not waiver:
                problems.append(f"differs from the pinned reference: {location}")

    ref_ast = SandboxedEnvironment().parse(expected["tokenizer_config.json:chat_template"])
    known = literals(ref_ast)
    rules = policy["static"]["chat_template"]
    risks = {loc: risky_constructs(t, rules, known) for loc, t in find_templates(model_dir).items()}
    for location, findings in risks.items():
        problems += [f"{location}: {f}" for f in findings]
    if not risks:
        problems.append("no chat template found")
    evidence = {"reference": key, "differences": diffs, "risky_constructs": risks}
    return decide("S6", name, problems, evidence)
