"""Turn the week's new decisions into the email. Plain code, no model.

The lead is picked by a fixed rule, in this order:

1. a precedential MSPB decision (MSPB issues few, and they bind its judges);
2. an unusually large batch: a board with at least BATCH_MIN listed decisions and at least BATCH_RATIO times its
   typical week (decisions dated in the 26 weeks before the window, divided by 26);
3. a Board-level decision, by tier: CBCA full-Board, HHS DAB Appellate Division, FLRA Authority, DOL ARB,
   NLRB published Board decision;
4. otherwise, the boards with new decisions, named.

Within a tier, the decision with the latest date leads (ties: alphabetical by title). The lead has at most one
number. Subjects and headings have none.
"""
from __future__ import annotations

import datetime as dt
from itertools import groupby

from .boards import BOARDS, BY_KEY, Item
from .snapshot import BoardWeek

BATCH_MIN = 10
BATCH_RATIO = 3.0
HUB = "https://data-stories.abigailhaddad.com/boards/"
REPO = "https://github.com/abigailhaddad/boards-weekly"
FOOTER = f"[How this is made]({HUB}#how) · [Code]({REPO})"
NUMBER_WORDS = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine"}

TIER_PHRASE = {  # tier: (one, several)
    1: ("a precedential decision from the Merit Systems Protection Board",
        "precedential decisions from the Merit Systems Protection Board, including"),
    2: ("a full-Board decision from the Civilian Board of Contract Appeals",
        "full-Board decisions from the Civilian Board of Contract Appeals, including"),
    3: ("a decision of the HHS Departmental Appeals Board's Appellate Division",
        "decisions of the HHS Departmental Appeals Board's Appellate Division, including"),
    4: ("an FLRA Authority decision", "FLRA Authority decisions, including"),
    5: ("a decision of the Labor Department's Administrative Review Board",
        "decisions of the Labor Department's Administrative Review Board, including"),
    6: ("a published NLRB Board decision", "published NLRB Board decisions, including"),
}


def fmt_date(d: dt.date | None, ref: dt.date) -> str:
    if d is None:
        return "date not given"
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
        t = [it for it in items if it.tier == tier]
        if t:
            return {"kind": "tier", "tier": tier, "items": t}
    return {"kind": "list", "boards": [w.board.key for w in weeks if w.items]}


def lead_text(lead: dict, ref: dt.date) -> str:
    if lead["kind"] == "tier":
        its = sorted(lead["items"], key=lambda it: (-(it.date.toordinal() if it.date else 0), it.title.lower()))
        top = its[0]
        one, several = TIER_PHRASE[lead["tier"]]
        cite = f", {top.details[0]}" if top.details else ""
        if len(its) == 1:
            return f"New this week: {one}, [{top.title}]({top.url}){cite}."
        n = NUMBER_WORDS.get(len(its), str(len(its)))
        return f"New this week: {n} {several} [{top.title}]({top.url}){cite}."
    if lead["kind"] == "batch":
        b = BY_KEY[lead["board"]]
        r = lead["ratio"]
        times = f"about {NUMBER_WORDS.get(round(r), str(round(r)))} times" if r < 9.5 else "many times"
        return f"More decisions than usual from the {b.name} this week, {times} a typical week."
    names = ["the " + BY_KEY[k].name for k in lead["boards"]]
    if not names:
        return ""
    listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return f"New this week: decisions from {listed}."


def line(it: Item, ref: dt.date) -> str:
    det = ", ".join(it.details)
    return f"- [{it.title}]({it.url})" + (f", {det}" if det else "") + f" ({fmt_date(it.date, ref)})"


def body(weeks: list[BoardWeek], coverage: dict, end: dt.datetime) -> tuple[str, dict]:
    ref = end.date()
    for w in weeks:
        w.items = collapse(w.items)
    shown = [w for w in weeks if w.items]
    lead = pick_lead(shown)
    parts = [lead_text(lead, ref)]
    first = lead.get("board") or (lead["items"][0].board if lead["kind"] == "tier" else None)
    order = sorted(shown, key=lambda w: (w.board.key != first, [b.key for b in BOARDS].index(w.board.key)))
    for w in order:
        b = w.board
        parts.append(f"**{b.name}**")
        items = sorted(w.items, key=lambda it: ([s for s in section_order(w.items)].index(it.section), sort_key(it)))
        for section, group in groupby(items, key=lambda it: it.section):
            group = list(group)
            sec = [f"*{section}*"]
            sec += [line(it, ref) for it in group[:b.cap]]
            if len(group) > b.cap:
                sec.append(f"- Plus {len(group) - b.cap} more: [the board's list]({b.listing_url})")
            parts.append("\n".join(sec))
    notes = []
    back = [(w.board.short, len(w.backfill)) for w in weeks if w.backfill]
    if back:
        notes.append("Also added to the mirrors this week but dated more than a year earlier, so not listed: "
                     + ", ".join(f"{s} {n}" for s, n in back) + ".")
    rebuilt = [w.board.short for w in weeks if any(f.rebuilt for f in w.files)]
    if rebuilt:
        notes.append("Rebuilt this week, so new decisions aren't listed: " + ", ".join(rebuilt) + ".")
    gaps = [f"{BY_KEY[k].name} ({c['reason']})" for k, c in coverage.items() if not c["covered"]]
    gaps += [f"{w.board.name} ({w.problem})" for w in weeks if w.problem]
    if gaps:
        notes.append("Not covered this week: " + "; ".join(gaps) + ".")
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


def subject(end: dt.datetime) -> str:
    d = end.date()
    return f"Board decisions: week ending {d:%b} {d.day}"
