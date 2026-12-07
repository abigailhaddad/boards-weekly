"""Which decisions each mirror first had during the window.

A decision is new this week when its identifying column is in the mirror's newest Hugging Face commit at or
before the end of the window and was not in the newest commit at or before the start. The mirrors commit only
when a refresh finds something, so the commit history is the record of when each decision was first seen.
Consecutive windows share a boundary, so a decision is counted in exactly one week.

Two guards keep a rebuilt or backfilled mirror from flooding an email:

- if decisions disappeared from a file (more than REBUILD_SHARE of the earlier file) or the file grew by more
  than REBUILD_MAX rows (including a file that wasn't there at the start), the file is treated as rebuilt:
  nothing from it is listed, and the email says so;
- a new decision dated more than BACKFILL_DAYS before the window starts is a backfill, not news: it is counted
  in the email's one-line note on older additions, not listed;
- a new decision with no date can't be told from an old one (2026-12-07: MSPB decisions from 1981 and 1987 arrived
  undated and led a draft as new), so it is not listed as new either: the email links it in a note of its own.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import pandas as pd
from huggingface_hub import HfApi, hf_hub_download

from .boards import Board, Item
from .text import t as text

REBUILD_SHARE = 0.02
REBUILD_MAX = 500
BACKFILL_DAYS = 365
TYPICAL_WEEKS = 26   # "a typical week" = decisions dated in the 26 weeks before the window, divided by 26


@dataclass
class FileDiff:
    path: str
    new_keys: list[str] = field(default_factory=list)
    removed: int = 0
    rows_now: int = 0
    rows_before: int = 0
    rebuilt: bool = False


@dataclass
class BoardWeek:
    board: Board
    commit: str | None = None          # newest commit at or before the window's end
    commit_date: str | None = None
    base_commit: str | None = None     # newest commit at or before the window's start
    base_commit_date: str | None = None
    text_commit: str | None = None     # newest commit when the run read the mirror: decision text is read here,
    text_commit_date: str | None = None   # since text often lands in a later commit than the decision's row
    items: list[Item] = field(default_factory=list)       # listed
    backfill: list[Item] = field(default_factory=list)    # new to the mirror but dated long before
    undated: list[Item] = field(default_factory=list)     # new to the mirror with no date
    files: list[FileDiff] = field(default_factory=list)
    problem: str | None = None         # why this board couldn't be read, if it couldn't
    typical: float | None = 0.0        # decisions per week, dated in the TYPICAL_WEEKS before the window


def commits(repo: str) -> list[tuple[str, dt.datetime]]:
    """(commit id, time) newest first."""
    CALLS["commits"] += 1
    return [(c.commit_id, c.created_at) for c in HfApi(token=False).list_repo_commits(repo, repo_type="dataset")]


def at_or_before(cs: list[tuple[str, dt.datetime]], t: dt.datetime) -> tuple[str, dt.datetime] | None:
    for cid, when in cs:  # newest first
        if when <= t:
            return cid, when
    return None


CALLS = {"commits": 0, "file_lists": 0, "downloads": 0}   # Hugging Face requests this run made, for the run's log
_FILES: dict[tuple[str, str], frozenset[str]] = {}


def local_file(repo: str, rev: str, path: str) -> str:
    """The whole file, downloaded once (hf_hub_download caches it on disk by revision): never range requests, which
    Hugging Face counts one by one against the account's rate limit."""
    CALLS["downloads"] += 1
    return hf_hub_download(repo, path, repo_type="dataset", revision=rev)


def read(repo: str, rev: str, path: str, columns: list[str]) -> pd.DataFrame:
    return pd.read_parquet(local_file(repo, rev, path), columns=columns)


def file_exists(repo: str, rev: str, path: str) -> bool:
    """One listing of the repo's files per (repo, revision), kept for the run."""
    if (repo, rev) not in _FILES:
        CALLS["file_lists"] += 1
        _FILES[(repo, rev)] = frozenset(HfApi(token=False).list_repo_files(repo, repo_type="dataset", revision=rev))
    return path in _FILES[(repo, rev)]


def board_week(board: Board, start: dt.datetime, end: dt.datetime) -> BoardWeek:
    bw = BoardWeek(board)
    cs = commits(board.hf_repo)
    cur, base = at_or_before(cs, end), at_or_before(cs, start)
    if cur is None:
        bw.problem = "the mirror has no data from before the end of the week"
        return bw
    bw.commit, bw.commit_date = cur[0], cur[1].isoformat()
    bw.text_commit, bw.text_commit_date = cs[0][0], cs[0][1].isoformat()
    if base is not None:
        bw.base_commit, bw.base_commit_date = base[0], base[1].isoformat()
    if base is None:
        bw.problem = text("problem_new_mirror")   # "not checked", not "no new decisions": nothing to compare with
    if base is None or base[0] == cur[0]:
        bw.typical = None  # not computed (nothing to compare it with)
        return bw  # nothing committed during the window (or the mirror began during it: see run.py)
    cutoff = (start - dt.timedelta(days=BACKFILL_DAYS)).date()
    for src in board.sources:
        if not file_exists(board.hf_repo, cur[0], src.path):
            continue
        now = read(board.hf_repo, cur[0], src.path, list(src.columns))
        before_keys = set(read(board.hf_repo, base[0], src.path, [src.key])[src.key]) \
            if file_exists(board.hf_repo, base[0], src.path) else set()
        now_keys = set(now[src.key])
        dates = pd.to_datetime(now[src.date], errors="coerce").dt.date
        lo = (start - dt.timedelta(weeks=TYPICAL_WEEKS)).date()
        bw.typical += float(((dates >= lo) & (dates < start.date())).sum()) / TYPICAL_WEEKS
        fd = FileDiff(src.path, rows_now=len(now), rows_before=len(before_keys),
                      removed=len(before_keys - now_keys))
        new = now[~now[src.key].isin(before_keys)]
        fd.new_keys = sorted(map(str, new[src.key]))
        # A file missing at the start of the window counts too: a mirror that returns with its whole history in
        # a new file would otherwise list every decision as new.
        fd.rebuilt = fd.removed > REBUILD_SHARE * len(before_keys) or len(new) > REBUILD_MAX
        bw.files.append(fd)
        if fd.rebuilt:
            continue
        for it in src.to_items(new):
            (bw.undated if it.date is None else bw.backfill if it.date < cutoff else bw.items).append(it)
    return bw
