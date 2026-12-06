"""Summaries (summaries.py) with Claude mocked: no network, no key."""
import datetime as dt
import re
import sys
from pathlib import Path

import pandas as pd
import pytest
from topic_mail import checks, how_url

from boards_weekly import coverage, digest, run, snapshot, summaries
from boards_weekly.boards import BY_KEY, Item
from boards_weekly.snapshot import BoardWeek
from boards_weekly.text import YAML

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "checks"))
import mirror_health  # noqa: E402

END = dt.datetime(2026, 12, 4, 14, tzinfo=dt.timezone.utc)
COVERED = {k: {"covered": True, "reason": None} for k in BY_KEY}

TEXT = ("The Board has considered the appeal. The Postal Service removed Jane Smith from her position as a mail carrier for "
        "being absent without leave on 12 days in 2025. The administrative judge found that the agency proved the "
        "charge by preponderant evidence and that the penalty was reasonable.\n"
        "We agree that the removal promotes the efficiency of the service because the absences were not excused. "
        "The petition for review is denied and the initial decision is affirmed as modified. " * 3)
QUOTE = "the agency proved the charge by preponderant evidence and that the penalty was reasonable"
GOOD = {"side": "agency or employer",
        "what_happened": "The Board upheld the Postal Service's removal of a mail carrier for being absent without leave.",
        "crux": "The agency proved 12 days of unexcused absence by preponderant evidence, so the penalty was reasonable.",
        "quotes": [QUOTE], "routine": True}


def item(board="mspb", title="A v. B", n=0, tier=None, section="Nonprecedential decisions", details=None):
    it = Item(board=board, section=section, title=title, url=f"https://example.gov/{board}/{n}-{title}",
              details=details or [f"D-{n}"], date=dt.date(2026, 12, 1), key=f"{board}-{n}-{title}", tier=tier)
    it.cite = f"D-{n}"
    return it


def week(board, items):
    w = BoardWeek(BY_KEY[board], items=items)
    w.typical = 1.0
    return w


def texts_for(weeks, text=TEXT):
    return {it.url: {"text": text, "why": None} for w in weeks for it in w.items}


class FakeClaude:
    """Answers from a list (one per call), recording the calls."""
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def __call__(self, text, prev=None, probs=None):
        self.calls.append((prev, probs))
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        return dict(a), {"input_tokens": 1000, "output_tokens": 100}


# ---------- the checks ----------

def test_check_accepts_a_real_quote_and_rejects_an_altered_one():
    assert summaries.check(GOOD, TEXT) == []
    bad = dict(GOOD, quotes=[QUOTE.replace("preponderant", "overwhelming")])
    assert any(p.startswith("quote not in decision") for p in summaries.check(bad, TEXT))


def test_check_ignores_whitespace_curly_quotes_hyphens_and_footnote_numbers():
    text = "The judge found that the appellant’s long-\nstanding claim   was not\n timely and that 3 days were  missed.  " * 4
    q = "the appellant's long-standing claim was not timely"
    assert summaries.check(dict(GOOD, quotes=[q], what_happened="The Board found the claim untimely.",
                                crux="The claim was late."), text) == []
    with_note = "The agency had shown that the removal 12 was supported by substantial evidence in the record. " * 5
    ok = dict(GOOD, quotes=["the removal was supported by substantial evidence in the record"],
              what_happened="The Board upheld a removal.", crux="The record supported it.")
    assert summaries.check(ok, with_note) == []


def test_check_rejects_gendered_pronouns_invented_names_and_numbers():
    pron = dict(GOOD, crux="The agency proved its case, and she was absent.")
    assert "gendered pronoun: she" in summaries.check(pron, TEXT)
    name = dict(GOOD, what_happened="The Board upheld the removal of a mail carrier named Zelda Quimby.")
    assert any(p.startswith("word not in decision: Zelda") for p in summaries.check(name, TEXT))
    num = dict(GOOD, crux="The agency proved 15 days of unexcused absence.")
    assert "number not in decision: 15" in summaries.check(num, TEXT)


