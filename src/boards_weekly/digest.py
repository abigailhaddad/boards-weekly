"""Turn the week's new decisions into the email. Plain code, no model.

The lead is picked by a fixed rule, in this order:

1. a precedential MSPB decision (MSPB issues few, and they bind its judges);
2. an unusually large batch: a board with at least BATCH_MIN listed decisions and at least BATCH_RATIO times its
   typical week (decisions dated in the 26 weeks before the window, divided by 26);
3. a Board-level decision, by tier: CBCA full-Board, HHS DAB Appellate Division, FLRA Authority, DOL ARB,
   NLRB published Board decision;
4. otherwise, the boards with new decisions, named.

Within a tier, the decision with the latest date leads (ties: alphabetical by title); it is not listed again
below. The lead sits under a "Top item" heading (rules 1-3; rule 4 is an opening line with no heading). The
lead has at most one number. Headings have none.

The subject is the topic's name and a short line from the lead (subject()): the lead decision's kind and the kind
of case (never the case name, which names people), the board with the large batch, or the boards with new
decisions. It has no date (the week is `period`, in the run's JSON and the post's front matter) and no number the
lead decision's own text doesn't have (subject_problems()).

Each decision's link text is its short identifier (citation, docket or case number), never its case name.
The notes at the end name, in one place, the boards with no new decisions and the boards that weren't checked
(their mirror didn't refresh this week, or couldn't be read), so no board is left out without a word.
"""
from __future__ import annotations

import datetime as dt
import re
from itertools import groupby

from topic_mail import footer, how_url

from .boards import BOARDS, BY_KEY, Item
from .snapshot import BoardWeek
from .text import TEXT, YAML, t

LATE_DAYS = 7     # a decision dated this many days or more before the window says it was only now first seen
BATCH_MIN = 10
BATCH_RATIO = 3.0
SLUG = "boards"   # this topic on the hub: data-stories.abigailhaddad.com/boards/
FOOTER = footer(how_url(SLUG), YAML["repo_url"], claude=False)   # code only: no Claude text
NUMBER_WORDS = TEXT["number_words"]
TIER_PHRASE = {tier: tuple(p) for tier, p in TEXT["tier_phrase"].items()}  # tier: (one, several)
# Most inboxes show 60-70 characters of a subject on a phone (the same limit as the J&A digest, 2026-11-29).
SUBJECT_MAX_CHARS = 70
# Words a cut subject should not end on (federal-ja-documents render.py).
_DANGLING = frozenset({"a", "an", "and", "or", "of", "the", "for", "on", "in", "to", "at", "by", "with", "under",
                       "after", "from", "as", "its", "their", "while", "amid", "up"})
