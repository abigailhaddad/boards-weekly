"""methods/boards.md, shown at data-stories.abigailhaddad.com/boards/#how."""
import re
from pathlib import Path

from topic_mail import checks

from boards_weekly.boards import BOARDS

ROOT = Path(__file__).resolve().parents[1]


def test_methods_names_exactly_the_boards_in_the_code():
    """The page names each board with a link to its mirror. Adding or dropping a board in boards.py fails this
    until the page says the same."""
    md = (ROOT / "methods/boards.md").read_text(encoding="utf-8")
    for b in BOARDS:
        assert f"[{b.name}](https://huggingface.co/datasets/{b.hf_repo})" in md, b.key
    assert len(re.findall(r"\]\(https://huggingface\.co/datasets/", md)) == len(BOARDS)


# ── the methods page hard-codes nothing that can drift ──────────────────
# methods/boards.md links to the code that holds the rules instead of repeating them: no model ids, no dollar amounts,
# no numbers, and no term, label or pattern copied from the rules code (topic_mail.checks).
# boards.py is left out: the page names the boards on purpose (checked above).
METHODS_RULES = [ROOT / f for f in ("src/boards_weekly/snapshot.py", "src/boards_weekly/digest.py", "src/boards_weekly/coverage.py", "src/boards_weekly/run.py",
                                                       "src/boards_weekly/summaries.py")]


def test_methods_hard_codes_nothing():
    assert not checks.methods_problems(ROOT / "methods/boards.md", forbidden=checks.rule_strings(METHODS_RULES))