def test_check_catches_formatting_length_and_missing_pieces():
    assert "formatting characters in the sentences" in summaries.check(dict(GOOD, crux="See [this](http://x) link."), TEXT)
    assert "what_happened too long" in summaries.check(dict(GOOD, what_happened=" ".join(["word"] * 40)), TEXT)
    assert "no quotes" in summaries.check(dict(GOOD, quotes=[]), TEXT)
    assert any(p.startswith("side") for p in summaries.check(dict(GOOD, side="somebody won"), TEXT))


def test_possessive_names_pass():
    ok = dict(GOOD, what_happened="The Board upheld Smith's removal as a mail carrier.", crux="The absences were unexcused.")
    assert summaries.check(ok, TEXT) == []


# ---------- asking, retrying, failing ----------

def test_a_good_first_answer_is_shown_after_one_call():
    ws = [week("mspb", [item(n=1)])]
    claude = FakeClaude(GOOD)
    r = summaries.summarize(ws, texts_for(ws), ask=claude, environ={})
    it = ws[0].items[0]
    assert len(claude.calls) == 1 and r["shown"][it.url]["what_happened"] == GOOD["what_happened"]
    rec = r["records"][it.url]
    assert rec["status"] == "shown" and rec["tries"] == 1 and rec["answer"]["quotes"] == [QUOTE]
    assert rec["problems"] == [] and rec["usage"] == {"input_tokens": 1000, "output_tokens": 100, "calls": 1}
    assert rec["model"] == "claude-sonnet-5-5" and rec["text_chars"] == len(TEXT)
    assert r["run"]["calls"] == 1 and r["run"]["input_tokens"] == 1000 and r["run"]["errors"] == []


def test_retry_tells_claude_what_failed_and_a_fixed_answer_is_shown():
    ws = [week("mspb", [item(n=1)])]
    first = dict(GOOD, quotes=["the agency proved the charge by overwhelming evidence and that the penalty was reasonable"])
    claude = FakeClaude(first, GOOD)
    r = summaries.summarize(ws, texts_for(ws), ask=claude, environ={})
    it = ws[0].items[0]
    assert len(claude.calls) == 2 and claude.calls[1][0]["quotes"] == first["quotes"]
    assert claude.calls[1][1] and claude.calls[1][1][0].startswith("quote not in decision")
    rec = r["records"][it.url]
    assert rec["status"] == "shown" and rec["tries"] == 2 and rec["first_problems"] and rec["problems"] == []
    assert rec["usage"]["calls"] == 2 and r["run"]["input_tokens"] == 2000


def test_a_summary_failing_after_the_retry_is_a_plain_line_never_printed():
    bad = dict(GOOD, crux="She was absent and the agency proved it.")
    ws = [week("mspb", [item(n=1, title="Smith v. Postal Service")])]
    r = summaries.summarize(ws, texts_for(ws), ask=FakeClaude(bad), environ={})
    it = ws[0].items[0]
    rec = r["records"][it.url]
    assert rec["status"] == "failed_checks" and rec["tries"] == 2 and rec["problems"] and it.url not in r["shown"]
    text, _ = digest.body(ws, COVERED, END, r["shown"])
    assert "She was absent" not in text and "Why:" not in text
    assert f"- Smith v. Postal Service, [D-1]({it.url})" in text
    assert "Claude" not in text   # nothing from Claude shown: the code-only footer


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(summaries, "sleep", lambda s: None)


