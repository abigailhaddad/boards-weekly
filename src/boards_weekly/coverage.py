"""Was each mirror actually refreshed during the window?

A board with no new decisions in the email could mean the board issued none, or that its mirror stopped
updating. The mirrors upload only when they find something, so their commit history can't tell those apart.
The refresh workflow's run history can: a board counts as covered when its refresh workflow is enabled and
had a successful run that finished inside the window. Otherwise the email names it under "Not covered this
week" with the reason (except a board marked quiet_when_stale, FLRA, which the email doesn't mention; the run
log does), and its new decisions (if any slipped in) are still listed.

Reads the public GitHub API. GITHUB_TOKEN, if set, raises the rate limit; it's never printed.
"""
from __future__ import annotations

import datetime as dt
import os

import requests

from .text import t

API = "https://api.github.com"


def _get(url: str, params: dict | None = None) -> dict:
    h = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    tok = os.environ.get("GITHUB_TOKEN", "").strip()
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    r = requests.get(url, headers=h, params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def parse_time(s: str | None) -> dt.datetime | None:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def refresh_status(gh_repo: str, workflow: str, start: dt.datetime, end: dt.datetime) -> dict:
    """{'covered': bool, 'state': ..., 'last_success': iso or None, 'reason': str or None}."""
    try:
        wf = _get(f"{API}/repos/{gh_repo}/actions/workflows/{workflow}")
        runs = _get(f"{API}/repos/{gh_repo}/actions/workflows/{workflow}/runs",
                    {"status": "success", "per_page": 100, "created": f"<={end.strftime('%Y-%m-%dT%H:%M:%SZ')}"})
    except requests.RequestException as exc:
        return {"covered": False, "state": None, "last_success": None,
                "reason": t("reason_unreadable", error=type(exc).__name__)}
    finished = [x for x in (parse_time(r.get("updated_at")) for r in runs.get("workflow_runs", [])) if x and x <= end]
    last = max(finished) if finished else None
    out = {"state": wf.get("state"), "last_success": last.isoformat() if last else None}
    if wf.get("state") != "active":
        out |= {"covered": False, "reason": t("reason_off")}
    elif last is None or last < start:
        out |= {"covered": False, "reason": t("reason_failed")}
    else:
        out |= {"covered": True, "reason": None}
    if not out["covered"] and last:
        out["reason"] += t("reason_last_success", date=f"{last:%b} {last.day}")
    return out
