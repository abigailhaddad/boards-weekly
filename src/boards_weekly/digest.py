"""Turn the week's new decisions into the email. Plain code, and the summaries Claude wrote (summaries.py), each
shown only if its checks passed; without any, the email is code only.

The lead is picked by a fixed rule, in this order:

1. a precedential MSPB decision (MSPB issues few, and they bind its judges);
2. a Board-level decision, by tier: CBCA full-Board, HHS DAB Appellate Division, FLRA Authority, DOL ARB,
   NLRB published Board decision. The first tier with a decision whose summary says it isn't routine; only when no
   tier has one, the first tier with any decision;
3. with no such decision, an unusually large batch: a board with at least BATCH_MIN listed decisions and at least
   BATCH_RATIO times its typical week (decisions dated in the 26 weeks before the window, divided by 26). Until 2027 a
   batch came second, and the Dec 25, 2026 email opened with "More decisions than usual", over every case in it;
4. otherwise, the boards with new decisions, named.

Within a tier, a decision whose summary says it isn't routine leads, an employee or union win or a remand first;
then the latest date (ties: alphabetical by title). It is not listed again below.
The lead sits under a "Top item" heading (rules 1-3; rule 4 is an opening line with no heading). The lead has at most one number. Headings have none.

The subject is the topic's name and a short line from the lead (subject()): the lead decision's kind and the kind
of case (never the case name, which names people), the board with the large batch, or the boards with new
decisions. It has no date (the week is `period`, in the run's JSON and the post's front matter) and no number the
lead decision's own text doesn't have (subject_problems()).

Below the lead, the body has three parts, most important first (group_of): Board-level decisions (those with a lead
tier), the boards' other decisions, and administrative law judge decisions. Within a part, boards keep their usual
order (the lead's board first) and each board's section has an italic line. In a section, COLLAPSE_MIN or more
decisions sharing every detail but their number are one line (section_lines), after the decisions that differ.

Each decision's link text is its short identifier (citation, docket or case number), never its case name.
With summaries (body(..., summaries)), the body is: the lead (its summary when it has one), "Worth knowing"
(decisions that aren't routine, what and why; employee and union wins and remands first), "Also decided" (routine
ones, one sentence each, by board), then every decision without a summary as the plain lines above, under one
heading. The footer says Claude wrote part of the email only when a summary is shown.

The notes at the end name, in one place, the boards with no new decisions and the boards that weren't checked
(their mirror didn't refresh this week, or couldn't be read), so no board is left out without a word.
"""
from __future__ import annotations

import datetime as dt
import re

from topic_mail import footer, how_url

from .boards import BOARDS, BY_KEY, Item
from .snapshot import BoardWeek
from .text import TEXT, YAML, t

COLLAPSE_MIN = 3  # this many decisions alike (section_lines) become one line
UNDATED_CAP = 10  # most undated decisions linked in their note; it says how many of how many when cut
LATE_DAYS = 7     # a decision dated this many days or more before the window says it was only now first seen
BATCH_MIN = 10
BATCH_RATIO = 3.0
SLUG = "boards"   # this topic on the hub: data-stories.abigailhaddad.com/boards/
def footer_line(claude: bool) -> str:
    return footer(how_url(SLUG), YAML["repo_url"], claude=claude)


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


def pick_lead(weeks: list[BoardWeek], summaries: dict | None = None) -> dict:
    """The lead by the module note's rule. Without summaries (before they are written, or when none passed its checks)
    no decision is known to be more than routine, and the first tier with a decision leads."""
    sums = summaries or {}
    items = [it for w in weeks for it in w.items]
    tier1 = [it for it in items if it.tier == 1]
    if tier1:
        return {"kind": "tier", "tier": 1, "items": tier1}
    tiers = [(tier, found) for tier in (2, 3, 4, 5, 6) if (found := [it for it in items if it.tier == tier])]
    # the Dec 25, 2026 week's one DAB appellate ruling denied a second request to lower a fine; the whistleblower remand
    # (ARB, the next tier down) is the news
    notable = [(n, xs) for n, xs in tiers if any(it.url in sums and not sums[it.url]["routine"] for it in xs)]
    for tier, found in (notable or tiers)[:1]:
        return {"kind": "tier", "tier": tier, "items": found}
    batches = [w for w in weeks if w.typical is not None and len(w.items) >= BATCH_MIN
               and len(w.items) >= BATCH_RATIO * max(w.typical, 1e-9)]
    if batches:
        w = max(batches, key=lambda w: (len(w.items) / max(w.typical, 1e-9), w.board.key))
        return {"kind": "batch", "board": w.board.key, "ratio": len(w.items) / max(w.typical, 1e-9)}
    return {"kind": "list", "boards": [w.board.key for w in weeks if w.items]}