def test_an_api_error_is_a_plain_line_and_is_recorded_and_stops_after_three_in_a_row_twice():
    ws = [week("mspb", [item(n=i) for i in range(5)])]
    claude = FakeClaude(RuntimeError("boom"))
    r = summaries.summarize(ws, texts_for(ws), ask=claude, environ={})
    statuses = [r["records"][it.url]["status"] for it in sorted(ws[0].items, key=digest.sort_key)]
    assert len(claude.calls) == 2 * summaries.MAX_API_ERRORS and r["shown"] == {}   # each pass stops after three
    assert statuses.count("api_error") == 3 and statuses.count("skipped_after_errors") == 2
    assert any("RuntimeError" in e for e in r["run"]["errors"]) and r["run"]["recovered"] == []


def test_a_timeout_streak_gets_a_second_pass_and_recovered_errors_are_not_problems():
    ws = [week("mspb", [item(n=i) for i in range(5)])]
    err = TimeoutError("slow")
    claude = FakeClaude(GOOD, err, err, err, GOOD)   # the 4th and 5th are skipped, then all retried and answered
    r = summaries.summarize(ws, texts_for(ws), ask=claude, environ={})
    assert len(r["shown"]) == 5 and all(rec["status"] == "shown" for rec in r["records"].values())
    assert r["run"]["errors"] == [] and len(r["run"]["recovered"]) == 3
    assert sum(1 for rec in r["records"].values() if rec.get("first_pass")) == 4


def test_ocr_text_counts_as_whole_text():
    assert "ok_ocr" in summaries.OK_STATUSES


# ---------- the cache, the cap, the key ----------

def test_a_rerun_reuses_saved_summaries_and_makes_no_call():
    ws = [week("mspb", [item(n=1), item(n=2)])]
    texts = texts_for(ws)
    first = summaries.summarize(ws, texts, ask=FakeClaude(GOOD), environ={})
    claude = FakeClaude(GOOD)
    again = summaries.summarize(ws, texts, prior=first["records"], ask=claude, environ={})
    assert claude.calls == [] and set(again["shown"]) == set(first["shown"]) and len(again["shown"]) == 2
    assert {r["status"] for r in again["records"].values()} == {"cached"} and again["run"]["calls"] == 0
    # a cache hit needs no key either
    assert len(summaries.summarize(ws, texts, prior=first["records"], environ={})["shown"]) == 2
    # changed text, prompt or model: asked again
    changed = {u: {"text": TEXT + " Added.", "why": None} for u in texts}
    claude = FakeClaude(GOOD)
    summaries.summarize(ws, changed, prior=first["records"], ask=claude, environ={})
    assert len(claude.calls) == 2
    stale = {u: dict(r, prompt_sha256="old") for u, r in first["records"].items()}
    claude = FakeClaude(GOOD)
    summaries.summarize(ws, texts, prior=stale, ask=claude, environ={})
    assert len(claude.calls) == 2


def test_a_failed_summary_is_not_cached():
    ws = [week("mspb", [item(n=1)])]
    texts = texts_for(ws)
    first = summaries.summarize(ws, texts, ask=FakeClaude(dict(GOOD, quotes=["not in it at all, nothing like it, no"])), environ={})
    assert first["shown"] == {}
    claude = FakeClaude(GOOD)
    again = summaries.summarize(ws, texts, prior=first["records"], ask=claude, environ={})
    assert len(claude.calls) == 1 and len(again["shown"]) == 1


def test_the_cap_limits_decisions_summarized_most_important_first_and_the_rest_are_logged(capsys):
    lead = item(n=0, title="Lead v. Army", tier=1, section="Precedential decisions")
    rest = [item(n=i) for i in range(1, 6)]
    ws = [week("mspb", rest + [lead])]
    claude = FakeClaude(GOOD)
    r = summaries.summarize(ws, texts_for(ws), ask=claude, cap=3, environ={})
    assert len(claude.calls) == 3 and len(r["shown"]) == 3 and lead.url in r["shown"]
    assert r["run"]["counts"] == {"over_cap": 3, "shown": 3}
    assert "cap of 3 reached; 3 more decisions are plain lines" in capsys.readouterr().err
    assert 0 < summaries.MAX_SUMMARIES <= 100