_MONTH_DAY = re.compile(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? \d{1,2}\b")


def fmt_date(d: dt.date | None, ref: dt.date) -> str:
    if d is None:
        return t("no_date")
    return f"{d:%b} {d.day}" + (f", {d.year}" if d.year != ref.year else "")


def sort_key(it: Item):
    return (it.order, -(it.date.toordinal() if it.date else 0), it.title.lower())


def collapse(items: list[Item]) -> list[Item]:
    """One line per decision. Rows with the same section, title, details and date become one item. This happens
    when a board replaces a decision's file: MSPB re-posted 2026 MSPB 11 as a new PDF and the old address now
    redirects, while the mirror keeps both rows. The link kept is the one whose address sorts last (MSPB's file
    numbers grow, so that is the newer file); the others are recorded in `also` for the run's JSON only."""
    groups: dict[tuple, list[Item]] = {}
    for it in items:
        groups.setdefault((it.board, it.section, it.title, tuple(it.details), it.date), []).append(it)
    out = []
    for g in groups.values():
        g = sorted(g, key=lambda it: it.url, reverse=True)
        g[0].also = [it.url for it in g[1:]]
        out.append(g[0])
    return sorted(out, key=sort_key)


def pick_lead(weeks: list[BoardWeek]) -> dict:
    items = [it for w in weeks for it in w.items]
    tier1 = [it for it in items if it.tier == 1]
    if tier1:
        return {"kind": "tier", "tier": 1, "items": tier1}
    batches = [w for w in weeks if w.typical is not None and len(w.items) >= BATCH_MIN
               and len(w.items) >= BATCH_RATIO * max(w.typical, 1e-9)]
    if batches:
        w = max(batches, key=lambda w: (len(w.items) / max(w.typical, 1e-9), w.board.key))
        return {"kind": "batch", "board": w.board.key, "ratio": len(w.items) / max(w.typical, 1e-9)}
    for tier in (2, 3, 4, 5, 6):
        found = [it for it in items if it.tier == tier]
        if found:
            return {"kind": "tier", "tier": tier, "items": found}
    return {"kind": "list", "boards": [w.board.key for w in weeks if w.items]}


def lead_top(lead: dict) -> Item | None:
    """The decision the lead names: the latest in its tier (ties: alphabetical by title)."""
    if lead["kind"] != "tier":
        return None
    return sorted(lead["items"], key=lambda it: (-(it.date.toordinal() if it.date else 0), it.title.lower()))[0]


def cite_of(it: Item) -> str:
    return it.cite or t("link_fallback")


def named(it: Item) -> str:
    """'Case name, [short identifier](url)'; just the link when the name is the identifier."""
    link = f"[{cite_of(it)}]({it.url})"
    return link if not it.title or it.title == cite_of(it) else f"{it.title}, {link}"


def lead_text(lead: dict, ref: dt.date) -> str:
    if lead["kind"] == "tier":
        top = lead_top(lead)
        one, several = TIER_PHRASE[lead["tier"]]
        about = t("lead_about", about=", ".join(top.about)) if top.about else ""
        if len(lead["items"]) == 1:
            return t("lead_one", phrase=one, decision=named(top), about=about)
        n = NUMBER_WORDS.get(len(lead["items"]), str(len(lead["items"])))
        return t("lead_several", n=n, phrase=several, decision=named(top), about=about)
    if lead["kind"] == "batch":
        b = BY_KEY[lead["board"]]
        r = lead["ratio"]
        times = t("batch_about", n=NUMBER_WORDS.get(round(r), str(round(r)))) if r < 9.5 else t("batch_many")
        return t("lead_batch", board=b.name, times=times)
    names = [t("the_board", name=BY_KEY[k].name) for k in lead["boards"]]
    if not names:
        return ""
    listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + TEXT["and"] + names[-1]
    return t("lead_list", boards=listed)


def line(it: Item, ref: dt.date, start: dt.date | None = None) -> str:
    """start: the window's first day; a decision dated LATE_DAYS or more before it says it was only now seen."""
    det = ", ".join(d for d in it.details if d != it.cite)
    when = fmt_date(it.date, ref)
    if start and it.date and (start - it.date).days >= LATE_DAYS:
        when = t("late_date", date=when)
    return f"- {named(it)}" + (f", {det}" if det else "") + f" ({when})"


def body(weeks: list[BoardWeek], coverage: dict, end: dt.datetime) -> tuple[str, dict]:
    ref = end.date()
    start = (end - dt.timedelta(days=7)).date()
    for w in weeks:
        w.items = collapse(w.items)
    shown = [w for w in weeks if w.items]
    lead = pick_lead(shown)
    # "Top item" heads a lead that is one decision or one board's batch; a lead that only names the boards with
    # new decisions is an opening line, not an item, so it gets no heading.
    parts = ([t("top_item")] if lead["kind"] in ("tier", "batch") else []) + [lead_text(lead, ref)]
    top = lead_top(lead)
    first = lead.get("board") or (top.board if top else None)
    order = sorted(shown, key=lambda w: (w.board.key != first, [b.key for b in BOARDS].index(w.board.key)))
    for w in order:
        b = w.board
        rest = [it for it in w.items if it is not top]   # the lead's decision isn't listed again
        if not rest:
            continue
        parts.append(f"## {b.name}")
        items = sorted(rest, key=lambda it: ([s for s in section_order(rest)].index(it.section), sort_key(it)))
        for section, group in groupby(items, key=lambda it: it.section):
            group = list(group)
            # The blank line matters: Buttondown runs a list into the line above it when there is none, so the
            # Dec 4 email showed each board's decisions as one paragraph joined by " - ".
            sec = [f"*{section}*", ""]
            sec += [line(it, ref, start) for it in group[:b.cap]]
            if len(group) > b.cap:
                sec.append(t("more_line", n=len(group) - b.cap, url=b.listing_url))
            parts.append("\n".join(sec))
    notes = []
    back = [(w.board.short, len(w.backfill)) for w in weeks if w.backfill]
    if back:
        notes.append(t("note_backfill", items=", ".join(f"{s} {n}" for s, n in back)))
    rebuilt = [w.board.short for w in weeks if any(f.rebuilt for f in w.files)]
    if rebuilt:
        notes.append(t("note_rebuilt", boards=", ".join(rebuilt)))
    unchecked = {k for k, c in coverage.items() if not c["covered"]} | {w.board.key for w in weeks if w.problem}
    none = [t("the_board", name=w.board.name) for w in weeks if not w.items and w.board.key not in unchecked]
    if none:
        notes.append(t("note_no_decisions", boards=none[0] if len(none) == 1
                       else ", ".join(none[:-1]) + TEXT["and"] + none[-1]))
    gaps = [f"{BY_KEY[k].name} ({c['reason']})" for k, c in coverage.items() if not c["covered"]]
    gaps += [f"{w.board.name} ({w.problem})" for w in weeks if w.problem]
    if gaps:
        notes.append(t("note_not_covered", gaps="; ".join(gaps)))
    if notes:
        parts.append("\n\n".join(notes))
    parts.append(FOOTER)
    return "\n\n".join(p for p in parts if p), lead


def section_order(items: list[Item]) -> list[str]:
    seen = []
    for it in sorted(items, key=sort_key):
        if it.section not in seen:
            seen.append(it.section)
    return seen


def period(end: dt.datetime) -> str:
    """'Week ending Nov 27': the week the edition covers (the run's JSON and the post's front matter)."""
    d = end.date()
    return t("period", date=f"{d:%b} {d.day}")


def cut_at_word(s: str, n: int) -> str:
    """s cut at a word boundary to at most n characters, with no ellipsis and no small word or punctuation left
    dangling at the cut."""
    s = " ".join(s.split())
    if len(s) <= n:
        return s
    head = s[:n + 1]   # a space right after the n-th character still ends a whole word
    words = head.rsplit(" ", 1)[0].split() if " " in head else []
    while words and (words[-1].lower().strip(",;:") in _DANGLING or words[-1] in {"—", "-", "–"}):
        words.pop()
    return " ".join(words).rstrip(",;:—–-")


def subject_name() -> str:
    """The subject when there is no lead to describe: the topic's readable name alone."""
    return TEXT["subject_name"]


def subject_room() -> int:
    """Characters left for the line after 'Board decisions: '."""
    return SUBJECT_MAX_CHARS - len(t("subject", name=subject_name(), top=""))


def subject_options(lead: dict | None) -> list[str]:
    """What the subject may say after the name, longest first, all from words the lead shows."""
    if not lead:
        return []
    if lead["kind"] == "tier":
        top = lead_top(lead)
        label = TEXT["subject_tier"][lead["tier"]]
        kind = TEXT["subject_kinds"].get(top.about[0]) if top.about else None
        return ([t("subject_kind", label=label, kind=kind)] if kind else []) + [label]
    if lead["kind"] == "batch":
        return [t("subject_batch", board=BY_KEY[lead["board"]].short)]
    names = [BY_KEY[k].short for k in lead["boards"]]
    if not names:
        return []
    listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + TEXT["and"] + names[-1]
    return [t("subject_list", boards=listed), TEXT["subject_list_long"]]


def subject(lead: dict | None) -> str:
    """'Board decisions: precedential MSPB decision on adverse action appeal': the first option that fits
    SUBJECT_MAX_CHARS; with no lead, the name alone."""
    room = subject_room()
    opts = subject_options(lead)
    if not opts:
        return subject_name()
    top = next((o for o in opts if len(o) <= room), None) or cut_at_word(opts[-1], room)
    return t("subject", name=subject_name(), top=top) if top else subject_name()


def subject_problems(subj: str, lead: dict | None) -> list[str]:
    """Problems with a subject (empty = fine): longer than SUBJECT_MAX_CHARS, a date, or a number that isn't in the
    lead decision's own case name or citation (a subject has no counts)."""
    out = []
    if len(subj) > SUBJECT_MAX_CHARS:
        out.append(f"longer than {SUBJECT_MAX_CHARS} characters ({len(subj)})")
    if _MONTH_DAY.search(subj):
        out.append(f"has a date: {subj!r}")
    top = lead_top(lead) if lead else None
    allowed = set(re.findall(r"\d+", f"{top.title} {top.cite}")) if top else set()
    extra = [n for n in re.findall(r"\d+", subj) if n not in allowed]
    if extra:
        out.append(f"has a number not in the lead decision's text ({', '.join(extra)}): {subj!r}")
    return out
