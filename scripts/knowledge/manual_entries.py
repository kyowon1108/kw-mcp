"""Hand-written knowledge entries (manual_entries.json), kept apart from build_faq.py's generated ones.

    python manual_entries.py        # merge them into src/kw_mcp/knowledge/faq.json (same id: replaced)

build_faq.py --assemble calls merge() too, so a rebuild keeps them. Run validate.py afterwards.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANUAL = HERE / "manual_entries.json"
FAQ = HERE.parents[1] / "src" / "kw_mcp" / "knowledge" / "faq.json"


def load() -> list[dict]:
    return json.loads(MANUAL.read_text(encoding="utf-8"))["entries"] if MANUAL.exists() else []


def merge(entries: list[dict], manual: list[dict] | None = None) -> list[dict]:
    """entries with the manual ones in place of any with the same id, the new ones after their category."""
    manual = load() if manual is None else manual
    by_id = {m["id"]: m for m in manual}
    out = [by_id.pop(e["id"], e) for e in entries]
    for m in by_id.values():
        last = max((n for n, e in enumerate(out) if e["category"] == m["category"]), default=len(out) - 1)
        out.insert(last + 1, m)
    return out


def main() -> None:
    faq = json.loads(FAQ.read_text(encoding="utf-8"))
    faq["entries"] = merge(faq["entries"])
    tmp = FAQ.with_name(f".{FAQ.name}.{os.getpid()}.tmp")  # atomic: readers never see half a file
    tmp.write_text(json.dumps(faq, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, FAQ)
    print(json.dumps({"entries": len(faq["entries"]), "manual": len(load())}))


if __name__ == "__main__":
    main()