def test_no_api_key_builds_without_summaries_and_records_the_failure(capsys):
    ws = [week("mspb", [item(n=1)])]
    r = summaries.summarize(ws, texts_for(ws), environ={})
    assert r["shown"] == {} and r["run"]["errors"] == ["ANTHROPIC_API_KEY is not set"]
    assert r["records"][ws[0].items[0].url]["status"] == "no_api_key"
    assert "ANTHROPIC_API_KEY is not set" in capsys.readouterr().err
    probs, _ = mirror_health.summary_problems({"summary_run": r["run"]})
    assert probs == ["summaries: ANTHROPIC_API_KEY is not set"]


def test_decisions_without_text_are_plain_lines_and_say_why():
    ws = [week("nlrb", [item("nlrb", n=1)]), week("mspb", [item(n=2), item(n=3)])]
    texts = {ws[0].items[0].url: {"text": None, "why": "no_text_source"},
             ws[1].items[0].url: {"text": None, "why": "not_in_text_file"},
             ws[1].items[1].url: {"text": TEXT, "why": None}}
    claude = FakeClaude(GOOD)
    r = summaries.summarize(ws, texts, ask=claude, environ={})
    got = {rec["board"]: rec["status"] for rec in r["records"].values() if rec["status"] != "shown"}
    assert got == {"nlrb": "no_text_source", "mspb": "no_text"} and len(claude.calls) == 1
    assert r["run"]["eligible"] == 1 and r["run"]["decisions"] == 3
    # nothing for a decision with no text, even though the key is set: no error is recorded for it
    assert r["run"]["errors"] == []


# ---------- reading the text from the mirrors ----------

def test_load_texts_reads_each_board_and_flags_stubs_and_partial_text(monkeypatch):
    monkeypatch.setattr(summaries, "file_exists", lambda repo, rev, path: True)
    monkeypatch.setattr(summaries, "TEXT_SOURCES", {k: v for k, v in summaries.TEXT_SOURCES.items() if k != "nlrb"})
    a, b, c = item(n=1), item(n=2), item(n=3)
    rows = pd.DataFrame([{"id": a.key, "text": TEXT, "text_status": "ok"},
                         {"id": b.key, "text": "short", "text_status": "ok"},
                         {"id": c.key, "text": TEXT, "text_status": "partial"}])
    w = week("mspb", [a, b, c])
    w.commit = "abc"
    seen = []
    out = summaries.load_texts([w, week("nlrb", [item("nlrb", n=9)])],
                               reader=lambda repo, rev, src, keys: seen.append((repo, rev, src.path)) or rows)
    assert seen == [("abigailhaddad/mspb-decisions", "abc", "text.parquet")]   # no text_commit (an older run): the window-end commit
    assert out[a.url]["text"] == TEXT
    assert out[b.url]["why"].startswith("text_too_short") and out[c.url]["why"] == "text_status: partial"
    assert out["https://example.gov/nlrb/9-A v. B"] == {"text": None, "why": "no_text_source"}


def test_load_texts_reads_text_at_the_newest_commit_not_the_window_end(monkeypatch):
    """Text lands after the decision's row (Dec 4 2026: MSPB's text file wasn't at the window-end commit at all,
    FLRA's came 1.5 hours after the window): it's read at text_commit, and a file absent there holds."""
    files = {"new": {"text.parquet"}, "old": set()}
    monkeypatch.setattr(summaries, "file_exists", lambda repo, rev, path: path in files[rev])
    a, b = item(n=1), item(n=2)
    rows = pd.DataFrame([{"id": a.key, "text": TEXT, "text_status": "ok"}])
    w = week("mspb", [a, b])
    w.commit, w.text_commit = "old", "new"
    seen = []
    out = summaries.load_texts([w], reader=lambda repo, rev, src, keys: seen.append(rev) or rows)
    assert seen == ["new"] and out[a.url]["text"] == TEXT
    assert out[b.url]["why"] == "not_in_text_file" and summaries.text_failed(out[b.url]["why"])
    w.text_commit = "old"   # still no text file at the commit read: every decision holds
    out = summaries.load_texts([w], reader=lambda *a: rows)
    assert {v["why"] for v in out.values()} == {"not_in_text_file"}


