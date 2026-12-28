"""Collect the Russian texts of the interface from the code. Usage: interface_texts.py prints those without translation."""

import ast
import re
from pathlib import Path

ROOT = Path(__file__).parents[1] / "speechpad"
_CYRILLIC = re.compile("[А-Яа-яЁё]")
# Data about languages and spoken words, not texts of the interface.
DATA = {
    "smart/markup.py",
    "smart/plan.py",
    "smart/prompts.py",
    "text/fillers.py",
    "text/snippets.py",
    "text/translit.py",
}


def _collect(node: ast.AST, texts: list[ast.Constant], templates: list[ast.JoinedStr]) -> None:
    body = getattr(node, "body", None)
    first = body[0] if isinstance(body, list) and body else None
    for child in ast.iter_child_nodes(node):
        if child is first and isinstance(child, ast.Expr) and isinstance(child.value, ast.Constant):
            continue  # A docstring.
        if isinstance(child, ast.Constant) and isinstance(child.value, str) and _CYRILLIC.search(child.value):
            texts.append(child)
        elif isinstance(child, ast.JoinedStr):
            if any(isinstance(v, ast.Constant) and _CYRILLIC.search(v.value) for v in child.values):
                templates.append(child)
        else:
            _collect(child, texts, templates)


def found() -> tuple[set[str], list[str]]:
    """Return all texts, and the places of f-strings with Russian words: those cannot be translated."""
    result, bad = set(), []
    for path in sorted(ROOT.rglob("*.py")):
        name = path.relative_to(ROOT).as_posix()
        if name in ("languages.py", "i18n.py") or name in DATA:
            continue
        texts, templates = [], []
        _collect(ast.parse(path.read_text(encoding="utf-8")), texts, templates)
        result |= {t.value for t in texts}
        bad += [f"{name}:{t.lineno}" for t in templates]
    from speechpad.languages import LANGUAGES

    return result | set(LANGUAGES.values()), bad


if __name__ == "__main__":
    from speechpad.i18n import catalog

    known = catalog()
    for text in sorted(found()[0] - set(known)):
        print(repr(text))
