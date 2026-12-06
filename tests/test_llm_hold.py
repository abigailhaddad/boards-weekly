"""2026-12-06, the owner's rule: a send is held (draft saved, exit 3) when any summary call still fails after its
retries, ANTHROPIC_API_KEY is missing, the summary cap leaves decisions out, a board's mirror can't be read, or a
decision's text failed to load (summaries.record, topic_mail.LLMCheck). A summary that failed its checks is not a
failure, nor is text the mirror says isn't there by nature or policy. A week that looks quiet checks the same first.
Buttondown is faked at topic_mail.core's HTTP helpers, so topic_mail's real send() decides; Claude is mocked."""
import datetime as dt
import json
import sys
from pathlib import Path

import pytest
import topic_mail.core as core
from topic_mail import LLMCheck

from boards_weekly import run, summaries
from boards_weekly.boards import BY_KEY
from boards_weekly.snapshot import BoardWeek

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_summaries import END, GOOD, FakeClaude, fake_build, item, mixed_week, texts_for, week  # noqa: E402

ARGS = ["--end", END.isoformat()]
BOARDS = tuple(BY_KEY[k] for k in ("mspb", "nlrb", "flra"))
REAL_BUILD = run.build


# ---------- summaries.record ----------

def recorded(sm) -> LLMCheck:
    llm = LLMCheck(env=None)
    summaries.record(llm, sm)
    return llm


def test_a_call_still_failing_after_both_passes_is_recorded(monkeypatch):
    monkeypatch.setattr(summaries, "sleep", lambda s: None)
    ws = [week("mspb", [item(n=1), item(n=2)])]
    sm = summaries.summarize(ws, texts_for(ws), ask=FakeClaude(TimeoutError("read timed out")), environ={})
    llm = recorded(sm)
    assert len(llm.failures) == 2 and "TimeoutError" in llm.failures[0]


def test_a_summary_failing_its_checks_is_not_a_failure():
    ws = [week("mspb", [item(n=1)])]
    sm = summaries.summarize(ws, texts_for(ws), ask=FakeClaude(dict(GOOD, quotes=["not in the decision at all, no"])),
                             environ={})
    assert sm["run"]["counts"] == {"failed_checks": 1} and recorded(sm).problems == []


def test_the_cap_leaving_decisions_out_is_recorded():
    ws = [week("mspb", [item(n=i) for i in range(5)])]
    sm = summaries.summarize(ws, texts_for(ws), ask=FakeClaude(GOOD), cap=3, environ={})
    llm = recorded(sm)
    assert llm.failures == [] and llm.capped_items == ["summaries: 2 decisions with text past the cap of 3"]


@pytest.mark.parametrize("why, holds", [
    ("text_unreadable: OSError", True),
    ("text_status: fetch failed: not a PDF (content-type text/html; charset=utf-8)", True),
    ("text_status: extract failed: pdftotext exit 99: Syntax Error", True),
    ("text_status: HTTP 404", True),
    ("text_status: no text layer", False),
    ("text_status: not fetched: robots.txt disallows", False),
    ("text_status: no document link", False),
    ("text_too_short: 120 characters", False),
    ("not_in_text_file", True),   # mirror lag holds (owner, 2026-12-05)
])
def test_only_a_failed_read_fetch_or_extraction_of_the_text_holds(why, holds):
    ws = [week("mspb", [item(n=1)])]
    sm = summaries.summarize(ws, {ws[0].items[0].url: {"text": None, "why": why}}, ask=FakeClaude(GOOD), environ={})
    assert bool(recorded(sm).problems) is holds


# ---------- run.main with topic_mail's real send() ----------

@pytest.fixture
def buttondown(monkeypatch, tmp_path):
    """Buttondown faked under topic_mail's send(); returns the writes. Runs in tmp_path (posts/ is written there)."""
    monkeypatch.chdir(tmp_path)

    class Writes(list):
        existing: list = []
    writes = Writes()
    monkeypatch.setattr(core, "_key", lambda k=None: "k")
    monkeypatch.setattr(core, "topic_tag_id", lambda topic, key=None: "tag_1")
    monkeypatch.setattr(core, "find_edition", lambda topic, edition, key=None: writes.existing)
    monkeypatch.setattr(core, "_get", lambda key, url, params=None: {"id": "em_1", "status": "draft"})
    monkeypatch.setattr(core, "_check_stored", lambda *a: None)

    def write(key, method, url, payload, live=False, ok=(200, 201)):
        writes.append({"status": payload.get("status"), "live": live})
        return {"id": "em_1", "status": "sent" if live else payload.get("status")}
    monkeypatch.setattr(core, "_write", write)
    return writes


def went_out(writes) -> bool:
    return any(w["live"] for w in writes)