def test_every_board_has_a_text_source_and_dab_reads_its_three_files():
    assert set(summaries.TEXT_SOURCES) == {"mspb", "flra", "nlrb", "cbca", "arb", "dab"}
    assert summaries.TEXT_SOURCES["nlrb"] == (summaries.TextSource("text.parquet", "record_id", "text", "text_status"),)
    assert [s.path for s in summaries.TEXT_SOURCES["dab"]] == ["dab.parquet", "council.parquet", "alj.parquet"]


# ---------- the email ----------

def mixed_week():
    lead = item(n=1, title="Adams v. DHS", tier=1, section="Precedential decisions")
    lead.cite = "2026 MSPB 12"
    win = item(n=2, title="Worker v. Navy")
    nonwin = item(n=3, title="Other v. Army")
    routine = item(n=4, title="Routine v. Postal Service")
    plain = item(n=5, title="Plain v. Treasury")
    nlrb = item("nlrb", n=6, title="Acme Co", section="Board decisions (unpublished)")
    flra = item("flra", n=7, title="Agency and Union", tier=4, section="Authority decisions")
    ws = [week("mspb", [lead, win, nonwin, routine, plain]), week("nlrb", [nlrb]), week("flra", [flra])]
    ans = {lead.url: dict(GOOD, routine=False, side="sent back for more proceedings", what_happened="LEADWHAT.", crux="LEADWHY."),
           win.url: dict(GOOD, routine=False, side="employee or union", what_happened="WINWHAT.", crux="WINWHY."),
           nonwin.url: dict(GOOD, routine=False, side="agency or employer", what_happened="NONWINWHAT.", crux="NONWINWHY."),
           routine.url: dict(GOOD, routine=True, what_happened="ROUTINEWHAT.", crux="ROUTINEWHY."),
           flra.url: dict(GOOD, routine=False, side="agency or employer", what_happened="FLRAWHAT.", crux="FLRAWHY.")}
    return ws, ans, dict(lead=lead, win=win, nonwin=nonwin, routine=routine, plain=plain, nlrb=nlrb, flra=flra)


def test_layout_top_item_worth_knowing_also_decided_then_plain_lines_in_that_order():
    ws, ans, its = mixed_week()
    text, lead = digest.body(ws, COVERED, END, ans)
    heads = [x for x in text.split("\n") if x.startswith("## ")]
    assert heads == ["## Top item", "## Worth knowing", "## Also decided", "## Listed without a summary"]
    paras = text.split("\n\n")
    assert paras[0] == "## Top item" and "LEADWHAT. *Why:* LEADWHY." in paras[1]
    assert paras[1].startswith("New this week: ") and "[2026 MSPB 12](" in paras[1]
    worth = text.split("## Worth knowing\n\n")[1].split("\n\n")[0].split("\n")
    # employee wins and remands first, then board-level decisions, then the rest; the lead isn't repeated
    assert [re.search(r"([A-Z]+)WHAT", x).group(1) for x in worth] == ["WIN", "FLRA", "NONWIN"]
    assert worth[0].startswith("- **Worker v. Navy**, [D-2](") and "(MSPB): WINWHAT. *Why:* WINWHY." in worth[0]
    also = text.split("## Also decided\n\n")[1].split("\n\n")
    assert also[0] == "*Merit Systems Protection Board*" and also[1].startswith("- **Routine v. Postal Service**, [D-4](")
    assert "ROUTINEWHAT." in also[1] and "Why" not in also[1]
    plain = text.split("## Listed without a summary\n\n")[1]
    assert plain.startswith(YAML["text"]["plain_intro"]) and "Plain v. Treasury" in plain and "Acme Co" in plain
    assert text.index("## Worth knowing") < text.index("## Also decided") < text.index("## Listed without a summary")
    assert "## Board-level decisions" not in text and "## Other decisions" not in text


