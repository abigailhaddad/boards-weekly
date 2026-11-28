import datetime as dt

import pandas as pd

from boards_weekly import snapshot
from boards_weekly.boards import BY_KEY

UTC = dt.timezone.utc
START, END = dt.datetime(2026, 11, 20, 14, tzinfo=UTC), dt.datetime(2026, 11, 27, 14, tzinfo=UTC)


def arb_df(ids, date="2026-11-20"):
    return pd.DataFrame([{"decision_id": i, "decision_date": dt.date.fromisoformat(date if not i.startswith("old") else "2019-01-01"),
                          "issued_by": "ARB", "decision_title": "Decision and Order", "case_name": f"{i} v. Co",
                          "arb_numbers": "2026-0001", "program": "STA", "url": f"https://dol.gov/{i}"} for i in ids])


def patch(monkeypatch, before, now):
    monkeypatch.setattr(snapshot, "commits", lambda repo: [("c2", dt.datetime(2026, 11, 24, tzinfo=UTC)),
                                                           ("c1", dt.datetime(2026, 11, 16, tzinfo=UTC))])
    monkeypatch.setattr(snapshot, "file_exists", lambda repo, rev, path: True)
    monkeypatch.setattr(snapshot, "read", lambda repo, rev, path, cols: (now if rev == "c2" else before)[cols])


def test_new_and_backfill(monkeypatch):
    patch(monkeypatch, arb_df(["a", "b"]), arb_df(["a", "b", "c", "old1"]))
    w = snapshot.board_week(BY_KEY["arb"], START, END)
    assert [i.key for i in w.items] == ["c"] and [i.key for i in w.backfill] == ["old1"]
    assert (w.base_commit, w.commit) == ("c1", "c2")


def test_rebuilt_file_lists_nothing(monkeypatch):
    patch(monkeypatch, arb_df([f"x{i}" for i in range(100)]), arb_df([f"y{i}" for i in range(100)]))
    w = snapshot.board_week(BY_KEY["arb"], START, END)
    assert w.items == [] and w.files[0].rebuilt and w.files[0].removed == 100


def test_file_missing_at_start_with_its_whole_history_is_rebuilt(monkeypatch):
    """A mirror that comes back (FLRA, 2026-11-28) with a file that wasn't there at the start must not list
    its whole history as new."""
    ids = [f"h{i}" for i in range(snapshot.REBUILD_MAX + 1)]
    patch(monkeypatch, arb_df([]), arb_df(ids))
    monkeypatch.setattr(snapshot, "file_exists", lambda repo, rev, path: rev == "c2")
    w = snapshot.board_week(BY_KEY["arb"], START, END)
    assert w.items == [] and w.files[0].rebuilt and w.files[0].rows_before == 0


def test_new_file_with_a_few_rows_is_listed(monkeypatch):
    patch(monkeypatch, arb_df([]), arb_df(["a", "b"]))
    monkeypatch.setattr(snapshot, "file_exists", lambda repo, rev, path: rev == "c2")
    w = snapshot.board_week(BY_KEY["arb"], START, END)
    assert [i.key for i in w.items] == ["a", "b"] and not w.files[0].rebuilt


def test_no_commit_in_window(monkeypatch):
    monkeypatch.setattr(snapshot, "commits", lambda repo: [("c1", dt.datetime(2026, 11, 16, tzinfo=UTC))])
    w = snapshot.board_week(BY_KEY["arb"], START, END)
    assert w.items == [] and w.commit == w.base_commit == "c1"
