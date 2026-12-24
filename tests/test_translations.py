"""Every tool, option, choice and message has a Vietnamese text in the web app."""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Iterator
from pathlib import Path

from core.registry import get_registry, load_plugins

LIB = Path(__file__).parents[1] / "apps" / "web" / "lib"
# Shown as they are: numbers, scales, paper sizes, units and PDF/A levels.
PLAIN = re.compile(r"\d+|1:\d+|[aA]\d|[123]b|mm|cm|m")


def test_options_are_translated() -> None:
    load_plugins()
    terms = json.loads((LIB / "terms.vi.json").read_text(encoding="utf-8"))
    choices = json.loads((LIB / "choices.json").read_text(encoding="utf-8"))
    missing: list[str] = []
    used: set[str] = set()
    for op in get_registry().describe():
        if op["group"] == "debug":
            continue
        if op["title_vi"] == op["title"]:
            missing.append(f"{op['id']}: title_vi")
        for name, prop in op["params_schema"].get("properties", {}).items():
            texts = {prop.get("title", name), prop.get("description", "")} - {""}
            used |= texts
            if name != "pages" or op["id"] != "pdf.organize":  # drawn as a grid of pages
                missing += [f"{op['id']}.{name}: {text}" for text in texts if text not in terms]
            for value in prop.get("enum", []):
                is_format = name in ("target", "format") and str(value) != "desktop"
                named = is_format or f"{name}.{value}" in choices or str(value) in choices
                if not named and not PLAIN.fullmatch(str(value)):
                    missing.append(f"{op['id']}.{name} = {value}")
    assert missing == []
    assert set(terms) <= used, set(terms) - used  # texts of options that no longer exist
    assert all(len(names) == 2 for names in choices.values())


# Sentences, and the short notes on the progress of a job.
SENTENCE = re.compile(r"[A-Z{“][^\n]* [^\n]*[\w)}”%][.:]\s?")
NOT_SHOWN = {"Field", "print", "info", "warning", "error", "exception", "SystemExit"}
INTERNAL = {"Duplicate operation id:", "Unknown operation:"}


def template(node: ast.AST) -> str:
    """The text of a string expression with {} for everything that is filled in."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(template(part) for part in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return template(node.left) + template(node.right)
    return "{}"


def messages(node: ast.AST) -> Iterator[str]:
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
        return  # documentation
    notes: list[ast.expr] = []
    if isinstance(node, ast.Call):
        name = ast.unparse(node.func).rsplit(".", 1)[-1]
        if name in NOT_SHOWN:
            return
        if name in ("progress", "_progress", "report"):
            notes = node.args
        notes += [word.value for word in node.keywords if word.arg == "message"]
    yield from (text for text in map(template, notes) if re.search(r"[A-Za-z]{3}", text))
    if isinstance(node, ast.Constant | ast.JoinedStr | ast.BinOp):
        text = template(node)
        if SENTENCE.fullmatch(text) and not text.startswith("ERROR"):
            yield text.strip()
            return
    for child in ast.iter_child_nodes(node):
        yield from messages(child)


def test_messages_are_translated() -> None:
    catalogue = json.loads((LIB / "messages.vi.json").read_text(encoding="utf-8"))
    found: dict[str, str] = {}
    for folder in ("core", "plugins", "apps/api", "worker"):
        for file in (LIB.parents[2] / folder).rglob("*.py"):
            for text in messages(ast.parse(file.read_text(encoding="utf-8"))):
                found.setdefault(text, file.name)
    assert len(found) > 250  # the search itself works
    missing = [f"{file}: {text}" for text, file in found.items() if text not in catalogue]
    assert sorted(m for m in missing if m.split(": ", 1)[1] not in INTERNAL) == []
    assert set(catalogue) - set(found) == {  # said by the browsers, and by lib/api.ts
        "Failed to fetch",
        "Load failed",
        "NetworkError when attempting to fetch resource.",
        "Request failed ({})",
    }
    for text, vietnamese in catalogue.items():
        places = {int(n) for n in re.findall(r"\{(\d)\}", vietnamese)}
        assert places == set(range(1, text.count("{}") + 1)), text