def test_every_list_in_the_summary_layout_starts_after_a_blank_line():
    ws, ans, _ = mixed_week()
    text, _ = digest.body(ws, COVERED, END, ans)
    lines = text.split("\n")
    assert text.count("\n- ") >= 6
    assert not [a for a, b in zip(lines, lines[1:]) if b.startswith("- ") and a.strip() and not a.startswith("- ")]
    assert not mirror_health.email_problems(text.replace("](https://", "](xhttps://"))[0]   # links off: no network


def test_every_decision_is_linked_once_or_counted_in_plus_more():
    ws, ans, its = mixed_week()
    many = [item(n=100 + i, title=f"P{i} v. Navy", details=[f"D-{100 + i}", f"kind {i}", "Final order"]) for i in range(20)]
    ws[0].items += many
    text, _ = digest.body(ws, COVERED, END, ans)
    allit = [it for w in ws for it in w.items]
    shown = {it.url: text.count(f"]({it.url})") for it in allit}
    assert all(n <= 1 for n in shown.values()), [u for u, n in shown.items() if n > 1]
    more = sum(int(n) for n in re.findall(r"Plus (\d+) more", text))
    assert sum(shown.values()) + more == len(allit)
    for it in (its["lead"], its["win"], its["nonwin"], its["routine"], its["flra"]):
        assert shown[it.url] == 1   # a decision with a summary is never cut by the cap


def test_collapsing_alike_decisions_still_applies_to_the_plain_lines():
    alike = [item(n=i, title=f"P{i} v. Navy", details=[f"D-{i}", "adverse action", "Final order"]) for i in range(4)]
    summarized = item(n=9, title="S v. Army")
    ws = [week("mspb", alike + [summarized])]
    text, _ = digest.body(ws, COVERED, END, {summarized.url: dict(GOOD, routine=False)})
    assert "Adverse action, Final order (4 decisions): " in text and "## Listed without a summary" in text


def test_footer_names_claude_only_when_a_summary_is_shown():
    ws, ans, _ = mixed_week()
    with_s, _ = digest.body(ws, COVERED, END, ans)
    assert not checks.footer_problems(with_s, how_url("boards"), YAML["repo_url"], claude=True)
    ws, _, _ = mixed_week()
    without, _ = digest.body(ws, COVERED, END, {})
    assert not checks.footer_problems(without, how_url("boards"), YAML["repo_url"], claude=False)
    assert "Claude" in with_s.split("\n")[-1] and "Claude" not in without


def test_without_summaries_the_email_is_the_code_only_layout():
    ws, _, _ = mixed_week()
    text, _ = digest.body(ws, COVERED, END, None)
    heads = [x for x in text.split("\n") if x.startswith("## ")]
    assert heads == ["## Top item", "## Board-level decisions", "## Other decisions"]
    assert "Worth knowing" not in text and "Why:" not in text


def test_a_lead_without_a_summary_keeps_its_plain_sentence_while_others_are_summarized():
    ws, ans, its = mixed_week()
    del ans[its["lead"].url]
    text, _ = digest.body(ws, COVERED, END, ans)
    assert text.split("\n\n")[1].startswith("New this week: a precedential decision") and "LEADWHAT" not in text
    assert text.count(its["lead"].url) == 1


# ---------- the whole build with Claude mocked ----------

def fake_build(monkeypatch, ws):
    monkeypatch.setattr(coverage, "refresh_status", lambda *a: {"covered": True, "reason": None})
    monkeypatch.setattr(run, "board_week", lambda b, s, e: next((w for w in ws if w.board.key == b.key), BoardWeek(b)))
    monkeypatch.setattr(summaries, "load_texts", lambda weeks: texts_for(weeks))


