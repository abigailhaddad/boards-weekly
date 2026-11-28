"""Reads text.yaml, where every word a reader sees lives. Code fills the {placeholders}."""
from __future__ import annotations

from pathlib import Path

import yaml

YAML = yaml.safe_load((Path(__file__).parent / "text.yaml").read_text(encoding="utf-8"))
TOPIC = YAML["topic"]
TEXT = YAML["text"]


def t(key: str, **kw) -> str:
    return TEXT[key].format(**kw)
