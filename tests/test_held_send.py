"""A send held as a draft because no board's mirror was refreshed still saves the draft, then exits 3
(topic_mail.HELD_EXIT) so the scheduled run goes red and the notify job opens an issue. Drafts, dry runs and covered sends exit 0."""
import sys
import types

from boards_weekly import run


def fake(monkeypatch, covered):
    meta = {"edition": "2026-11-23", "quiet": False,
            "boards": {"mspb": {"listed": 1, "coverage": {"covered": covered}}}}
    monkeypatch.setattr(run, "build", lambda end, **kw: {"meta": meta, "subject": "S", "body": "B"})
    modes = []
    tm = types.ModuleType("topic_mail")
    tm.send = lambda topic, subject, body, edition, mode, preview_to, llm=None: modes.append(mode) or {"action": "draft"}
    monkeypatch.setitem(sys.modules, "topic_mail", tm)
    monkeypatch.setattr(run.posts, "was_sent", lambda r: False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")   # without it the run's LLMCheck holds (tests/test_llm_hold.py)
    return modes


ARGS = ["--end", "2026-11-27T14:00:00Z"]


def test_held_send_saves_draft_and_fails(monkeypatch, tmp_path, capsys):
    modes = fake(monkeypatch, covered=False)
    assert run.main(ARGS + ["--mode", "send", "--out", str(tmp_path)]) == 3
    assert modes == ["draft"]
    assert "HELD" in capsys.readouterr().err


def test_draft_dry_run_and_covered_send_stay_green(monkeypatch, tmp_path):
    modes = fake(monkeypatch, covered=False)
    assert run.main(ARGS + ["--mode", "draft", "--out", str(tmp_path)]) == 0
    assert run.main(ARGS + ["--mode", "dry-run", "--out", str(tmp_path)]) == 0
    assert modes == ["draft"]
    modes = fake(monkeypatch, covered=True)
    assert run.main(ARGS + ["--mode", "send", "--out", str(tmp_path)]) == 0
    assert modes == ["send"]


def test_a_second_run_of_a_sent_week_exits_before_building_or_calling_a_model(monkeypatch, tmp_path):
    modes = fake(monkeypatch, covered=True)
    built = []
    monkeypatch.setattr(run, "build", lambda end, **kw: built.append(1))
    monkeypatch.setattr(run, "already_sent", lambda ed: ed == "2026-11-23")   # the Monday of the week ending Fri 11-27
    assert run.main(ARGS + ["--mode", "send", "--out", str(tmp_path)]) == 0
    assert built == [] and modes == []
    monkeypatch.setattr(run, "already_sent", lambda ed: False)
    monkeypatch.setattr(run, "build", lambda end, **kw: {"meta": {"edition": "2026-11-23", "quiet": True, "boards": {}},
                                                       "subject": None, "body": None})
    assert run.main(ARGS + ["--mode", "send", "--out", str(tmp_path)]) == 0   # not sent yet: it builds