def test_build_without_a_key_is_code_only_and_records_the_failure(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    ws, _, _ = mixed_week()
    fake_build(monkeypatch, ws)
    e = run.build(END, boards=tuple(BY_KEY[k] for k in ("mspb", "nlrb", "flra")))
    assert "Why:" not in e["body"] and "Claude" not in e["body"]
    assert e["meta"]["summary_run"]["errors"] == ["ANTHROPIC_API_KEY is not set"]
    assert all(r["status"] in ("no_api_key", "no_text") for r in e["meta"]["summaries"].values())


def test_build_with_claude_mocked_records_summaries_and_a_rerun_reads_them_from_out(monkeypatch, tmp_path):
    ws, _, its = mixed_week()
    fake_build(monkeypatch, ws)
    claude = FakeClaude(GOOD)
    monkeypatch.setattr(summaries, "ask_claude", claude)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    boards = tuple(BY_KEY[k] for k in ("mspb", "nlrb", "flra"))
    nlrb_url = its["nlrb"].url
    monkeypatch.setattr(summaries, "load_texts", lambda weeks: {**texts_for(weeks), nlrb_url: {"text": None, "why": "no_text_source"}})
    e = run.build(END, boards=boards, out=tmp_path)
    assert "Why:" in e["body"] and "Claude" in e["body"].splitlines()[-1]
    assert not checks.footer_problems(e["body"], how_url("boards"), YAML["repo_url"], claude=True)
    recs = e["meta"]["summaries"]
    assert recs[nlrb_url]["status"] == "no_text_source" and e["meta"]["summary_run"]["errors"] == []
    # every decision in the JSON appears exactly once in the email, as a link or counted in a "plus N more"
    keys = [it.url for w in ws for it in w.items]
    assert set(recs) == set(keys)
    assert all(e["body"].count(f"]({u})") == 1 for u in keys)
    # a rerun in the same out/ pays nothing
    import json
    (tmp_path / f"{e['meta']['edition']}.json").write_text(json.dumps(e["meta"], default=str))
    calls = len(claude.calls)
    again = run.build(END, boards=boards, out=tmp_path)
    assert len(claude.calls) == calls and again["body"] == e["body"]
    assert any(r["status"] == "cached" for r in again["meta"]["summaries"].values())


def test_mirror_health_flags_errors_not_failed_checks():
    ok = {"summary_run": {"errors": [], "shown": 3, "decisions": 5, "counts": {"shown": 3, "failed_checks": 2},
                          "input_tokens": 10, "output_tokens": 5, "calls": 5}}
    problems, notes = mirror_health.summary_problems(ok)
    assert problems == [] and "3 shown of 5 decisions" in notes[0] and "2 failed_checks" in notes[0]
    bad = {"summary_run": dict(ok["summary_run"], errors=["mspb D-1: APIConnectionError"])}
    assert mirror_health.summary_problems(bad)[0] == ["summaries: mspb D-1: APIConnectionError"]


def test_the_workflow_passes_the_key_to_the_build_steps():
    wf = (Path(__file__).resolve().parents[1] / ".github/workflows/weekly.yml").read_text()
    assert wf.count("ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}") >= 2


def test_the_model_client_is_built_once_through_topic_mail_anthropic_client(monkeypatch):
    import topic_mail
    made = []

    class Parsed:
        parsed_output = type("A", (), {"model_dump": lambda self: dict(GOOD)})()
        usage = type("U", (), {"input_tokens": 1, "output_tokens": 1})()

    class Fake:
        beta = type("B", (), {"messages": type("M", (), {"parse": staticmethod(lambda **kw: Parsed())})()})()

    monkeypatch.setattr(topic_mail, "anthropic_client", lambda **kw: made.append(kw) or Fake())
    monkeypatch.setattr(summaries, "_CLIENT", None)
    summaries.ask_claude("text")
    summaries.ask_claude("text")
    assert made == [{}]
