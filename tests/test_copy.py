"""Every word a reader sees from boards_weekly lives in src/boards_weekly/text.yaml: none of it is typed into the
code too, and every text key is used. The topic name (the Buttondown tag) appears in the yaml only.

Single-word and short values (under 12 characters: "Decisions", "DOL ARB", number words) are skipped in the code
check: they are also identifiers, or abbreviations the docstrings use."""
import re
from pathlib import Path

from boards_weekly.text import TEXT, YAML

ROOT = Path(__file__).resolve().parents[1]
CODE = {p: p.read_text(encoding="utf-8") for p in (ROOT / "src").rglob("*.py")}


def _values(v):
    if isinstance(v, dict):
        for x in v.values():
            yield from _values(x)
    elif isinstance(v, list):
        for x in v:
            yield from _values(x)
    else:
        yield str(v)


def test_no_text_typed_into_code():
    for v in [*_values(TEXT), YAML["topic"], YAML["hub_url"], YAML["repo_url"]]:
        if " " not in v.strip() or len(v.strip()) < 12:
            continue
        head = v.strip()[:40]
        for p, text in CODE.items():
            assert head not in text, f"{p.name} repeats text.yaml: {head!r}"


def test_every_text_key_is_used():
    code = "\n".join(CODE.values())
    for k in TEXT:
        assert re.search(rf"""\bt\(["']{k}["']|TEXT\[["']{k}["']\]""", code), k
