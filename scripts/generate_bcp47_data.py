"""Generate event_store_bcp47_data.py from the IANA Language Subtag Registry.

Input: the registry as JSON, as shipped by the npm package ``language-subtag-registry``
(``data/json/registry.json`` and ``data/json/meta.json``; CC0, a parse of
https://www.iana.org/assignments/language-subtag-registry). Usage:

    python -m scripts.generate_bcp47_data <path/to/data/json>

Offline and deterministic: the output depends only on the input files. Re-run when the registry
is refreshed and commit the regenerated module together with its File-Date.
"""
from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "event_store_bcp47_data.py"


def _expand(subtag: str) -> list[str]:
    """Expand a registry range such as qaa..qtz, Qaaa..Qabx or QM..QZ (last two letters vary)."""
    if ".." not in subtag:
        return [subtag]
    low, high = subtag.split("..")
    stem = low[:-2]
    if high[:-2] != stem:
        raise ValueError(f"unsupported range {subtag}")
    out = []
    for first in range(ord(low[-2].lower()), ord(high[-2].lower()) + 1):
        for second in range(ord("a"), ord("z") + 1):
            code = stem + chr(first) + chr(second)
            if low.lower() <= code.lower() <= high.lower():
                out.append(code)
    return out


def _words(name: str, values: set[str]) -> str:
    body = textwrap.fill(" ".join(sorted(values)), width=96, break_long_words=False, break_on_hyphens=False)
    lines = "\n".join(f"    {line + ' '!r}" for line in body.splitlines())  # trailing space: literals concatenate
    return f"{name}: frozenset[str] = frozenset((\n{lines}\n).split())\n"


def _mapping(name: str, values: dict[str, str]) -> str:
    items = "\n".join(f"    {k!r}: {v!r}," for k, v in sorted(values.items()))
    return f"{name}: dict[str, str] = {{\n{items}\n}}\n"


def generate(data_dir: Path) -> str:
    records = json.loads((data_dir / "registry.json").read_text(encoding="utf-8"))
    file_date = json.loads((data_dir / "meta.json").read_text(encoding="utf-8"))["File-Date"]
    sets: dict[str, set[str]] = {k: set() for k in ("language", "extlang", "script", "region", "variant", "grandfathered")}
    replaced: dict[str, str] = {}
    for record in records:
        kind = record["Type"]
        name = (record.get("Subtag") or record.get("Tag")).lower()
        # Every extlang has a Preferred-Value; extlangs are refused by their own rule instead.
        if kind != "extlang" and ("Deprecated" in record or "Preferred-Value" in record):
            replaced[f"{kind}:{name}"] = record.get("Preferred-Value", "")
        if kind in sets:
            sets[kind].update(code.lower() for code in _expand(record.get("Subtag") or record.get("Tag")))
    header = (
        '"""IANA Language Subtag Registry, reduced for BCP-47 validity checks. GENERATED - do not edit.\n\n'
        "Regenerate with: python -m scripts.generate_bcp47_data <npm language-subtag-registry data/json>.\n"
        'All values are lower case; private-use ranges are expanded.\n"""\n'
        "# ruff: noqa: SIM905  (space-separated code lists keep this data module compact)\n"
    )
    parts = [
        header,
        "from __future__ import annotations\n\n",
        f"REGISTRY_FILE_DATE = {file_date!r}\n\n",
    ]
    for kind in ("language", "extlang", "script", "region", "variant", "grandfathered"):
        parts.append(_words(kind.upper(), sets[kind]) + "\n")
    parts.append("# '<type>:<subtag or tag>' -> Preferred-Value ('' when deprecated without a replacement).\n")
    parts.append(_mapping("REPLACED", replaced))
    return "".join(parts)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    OUT.write_text(generate(Path(argv[1])), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