def lead_top(lead: dict) -> Item | None:
    """The decision the lead names (the module note's order). body() puts the week's summaries in the lead, so the
    subject and the email name the same one; before there are any, it is the latest in its tier."""
    if lead["kind"] != "tier":
        return None
    sums = lead.get("summaries") or {}

    def weight(it: Item) -> int:
        s = sums.get(it.url)
        return 2 if not s or s["routine"] else 0 if s["side"] in WIN_SIDES else 1
    return sorted(lead["items"], key=lambda it: (weight(it), -(it.date.toordinal() if it.date else 0), it.title.lower()))[0]


def cite_of(it: Item) -> str:
    return it.cite or t("link_fallback")


def named(it: Item) -> str:
    """'Case name, [short identifier](url)'; just the link when the name is the identifier."""
    link = f"[{cite_of(it)}]({it.url})"
    return link if not it.title or it.title == cite_of(it) else f"{it.title}, {link}"


def decision_ref(it: Item) -> str:
    """'**Case name**, [identifier](url)'; just the link when the name is the identifier."""
    if not it.title or it.title == cite_of(it):
        return t("decision_link", cite=cite_of(it), url=it.url)
    return t("decision_bold", title=it.title, cite=cite_of(it), url=it.url)


def lead_text(lead: dict, ref: dt.date, summaries: dict | None = None) -> str:
    if lead["kind"] == "tier":
        top = lead_top(lead)
        one, several = TIER_PHRASE[lead["tier"]]
        s = (summaries or {}).get(top.url)
        if s:
            what = dict(what=s["what_happened"], crux=s["crux"], decision=decision_ref(top))
            if len(lead["items"]) == 1:
                return t("lead_one_summary", phrase=one, **what)
            n = NUMBER_WORDS.get(len(lead["items"]), str(len(lead["items"])))
            return t("lead_several_summary", n=n, phrase=several, **what)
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


def when(it: Item, ref: dt.date, start: dt.date | None = None) -> str:
    """The decision's date; start is the window's first day, and a decision dated LATE_DAYS or more before it says
    it was only now seen."""
    d = fmt_date(it.date, ref)
    return t("late_date", date=d) if start and it.date and (start - it.date).days >= LATE_DAYS else d


def line(it: Item, ref: dt.date, start: dt.date | None = None) -> str:
    det = ", ".join(d for d in it.details if d != it.cite)
    return f"- {named(it)}" + (f", {det}" if det else "") + f" ({when(it, ref, start)})"


GROUPS = ("board", "other", "alj")
WIN_SIDES = {"employee or union", "sent back for more proceedings"}   # listed first under "Worth knowing"
ALJ_SECTIONS = {TEXT["nlrb_sections"]["alj"], TEXT["dab_sections"]["alj"]}


def group_of(it: Item) -> str:
    """Which part of the body a decision goes in: a decision with a lead tier is the board's own (precedential,
    published, full-Board, Appellate Division, Authority, ARB); an administrative law judge's; or any other."""
    if it.tier is not None:
        return "board"
    return "alj" if it.section in ALJ_SECTIONS else "other"


def shared(it: Item) -> tuple:
    """What a decision has in common with others like it: every detail but its own number."""
    return (it.section, tuple(d for d in it.details if d != it.cite))


def many_line(group: list[Item], ref: dt.date, start: dt.date | None) -> str:
    what = ", ".join(shared(group[0])[1])
    cases = TEXT["many_sep"].join(t("many_case", decision=named(it), date=when(it, ref, start)) for it in group)
    return t("many_line", what=what[:1].upper() + what[1:], n=len(group), cases=cases)


def section_lines(group: list[Item], b, ref: dt.date, start: dt.date | None) -> list[str]:
    """One section's lines. Decisions alike in every detail but their number (shared), when there are COLLAPSE_MIN
    or more, are one line; the decisions that differ come first, in their usual order, then the alike groups, the
    largest first. At most b.cap lines, and at most b.cap cases on one line; a "plus N more" line counts every
    decision left out."""
    alike: dict[tuple, list[Item]] = {}
    for it in sorted(group, key=sort_key):
        alike.setdefault(shared(it), []).append(it)
    is_many = lambda g: len(g) >= COLLAPSE_MIN and bool(shared(g[0])[1])
    entries = [[it] for it in sorted((it for g in alike.values() if not is_many(g) for it in g), key=sort_key)]
    entries += sorted((g for g in alike.values() if is_many(g)), key=lambda g: -len(g))
    out, shown = [], 0
    for g in entries[:b.cap]:
        take = g[:b.cap]
        out.append(line(take[0], ref, start) if len(take) == 1 else many_line(take, ref, start))
        shown += len(take)
    if len(group) > shown:
        out.append(t("more_line", n=len(group) - shown, url=b.listing_url))
    return out


