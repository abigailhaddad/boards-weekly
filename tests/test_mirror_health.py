import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "checks"))
import mirror_health as h  # noqa: E402


def test_glued_list_is_a_problem_and_a_separated_one_is_not():
    glued = "*Nonprecedential decisions*\n- A v. B\n- C v. D\n"
    ok = "*Nonprecedential decisions*\n\n- A v. B\n- C v. D\n"
    assert h.email_problems(glued)[0] and not h.email_problems(ok)[0]


def test_the_sent_dec_4_post_fails_the_list_check():
    md = (Path(__file__).resolve().parents[1] / "posts/boards/2026-11-30.md").read_text()
    probs, _ = h.email_problems(md.replace("](https://", "](xhttps://"))   # links off: no network in tests
    assert any("list follows a non-blank line" in p for p in probs)


def test_sites_that_refuse_scripts_are_listed_not_failed():
    probs, unchecked = h.email_problems("Intro\n\n- [X](https://www.hhs.gov/a)\n")
    assert not probs and unchecked == ["https://www.hhs.gov/a"]


def test_filled():
    assert not any(h.filled(v) for v in (None, float("nan"), "", "  ", "(unknown)"))
    assert h.filled("2026 FSIP 006") and h.filled(0)


def test_one_blank_field_is_logged_and_a_mostly_blank_column_blocks(monkeypatch):
    import pandas as pd
    path = "fsip_decisions.parquet"
    monkeypatch.setattr(h, "list_repo_files", lambda *a, **k: [path, "decision_text.parquet"])

    def run(parties):
        keys = [f"k{i}" for i in range(len(parties))]
        rows = pd.DataFrame({"html_url": keys, "case_number": "1", "issuance_date": "2026-12-01", "parties": parties,
                             "text_chars": 9999})
        monkeypatch.setattr(h, "read", lambda *a, **k: rows)
        return h.board_problems("flra", {"commit": "c", "listed_keys": keys, "files": [{"path": path, "new_keys": keys}]})

    assert run([""])[0] == [] and "parties empty" in run([""])[1][0]
    assert run(["", "A", "B"])[0] == []
    assert "parties empty" in run(["", "", "A"])[0][0]
