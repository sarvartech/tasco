"""Loyihadagi tarjima qilinadigan matnlarni (msgid) yig'adi.

Ishlatish: python scripts/i18n_extract.py  -> topilgan, lekin katalogda yo'q matnlarni chiqaradi.
"""
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FUNCS = {"_", "gettext", "gettext_lazy", "pgettext"}
TRANS_RE = re.compile(r'{%\s*translate\s+"((?:[^"\\]|\\.)*)"')
BLOCK_RE = re.compile(r"{%\s*blocktranslate[^%]*%}(.*?){%\s*endblocktranslate\s*%}", re.S)
VAR_RE = re.compile(r"{{\s*(\w+)\s*}}")


def from_python(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) in FUNCS and node.args:
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                yield arg.value


def from_template(path):
    text = path.read_text(encoding="utf-8")
    yield from TRANS_RE.findall(text)
    for body in BLOCK_RE.findall(text):
        yield VAR_RE.sub(r"%(\1)s", body.strip())


def collect():
    ids = set()
    for p in (ROOT / "tasks").rglob("*.py"):
        if "migrations" in p.parts or p.name == "tests.py":
            continue
        ids.update(from_python(p))
    for p in (ROOT / "templates").rglob("*.html"):
        ids.update(from_template(p))
    return ids


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "locale"))
    from catalog import CATALOG  # noqa: E402

    ids = collect()
    missing = sorted(ids - CATALOG.keys())
    unused = sorted(CATALOG.keys() - ids)
    for m in missing:
        print("MISSING:", repr(m))
    for u in unused:
        print("UNUSED:", repr(u))
    print(f"{len(ids)} matn, {len(missing)} tarjimasi yo'q")