def body(weeks: list[BoardWeek], coverage: dict, end: dt.datetime, summaries: dict | None = None) -> tuple[str, dict]:
    """The email's body and the lead. `summaries` is {decision url: answer} for the decisions whose summary passed
    its checks (summaries.summarize)."""
    summaries = summaries or {}
    ref = end.date()
    start = (end - dt.timedelta(days=7)).date()
    for w in weeks:
        w.items = collapse(w.items)
    shown = [w for w in weeks if w.items]
    lead = pick_lead(shown, summaries)
    if lead["kind"] == "tier":
        lead["summaries"] = {it.url: summaries[it.url] for it in lead["items"] if it.url in summaries}
    # "Top item" heads a lead that is one decision or one board's batch; a lead that only names the boards with
    # new decisions is an opening line, not an item, so it gets no heading.
    parts = ([t("top_item")] if lead["kind"] in ("tier", "batch") else []) + [lead_text(lead, ref, summaries)]
    top = lead_top(lead)
    first = lead.get("board") or (top.board if top else None)
    order = sorted(shown, key=lambda w: (w.board.key != first, [b.key for b in BOARDS].index(w.board.key)))
    summarized = [it for w in order for it in w.items if it.url in summaries]   # includes the lead when it has one
    parts += summary_parts(order, summaries, top)
    plain_part = []   # with summaries, every decision without one goes under one heading
    for g in GROUPS:
        part = []
        for w in order:
            mine = [it for it in w.items if it is not top and group_of(it) == g and it.url not in summaries]
            for section in section_order(mine):
                label = w.board.name if section == TEXT["groups"][g] else \
                    t("board_section", board=w.board.name, section=section)
                lines = section_lines([it for it in mine if it.section == section], w.board, ref, start)
                part.append("\n".join([f"*{label}*", ""] + lines))   # the blank line: Buttondown needs it before a list
        if part and summarized:
            plain_part += part
        elif part:
            parts += [f"## {TEXT['groups'][g]}"] + part
    if plain_part:
        parts += [t("plain_heading"), t("plain_intro")] + plain_part
    notes = []
    back = [(w.board.short, len(w.backfill)) for w in weeks if w.backfill]
    if back:
        notes.append(t("note_backfill", items=", ".join(f"{s} {n}" for s, n in back)))
    undated = [it for w in weeks for it in w.undated]
    if undated:
        links = TEXT["many_sep"].join(t("undated_item", board=BY_KEY[it.board].short, decision=named(it))
                                      for it in undated[:UNDATED_CAP])
        more = t("undated_more", shown=UNDATED_CAP, n=len(undated)) if len(undated) > UNDATED_CAP else ""
        notes.append(t("note_undated", items=links) + more)
    rebuilt = [w.board.short for w in weeks if any(f.rebuilt for f in w.files)]
    if rebuilt:
        notes.append(t("note_rebuilt", boards=", ".join(rebuilt)))
    unchecked = {k for k, c in coverage.items() if not c["covered"]} | {w.board.key for w in weeks if w.problem}
    none = [t("the_board", name=w.board.name) for w in weeks
            if not w.items and not w.undated and w.board.key not in unchecked]
    if none:
        notes.append(t("note_no_decisions", boards=none[0] if len(none) == 1
                       else ", ".join(none[:-1]) + TEXT["and"] + none[-1]))
    gaps = [f"{BY_KEY[k].name} ({c['reason']})" for k, c in coverage.items() if not c["covered"]]
    gaps += [f"{w.board.name} ({w.problem})" for w in weeks if w.problem]
    if gaps:
        notes.append(t("note_not_covered", gaps="; ".join(gaps)))
    if notes:
        parts.append("\n\n".join(notes))
    parts.append(footer_line(claude=bool(summarized)))
    return "\n\n".join(p for p in parts if p), lead


def summary_parts(order: list[BoardWeek], summaries: dict, top: Item | None) -> list[str]:
    """"Worth knowing" (not routine; employee and union wins and remands first) and "Also decided" (routine, by
    board), from the decisions with a summary; the lead is shown above, not again here."""
    boards = {w.board.key: i for i, w in enumerate(order)}
    mine = [it for w in order for it in w.items if it.url in summaries and it is not top]
    worth = sorted((it for it in mine if not summaries[it.url]["routine"]),
                   key=lambda it: (summaries[it.url]["side"] not in WIN_SIDES, GROUPS.index(group_of(it)),
                                   boards[it.board], sort_key(it)))
    parts = []
    if worth:
        parts += [t("worth_knowing"), "\n".join(
            t("worth_line", decision=decision_ref(it), board=BY_KEY[it.board].short,
              what=summaries[it.url]["what_happened"], crux=summaries[it.url]["crux"]) for it in worth)]
    also = [it for it in mine if summaries[it.url]["routine"]]
    if also:
        parts.append(t("also_decided"))
        for w in order:
            rows = sorted((it for it in also if it.board == w.board.key), key=lambda it: (GROUPS.index(group_of(it)), sort_key(it)))
            if rows:
                lines = [t("also_line", decision=decision_ref(it), what=summaries[it.url]["what_happened"]) for it in rows]
                parts.append("\n".join([f"*{w.board.name}*", ""] + lines))   # the blank line before a list
    return parts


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
        with_kind = TEXT["subject_tier_with_kind"].get(lead["tier"], label)   # shorter, so "on <kind>" fits
        return ([t("subject_kind", label=with_kind, kind=kind)] if kind else []) + [label]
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
