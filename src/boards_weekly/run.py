"""Build (and optionally send) this topic's weekly email (topic name and wording: text.yaml).

    boards-weekly --mode dry-run --out out/
    boards-weekly --end 2026-11-27T14:00:00Z --mode draft --example --preview-to you@example.com

The week ends at --end (default: the most recent Friday 14:00 UTC at or before now, the scheduled time)
and starts seven days earlier. A decision is in the email when its mirror first had it during that week
(snapshot.py), whatever date the board put on it.

--mode dry-run (default) writes out/<week>.md and out/<week>.json and touches nothing else; draft saves a
checked Buttondown draft; send sends. A week with no new decisions sends nothing. A send goes ahead only if
every board's mirror was refreshed during the week and could be compared (coverage.py; a mirror that began during
the week counts as not checked); otherwise a draft is saved and the
run exits 3 (topic_mail.HELD_EXIT), so the scheduled run goes red. Every board whose mirror wasn't refreshed is
named in the run log (stderr), in out/<week>.json and in the email ("Not checked this week").

Model calls (owner's rule, 2026-12-05; topic_mail.LLMCheck): a send is also held (draft saved, exit 3) when any
summary call failed after its retries, ANTHROPIC_API_KEY is missing, the summary cap left decisions out, a board's
mirror couldn't be read, or more than half of the decisions with a text source have no usable text (missing, or its
fetch or extraction failed; summaries.record). Fewer than that go out as plain lines and are listed in the run's
JSON (`llm.notes`). A week that looks quiet checks the
same problems first, and the boards' coverage: a quiet week with any of them exits 3 via topic_mail.quiet_exit
(there is no draft to save). A rerun of a week already
sent exits 0. out/<week>.json records the check (`llm`).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

from topic_mail import HELD_EXIT, HeldSend, LLMCheck, posts, quiet_exit

from . import coverage, digest, summaries
from .boards import BOARDS
from . import snapshot
from .snapshot import board_week
from .text import TOPIC, t

SLUG = digest.SLUG
SCHEDULE_WEEKDAY, SCHEDULE_HOUR = 4, 14  # Friday 14:00 UTC


def default_end(now: dt.datetime) -> dt.datetime:
    d = now.astimezone(dt.timezone.utc)
    end = d.replace(hour=SCHEDULE_HOUR, minute=0, second=0, microsecond=0) - dt.timedelta(
        days=(d.weekday() - SCHEDULE_WEEKDAY) % 7)
    return end if end <= d else end - dt.timedelta(days=7)


def parse_time(s: str) -> dt.datetime:
    x = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
    return x if x.tzinfo else x.replace(tzinfo=dt.timezone.utc)


def edition(end: dt.datetime) -> str:
    """The Monday of the week the edition ends in (the hub's 'weekly' cadence)."""
    d = end.date()
    return (d - dt.timedelta(days=d.weekday())).isoformat()


PERIOD_KEY = "period"   # the post's front-matter field the hub reads the week from


def add_front_matter(path: Path, key: str, value: str) -> bool:
    """Add `key: "<value>"` (a JSON string, as topic-mail writes subject) to a post's front matter, before its
    closing --- line. A post that already has the key is left as it is (a sent post is what readers got; a rerun
    must not write the key twice, which the hub rejects). True when the line was added."""
    text = path.read_text(encoding="utf-8")
    meta, _ = posts.parse_front_matter(text)
    if key in meta:
        return False
    end = text.find("\n---\n", 3)
    path.write_text(text[:end] + f"\n{key}: {json.dumps(value, ensure_ascii=False)}" + text[end:], encoding="utf-8")
    return True


def prior_summaries(out: Path | None, end: dt.datetime) -> dict:
    """The summaries an earlier run of this week saved in out/ (what a rerun reuses instead of paying again)."""
    f = out / f"{edition(end)}.json" if out else None
    try:
        return json.loads(f.read_text()).get("summaries") or {} if f and f.exists() else {}
    except (OSError, ValueError):
        return {}


def build(end: dt.datetime, boards=BOARDS, out: Path | None = None, llm: LLMCheck | None = None) -> dict:
    """The week's email. llm: the run's topic_mail.LLMCheck; an unreadable mirror and the summaries' failures are
    recorded on it (a new one if not given)."""
    llm = llm if llm is not None else LLMCheck()
    start = end - dt.timedelta(days=7)
    weeks, cov = [], {}
    for b in boards:
        cov[b.key] = coverage.refresh_status(b.gh_repo, b.workflow, start, end)
        if not cov[b.key]["covered"]:
            print(f"WARNING {b.key}: mirror not refreshed this week ({cov[b.key]['reason']}); named in the email "
                  "as not checked", file=sys.stderr)
        try:
            weeks.append(board_week(b, start, end))
        except Exception as exc:  # one unreadable mirror shouldn't stop the others; the email names it
            from .snapshot import BoardWeek
            weeks.append(BoardWeek(b, problem=t("problem_unreadable", error=type(exc).__name__)))
            print(f"{b.key}: {exc!r}", file=sys.stderr)
            llm.source_down(f"mirror {b.key}", exc)   # its decisions would drop out of the email: holds the send
    meta = {
        "topic": TOPIC, "edition": edition(end), "period": digest.period(end), "window_start": start.isoformat(), "window_end": end.isoformat(),
        "boards": {w.board.key: {
            "hf_repo": w.board.hf_repo, "commit": w.commit, "commit_date": w.commit_date,
            "base_commit": w.base_commit, "base_commit_date": w.base_commit_date,
            "text_commit": w.text_commit, "text_commit_date": w.text_commit_date,
            "listed": len(w.items), "backfill": len(w.backfill), "undated": len(w.undated), "typical_week": w.typical, "problem": w.problem,
            "files": [{"path": f.path, "new": len(f.new_keys), "removed": f.removed, "rows_before": f.rows_before,
                       "rows_now": f.rows_now, "rebuilt": f.rebuilt, "new_keys": f.new_keys} for f in w.files],
            "listed_keys": sorted(it.key for it in w.items),
            "coverage": cov[w.board.key]} for w in weeks},
    }
    meta["hf_requests"] = dict(snapshot.CALLS)   # calls made (a download is a few requests); see snapshot.py
    meta["quiet"] = not any(w.items for w in weeks)
    if meta["quiet"]:
        return {"meta": meta, "subject": None, "body": None}
    for w in weeks:
        w.items = digest.collapse(w.items)   # summaries are of the decisions as listed
    sm = summaries.summarize(weeks, summaries.load_texts(weeks), prior=prior_summaries(out, end))
    summaries.record(llm, sm)
    meta["summaries"], meta["summary_run"] = sm["records"], sm["run"]
    text, lead = digest.body(weeks, cov, end, sm["shown"])
    meta["lead"] = {k: (v if k != "items" else [it.key for it in v]) for k, v in lead.items()
                    if k != "summaries"}   # already in meta["summaries"]
    meta["collapsed"] = [{"kept": it.url, "also": it.also} for w in weeks for it in w.items if it.also]
    subj = digest.subject(lead)
    problems = digest.subject_problems(subj, lead)
    if problems:   # never expected: subject() only uses the lead's words; say so and send the name alone
        print(f"WARNING subject {subj!r}: {'; '.join(problems)}; using the name alone", file=sys.stderr)
        meta["subject_problems"] = problems
        subj = digest.subject_name()
    return {"meta": meta, "subject": subj, "body": text}


def uncovered(meta: dict) -> list[str]:
    """The boards the week couldn't vouch for: the refresh workflow didn't run (coverage.py) or the mirror couldn't
    be compared (a problem, e.g. it began during the week). Every board is expected every week."""
    return [f"{k} ({v['coverage'].get('reason') or v.get('problem')})" for k, v in meta["boards"].items()
            if not v["coverage"]["covered"] or v.get("problem")]


def already_sent(ed: str) -> bool:
    """True when Buttondown already has this edition sent or scheduled (topic_mail.find_edition). The scheduled
    rerun a few hours after a successful run checks this before it spends a model call. Any failure to look is
    'no': the build and send() go on and make the same check themselves."""
    try:
        from topic_mail.core import DONE, find_edition
        return any(e.get("status") in DONE for e in find_edition(TOPIC, ed))
    except Exception as exc:
        print(f"could not check whether {ed} was already sent ({type(exc).__name__}); going on", file=sys.stderr)
        return False


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="boards-weekly")
    ap.add_argument("--end", help="end of the week (ISO; default the last Friday 14:00 UTC)")
    ap.add_argument("--mode", choices=["dry-run", "draft", "send"], default="dry-run")
    ap.add_argument("--out", type=Path, default=Path("out"))
    ap.add_argument("--check-buttondown", action="store_true",
                    help="in dry-run, also have topic-mail look up the tag and earlier sends (reads only)")
    ap.add_argument("--preview-to", action="append", default=[],
                    help="with --mode draft: also email a test copy of the draft to this address (repeatable)")
    ap.add_argument("--example", action="store_true",
                    help="label the draft an example (subject and edition), so it never counts as that week's edition")
    a = ap.parse_args(argv)
    if a.preview_to and a.mode != "draft":
        ap.error("--preview-to needs --mode draft (a test copy of a draft, never a send)")
    now = dt.datetime.now(dt.timezone.utc)
    end = parse_time(a.end) if a.end else default_end(now)
    if end > now:
        ap.error(f"--end {end.isoformat()} is in the future; the week would be incomplete")

    if a.mode == "send" and not a.example and already_sent(edition(end)):   # a second run of the week: no model calls
        print(json.dumps({"edition": edition(end), "already_sent": True}))
        print("the week's email has already gone out; nothing to do", file=sys.stderr)
        return 0
    llm = LLMCheck()   # no ANTHROPIC_API_KEY, a failed call, an unreadable mirror, the cap, or most texts missing: holds a send
    e = build(end, out=a.out, llm=llm)
    e["meta"]["llm"] = {**llm.summary(), "problems": llm.problems, "notes": llm.notes}
    a.out.mkdir(parents=True, exist_ok=True)
    stem = a.out / e["meta"]["edition"]
    stem.with_suffix(".json").write_text(json.dumps(e["meta"], indent=2, default=str))
    summary = {b: v["listed"] for b, v in e["meta"]["boards"].items()}
    gaps = uncovered(e["meta"])
    if e["meta"]["quiet"]:
        print(json.dumps({"edition": e["meta"]["edition"], "quiet": True, "listed": summary}))
        # A quiet week is only quiet if every board was checked (coverage) and the mirrors could be read (llm.problems).
        return quiet_exit(llm.problems + [f"board not checked: {g}" for g in gaps], "boards-weekly")
    stem.with_suffix(".md").write_text(e["subject"] + "\n\n" + e["body"] + "\n")
    print(json.dumps({"edition": e["meta"]["edition"], "quiet": False, "listed": summary,
                      "file": str(stem.with_suffix(".md"))}))
    held = a.mode == "send" and bool(gaps)
    if held:   # a held send saves a draft and then fails the run, so someone notices
        print("NOT SENDING, saving a draft instead: board(s) not checked this week: " + "; ".join(gaps), file=sys.stderr)
        a.mode = "draft"
    if a.mode != "dry-run" or a.check_buttondown:
        from topic_mail import send
        subj = (t("example_prefix") if a.example else "") + e["subject"]
        ed = e["meta"]["edition"] + ("-example" if a.example else "")
        try:
            r = send(TOPIC, subj[:250], e["body"], edition=ed, mode=a.mode, preview_to=a.preview_to or None, llm=llm)
        except HeldSend as exc:   # send() saved a draft instead (the reasons are on stderr); no post is written
            r = exc.result
            print(json.dumps({"topic": TOPIC, **{x: r.get(x) for x in ("action", "id", "status", "tag_id")}}))
            if str(r.get("action", "")).startswith("skipped: already sent"):
                print("the week's email has already gone out; nothing to hold", file=sys.stderr)
                return 0
            print("HELD: model calls or mirror reads failed; the send was saved as a draft; failing the run",
                  file=sys.stderr)
            return HELD_EXIT
        print(json.dumps({"topic": TOPIC, **{x: r.get(x) for x in ("action", "id", "status", "tag_id")}}))
        if a.mode == "send" and not a.example and posts.was_sent(r):
            sj, bd, when = posts.sent_copy(r, e["subject"], e["body"])   # on a rerun, what Buttondown actually sent
            p = posts.write_post(Path("."), TOPIC, SLUG, e["meta"]["edition"], sj, bd, sent_at=when)
            add_front_matter(p, PERIOD_KEY, e["meta"]["period"])
            print(json.dumps({"post": str(p)}))
    if held:
        print("HELD: the scheduled send was saved as a draft because a board was not checked; failing the run",
              file=sys.stderr)
        return HELD_EXIT
    return 0


if __name__ == "__main__":
    sys.exit(main())
