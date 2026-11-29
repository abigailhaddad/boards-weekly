"""Every word a reader sees from boards_weekly lives in src/boards_weekly/text.yaml: none of it is typed into the
code too, and every text key is used (topic_mail.checks). The footer's words are topic-mail's (its text.yaml).

Single-word and short values (under 12 characters: "Decisions", "DOL ARB", number words) are skipped in the code
check: they are also identifiers, or abbreviations the docstrings use. Only top-level keys are checked for use: the
children of boards, tier_phrase, flra_case_types and the like are looked up by data."""
from pathlib import Path

from topic_mail import checks

from boards_weekly.text import TEXT, YAML

ROOT = Path(__file__).resolve().parents[1]
CODE = sorted((ROOT / "src").rglob("*.py"))


def test_no_text_typed_into_code():
    assert not checks.text_in_code_problems({**TEXT, "topic": YAML["topic"], "repo_url": YAML["repo_url"]}, CODE,
                                            min_len=12)


def test_every_text_key_is_used():
    assert not checks.unused_text_keys(TEXT, CODE, depth=1)
