"""ARCHITECTURE.md says which module may use which. This holds the code to it."""

import ast
import re
from pathlib import Path

from opslab import lab

SOURCE = lab.ROOT / "src" / "opslab"
PAGE = lab.ROOT / "ARCHITECTURE.md"


def _layers() -> list[list[str]]:
    """The table of layers, the lowest first."""
    text = PAGE.read_text(encoding="utf-8").split("| Layer | Modules |", 1)[1].split("\n\n", 1)[0]
    rows = [line for line in text.splitlines() if line.startswith("| ")]
    return [re.findall(r"`(\w+)`", row) for row in rows]


def _module(path: Path) -> str:
    """drills is a package, and counts as one module."""
    return path.relative_to(SOURCE).with_suffix("").parts[0]


def _uses() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in SOURCE.rglob("*.py"):
        if path == SOURCE / "__init__.py":
            continue
        used = found.setdefault(_module(path), set())
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.ImportFrom) or node.module is None:
                continue
            package, _, inside = node.module.partition(".")
            if package == "opslab":
                used |= {inside.split(".")[0]} if inside else {alias.name for alias in node.names}
    return {module: used & found.keys() - {module} for module, used in found.items()}


def test_every_module_is_in_one_layer() -> None:
    listed = [module for layer in _layers() for module in layer]
    assert sorted(listed) == sorted(_uses())


def test_no_module_uses_one_of_a_higher_layer() -> None:
    height = {module: number for number, layer in enumerate(_layers()) for module in layer}
    wrong = {(module, used) for module, uses in _uses().items() for used in uses if height[used] > height[module]}
    assert not wrong


def test_no_two_modules_need_each_other() -> None:
    """Also not by way of others. Takes away what needs nothing any more, until nothing is left."""
    waiting = _uses()
    while free := {module for module, uses in waiting.items() if not uses & waiting.keys()}:
        waiting = {module: uses for module, uses in waiting.items() if module not in free}
    assert not waiting
