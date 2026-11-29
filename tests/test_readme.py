"""README.md stays short enough not to go out of date (topic_mail.checks.readme_problems): no model ids, no dollar
amounts, no numbers outside links and code, it links the Hugging Face datasets and the website, and every relative
link points at a file that exists."""
from pathlib import Path

from topic_mail import checks

from boards_weekly.boards import BOARDS

ROOT = Path(__file__).resolve().parents[1]


def test_readme():
    assert not checks.readme_problems(ROOT / "README.md", must_link=[
        *(f"https://huggingface.co/datasets/{b.hf_repo}" for b in BOARDS),
        "https://data-stories.abigailhaddad.com/boards/",
        "https://data-stories.abigailhaddad.com/boards/#how"])
