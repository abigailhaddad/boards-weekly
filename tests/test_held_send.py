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


# ---------- silent-failure fixes (2026-12-05) ----------

def fake_two_boards(monkeypatch, quiet, covered_a=True, covered_b=True, problem_b=None):
    meta = {"edition": "2026-11-23", "quiet": quiet, "period": "Nov 20-27",
            "boards": {"mspb": {"listed": 0 if quiet else 1, "problem": None, "coverage": {"covered": covered_a}},
                       "flra": {"listed": 0, "problem": problem_b,
                                "coverage": {"covered": covered_b, "reason": None if covered_b else "its daily refresh is turned off"}}}}
    monkeypatch.setattr(run, "build", lambda end, **kw: {"meta": meta, "subject": "S", "body": "B"})
    modes = []
    tm = types.ModuleType("topic_mail")
    tm.send = lambda topic, subject, body, edition, mode, preview_to, llm=None: modes.append(mode) or {"action": "draft"}
    monkeypatch.setitem(sys.modules, "topic_mail", tm)
    monkeypatch.setattr(run.posts, "was_sent", lambda r: False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    return modes


def test_quiet_week_with_an_uncovered_board_fails_in_every_mode(monkeypatch, tmp_path, capsys):
    fake_two_boards(monkeypatch, quiet=True, covered_b=False)
    for mode in ("dry-run", "draft", "send"):
        assert run.main(ARGS + ["--mode", mode, "--out", str(tmp_path)]) == 3
    err = capsys.readouterr().err
    assert "flra (its daily refresh is turned off)" in err and "HELD" in err


def test_quiet_week_with_every_board_covered_is_green(monkeypatch, tmp_path):
    fake_two_boards(monkeypatch, quiet=True)
    assert run.main(ARGS + ["--mode", "send", "--out", str(tmp_path)]) == 0


def test_one_covered_board_is_not_enough_to_send(monkeypatch, tmp_path, capsys):
    modes = fake_two_boards(monkeypatch, quiet=False, covered_b=False)
    assert run.main(ARGS + ["--mode", "send", "--out", str(tmp_path)]) == 3
    assert modes == ["draft"]   # saved as a draft, naming the uncovered board
    assert "flra (its daily refresh is turned off)" in capsys.readouterr().err


def test_a_mirror_that_began_mid_week_is_not_checked_and_holds(monkeypatch, tmp_path, capsys):
    modes = fake_two_boards(monkeypatch, quiet=False, problem_b="its mirror began during the week")
    assert run.main(ARGS + ["--mode", "send", "--out", str(tmp_path)]) == 3
    assert modes == ["draft"] and "flra (its mirror began during the week)" in capsys.readouterr().err


def test_post_is_the_sent_copy(monkeypatch, tmp_path):
    """A rerun of a week Buttondown already sent writes what Buttondown has, not the rebuilt text."""
    fake_two_boards(monkeypatch, quiet=False)
    tm = sys.modules["topic_mail"]
    tm.send = lambda *a, **k: {"action": "skipped: already sent", "status": "sent", "subject": "Sent subject",
                               "body": "Sent body", "publish_date": "2026-11-27T15:00:00Z"}
    monkeypatch.setattr(run.posts, "was_sent", lambda r: True)
    monkeypatch.chdir(tmp_path)
    assert run.main(ARGS + ["--mode", "send", "--out", str(tmp_path / "out")]) == 0
    post = next((tmp_path / "posts").rglob("*.md")).read_text()
    assert "Sent subject" in post and "Sent body" in post and "\nB\n" not in post


def test_mirror_beginning_inside_the_window_is_not_checked(monkeypatch):
    from boards_weekly import snapshot
    from boards_weekly.boards import BY_KEY
    import datetime as dt
    UTC = dt.timezone.utc
    monkeypatch.setattr(snapshot, "commits", lambda repo: [("c1", dt.datetime(2026, 11, 24, tzinfo=UTC))])
    w = snapshot.board_week(BY_KEY["arb"], dt.datetime(2026, 11, 20, 14, tzinfo=UTC), dt.datetime(2026, 11, 27, 14, tzinfo=UTC))
    assert w.items == [] and "began during the week" in w.problem
