"""locale/catalog.py dan ru va en uchun .po/.mo fayllarini yaratadi (pip install polib kerak)."""
import sys
from pathlib import Path

import polib

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "locale"))
from catalog import CATALOG  # noqa: E402

for idx, lang in enumerate(("ru", "en")):
    po = polib.POFile()
    po.metadata = {"Content-Type": "text/plain; charset=UTF-8", "Language": lang}
    for msgid, tr in sorted(CATALOG.items()):
        flags = ["python-format"] if "%(" in msgid else []
        po.append(polib.POEntry(msgid=msgid, msgstr=tr[idx], flags=flags))
    out = ROOT / "locale" / lang / "LC_MESSAGES"
    out.mkdir(parents=True, exist_ok=True)
    po.save(str(out / "django.po"))
    po.save_as_mofile(str(out / "django.mo"))
    print(lang, len(po), "ta tarjima")