def week_run(monkeypatch, tmp_path, claude, key=True, ws=None, unreadable=()):
    """run.main --mode send for a week of mixed_week()'s decisions (or ws), Claude mocked; boards in `unreadable`
    raise when read."""
    if key:
        monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    else:
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(summaries, "sleep", lambda s: None)
    ws = ws if ws is not None else mixed_week()[0]
    fake_build(monkeypatch, ws)

    def board_week(b, s, e):
        if b.key in unreadable:
            raise ConnectionError("hf down")
        return next((w for w in ws if w.board.key == b.key), BoardWeek(b))
    monkeypatch.setattr(run, "board_week", board_week)
    monkeypatch.setattr(summaries, "ask_claude", claude)
    monkeypatch.setattr(run, "build", lambda end, **kw: REAL_BUILD(end, boards=BOARDS, **kw))
    out = tmp_path / "out"
    code = run.main(ARGS + ["--mode", "send", "--out", str(out)])
    meta = json.loads(next(out.glob("*.json")).read_text())
    return code, meta


def posts_written(tmp_path) -> list:
    return list((tmp_path / "posts").rglob("*.md")) if (tmp_path / "posts").exists() else []


def test_every_call_working_sends_and_writes_the_post(monkeypatch, tmp_path, buttondown):
    code, meta = week_run(monkeypatch, tmp_path, FakeClaude(GOOD))
    assert code == 0 and went_out(buttondown) and len(posts_written(tmp_path)) == 1
    assert meta["llm"]["failed"] == 0 and meta["llm"]["problems"] == []


def test_a_failed_summary_call_holds_saves_the_draft_and_writes_no_post(monkeypatch, tmp_path, buttondown, capsys):
    code, meta = week_run(monkeypatch, tmp_path, FakeClaude(ConnectionError("API unreachable")))
    assert code == run.HELD_EXIT == 3
    assert not went_out(buttondown) and [w["status"] for w in buttondown] == ["draft"]
    assert posts_written(tmp_path) == []                           # a held week is never recorded as sent
    assert meta["llm"]["failed"] > 0 and "NOT SENDING" in capsys.readouterr().err


def test_no_api_key_holds(monkeypatch, tmp_path, buttondown):
    claude = FakeClaude(GOOD)
    code, meta = week_run(monkeypatch, tmp_path, claude, key=False)
    assert code == 3 and claude.calls == [] and not went_out(buttondown) and posts_written(tmp_path) == []
    assert "no ANTHROPIC_API_KEY" in meta["llm"]["problems"]


def test_an_unreadable_mirror_holds(monkeypatch, tmp_path, buttondown):
    code, meta = week_run(monkeypatch, tmp_path, FakeClaude(GOOD), unreadable=("flra",))
    assert code == 3 and not went_out(buttondown)
    assert any("mirror flra: ConnectionError" in p for p in meta["llm"]["problems"])


def test_a_quiet_week_with_an_unreadable_mirror_holds_instead_of_exiting_0(monkeypatch, tmp_path, buttondown, capsys):
    code, meta = week_run(monkeypatch, tmp_path, FakeClaude(GOOD), ws=[], unreadable=("mspb",))
    assert meta["quiet"] is True and code == 3 and buttondown == []
    assert "looks quiet" in capsys.readouterr().err


def test_a_quiet_week_with_no_key_holds_and_a_clean_quiet_week_exits_0(monkeypatch, tmp_path, buttondown):
    assert week_run(monkeypatch, tmp_path, FakeClaude(GOOD), ws=[], key=False)[0] == 3
    assert week_run(monkeypatch, tmp_path, FakeClaude(GOOD), ws=[])[0] == 0
    assert buttondown == []


def test_a_rerun_of_a_week_already_sent_exits_0(monkeypatch, tmp_path, buttondown):
    buttondown.existing = [{"id": "em_0", "status": "sent", "absolute_url": "u"}]
    code, _ = week_run(monkeypatch, tmp_path, FakeClaude(ConnectionError("API unreachable")))
    assert code == 0 and buttondown == []


def test_draft_and_dry_run_with_a_failed_call_stay_green(monkeypatch, tmp_path, buttondown):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(summaries, "sleep", lambda s: None)
    ws = mixed_week()[0]
    fake_build(monkeypatch, ws)
    monkeypatch.setattr(summaries, "ask_claude", FakeClaude(ConnectionError("API unreachable")))
    monkeypatch.setattr(run, "build", lambda end, **kw: REAL_BUILD(end, boards=BOARDS, **kw))
    for mode in ("draft", "dry-run"):
        assert run.main(ARGS + ["--mode", mode, "--out", str(tmp_path / mode)]) == 0
    assert [w["status"] for w in buttondown] == ["draft"]
