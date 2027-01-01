import datetime as dt
import re

import pandas as pd
from topic_mail import checks, how_url

from boards_weekly import digest, run
from boards_weekly.boards import BY_KEY, Item, arb_items, cbca_items, dab_items, dab_party, mspb_items, mspb_kind, title_case
from boards_weekly.snapshot import BoardWeek
from boards_weekly.text import YAML

END = dt.datetime(2026, 11, 27, 14, tzinfo=dt.timezone.utc)
COVERED = {k: {"covered": True, "reason": None} for k in BY_KEY}


def item(board, tier=None, title="A v. B", date=dt.date(2026, 11, 20), url=None, details=("X",), section="S"):
    return Item(board=board, section=section, title=title, url=url or f"https://example.gov/{board}/{title}",
                details=list(details), date=date, key=url or title, tier=tier)


def week(board, items, typical=1.0):
    w = BoardWeek(BY_KEY[board], items=items)
    w.typical = typical
    return w


def test_mspb_precedential_beats_everything():
    ws = [week("nlrb", [item("nlrb", 6, "N")]), week("mspb", [item("mspb", 1, "M")]),
          week("cbca", [item("cbca", 2, "C")])]
    lead = digest.pick_lead(ws)
    assert lead["kind"] == "tier" and lead["tier"] == 1


def test_a_case_leads_before_a_large_batch():
    """Dec 25, 2026: the email opened with "More decisions than usual from the Department of Labor Administrative Review
    Board", over a whistleblower remand and a nurse unit's unlawful layoff."""
    many = [item("arb", None, f"case {i}") for i in range(12)]
    ws = [week("nlrb", [item("nlrb", 6, "N")]), week("arb", many, typical=2.0)]
    assert digest.pick_lead(ws)["kind"] == "tier"
    lead = digest.pick_lead(ws[1:])                  # no board-level decision at all: the batch is the news
    assert lead == {"kind": "batch", "board": "arb", "ratio": 6.0}
    assert "about six times" in digest.lead_text(lead, END.date())


def test_the_lead_is_the_case_that_matters_not_the_newest():
    """The newest decision can be a routine dismissal; the email and its subject must name the same case."""
    a, b, c = (item("arb", 5, n) for n in ("A routine", "B agency win", "C remand"))
    s = lambda side, routine: {"what_happened": f"{side}.", "crux": "Why.", "side": side, "routine": routine, "quotes": []}  # noqa: E731
    sums = {a.url: s("agency or employer", True), b.url: s("agency or employer", False), c.url: s("sent back for more proceedings", False)}
    text, lead = digest.body([week("arb", [a, b, c])], COVERED, END, sums)
    assert digest.lead_top(lead) is c and "C remand" in text.split("\n\n")[1]


def test_a_routine_ruling_does_not_lead_over_a_case_that_is_not():
    """Dec 25, 2026: the highest tier's only decision denied a second request to lower a fine."""
    dab, arb = item("dab", 3, "O D Inc."), item("arb", 5, "Whistleblower remand")
    s = lambda side, routine: {"what_happened": "It ruled.", "crux": "Why.", "side": side, "routine": routine, "quotes": []}  # noqa: E731
    ws = [week("dab", [dab]), week("arb", [arb])]
    sums = {dab.url: s("agency or employer", True), arb.url: s("sent back for more proceedings", False)}
    text, lead = digest.body(ws, COVERED, END, sums)
    assert digest.lead_top(lead) is arb and text.index("Whistleblower remand") < text.index("O D Inc.")
    sums[arb.url]["routine"] = True                  # all routine: the tier order, as before
    assert digest.lead_top(digest.pick_lead(ws, sums)) is dab and digest.lead_top(digest.pick_lead(ws)) is dab


def test_batch_needs_the_floor():
    ws = [week("arb", [item("arb", None, f"case {i}") for i in range(9)], typical=0.1)]
    assert digest.pick_lead(ws)["kind"] == "list"


def test_tier_order():
    ws = [week("nlrb", [item("nlrb", 6, "N")]), week("arb", [item("arb", 5, "R")]),
          week("flra", [item("flra", 4, "F")]), week("dab", [item("dab", 3, "D")])]
    assert digest.pick_lead(ws)["tier"] == 3


def test_lead_has_at_most_one_number_and_no_counts_in_subject_or_headings():
    ws = [week("mspb", [item("mspb", 1, "Smith v. Army", details=("2026 MSPB 12",)),
                        item("mspb", 1, "Jones v. Navy", details=("2026 MSPB 13",))]),
          week("nlrb", [item("nlrb", 6, f"Co {i}", section="Board decisions (published)") for i in range(3)])]
    text, lead = digest.body(ws, COVERED, END)
    assert text.startswith("## Top item\n\n")
    first = text.split("\n\n")[1]
    stripped = re.sub(r"\]\([^)]*\)", "]", first)          # links
    stripped = re.sub(r"\d{4} MSPB \d+", "", stripped)       # the citation of the decision named
    assert len(re.findall(r"\d+", stripped)) <= 1, first
    for h in re.findall(r"^\*\*?[^*\n]+\*\*?$", text, flags=re.M):
        assert not re.search(r"\d", h), h
    assert not digest.subject_problems(digest.subject(lead), lead)
    assert not checks.footer_problems(text, how_url("boards"), YAML["repo_url"], claude=False)   # one footer line, last


def test_collapse_keeps_newest_file():
    a = item("mspb", 1, "Hinton v. Agriculture", url="https://www.mspb.gov/x_4215591.pdf")
    b = item("mspb", 1, "Hinton v. Agriculture", url="https://www.mspb.gov/x_4215620.pdf")
    out = digest.collapse([a, b])
    assert len(out) == 1 and out[0].url.endswith("4215620.pdf") and out[0].also == ["https://www.mspb.gov/x_4215591.pdf"]


def test_not_covered_is_named():
    cov = dict(COVERED, cbca={"covered": False, "reason": "its daily refresh is turned off"})
    text, _ = digest.body([week("mspb", [item("mspb", None, "M")])], cov, END)
    assert "Not checked this week: Civilian Board of Contract Appeals (its daily refresh is turned off)." in text


def test_title_case():
    assert title_case("DEPARTMENT OF HEALTH AND HUMAN SERVICES") == "Department of Health and Human Services"
    assert title_case("Department of the Army") == "Department of the Army"
    assert title_case("BRIAN GEE") == "Brian Gee"
    assert title_case("U.S. DEPARTMENT OF VA and SEIU LOCAL 500, AFL-CIO") == \
        "U.S. Department of VA and SEIU Local 500, AFL-CIO"
    assert title_case("SOCIAL SECURITY ADMINISTRATION and AMERICAN FEDERATION OF GOVERNMENT EMPLOYEES, COUNCIL 220") == \
        "Social Security Administration and American Federation of Government Employees, Council 220"


def test_mspb_rows():
    df = pd.DataFrame([{"id": "a", "file": "A.pdf", "type": "precedential", "date": "2026-11-19", "docket": "DC-0752-20-0617-I-4",
                        "case_kind": "adverse action (ch. 75)", "appellant": "Seantoya Hinton", "agency": "Department of Agriculture",
                        "order_kind": "Opinion and order", "decision_number": "2026 MSPB 11", "url": "https://u"},
                       {"id": "b", "file": "B.pdf", "type": "nonprecedential", "date": "2026-11-20", "docket": "CB-7121-26-0010-V-1",
                        "case_kind": "7121", "appellant": "Gale Youngblood", "agency": "U.S. Postal Service",
                        "order_kind": "Final order", "decision_number": "", "url": "https://v"}])
    p, n = mspb_items(df)
    assert p.tier == 1 and p.details == ["2026 MSPB 11", "DC-0752-20-0617-I-4",
                                         "appeal of a removal, suspension or other adverse action", "Opinion and order"]
    assert p.about == ["appeal of a removal, suspension or other adverse action", "opinion and order"]
    # a bare code is spelled out when it names a provision we're sure of (5 U.S.C. 7121), else left out
    assert n.tier is None and n.details == ["CB-7121-26-0010-V-1", "review of an arbitrator's decision", "Final order"]
    assert mspb_kind("3443") == "" and mspb_kind("(unknown)") == "" and mspb_kind("7521") == \
        "agency action against an administrative law judge"
    assert mspb_kind("whistleblower IRA") == "whistleblower reprisal appeal" and mspb_kind("new label") == "new label"


def test_cbca_full_board_and_arb_program():
    c = cbca_items(pd.DataFrame([{"id": "1", "case_type": "Contract Disputes Act", "case_number": "CBCA 1", "party": "Acme",
                                  "judge": "SMITH", "decision_type": "Full Board Order", "decision_date": dt.date(2026, 11, 2),
                                  "agency": "GENERAL SERVICES ADMINISTRATION", "decision_url": "https://c"}]))[0]
    assert c.tier == 2 and c.title == "Acme v. General Services Administration"
    a = arb_items(pd.DataFrame([{"decision_id": "AIR/x", "decision_date": dt.date(2026, 10, 26), "issued_by": "ARB",
                                 "decision_title": "Decision and Order", "case_name": "Waid v. Alaska Airlines, Inc.",
                                 "arb_numbers": "2025-0082", "program": "AIR", "url": "https://a"}]))[0]
    assert a.details == ["ARB No. 2025-0082", "AIR21 whistleblower", "Decision and Order"] and a.tier == 5


def test_default_end_is_last_friday_1400():
    assert run.default_end(dt.datetime(2026, 11, 27, 13, 59, tzinfo=dt.timezone.utc)) == dt.datetime(2026, 11, 20, 14, tzinfo=dt.timezone.utc)
    assert run.default_end(dt.datetime(2026, 11, 27, 14, 0, tzinfo=dt.timezone.utc)) == END
    assert run.default_end(dt.datetime(2026, 11, 30, 9, tzinfo=dt.timezone.utc)) == END
    assert run.edition(END) == "2026-11-23"


def test_flra_is_included():
    from boards_weekly.boards import BY_KEY
    assert BY_KEY["flra"].hf_repo == "abigailhaddad/flra-decisions"
    assert digest.TIER_PHRASE[4][0] == "an FLRA Authority decision"


def test_link_text_is_the_citation_not_the_case_name():
    it = item("mspb", None, "Jo Williams v. Department of the Army", details=("DE-0752-22-0265-I-2", "Final order"))
    it.cite = "DE-0752-22-0265-I-2"
    assert digest.line(it, END.date()) == ("- Jo Williams v. Department of the Army, "
                                           f"[DE-0752-22-0265-I-2]({it.url}), Final order (Nov 20)")
    dab = item("dab", 3, "DAB No. 3242", details=("outcome: affirmed",))
    dab.cite = "DAB No. 3242"   # the title is the number: just the link
    assert digest.line(dab, END.date()).startswith(f"- [DAB No. 3242]({dab.url}), outcome: affirmed")


def test_every_link_is_short():
    ws = [week("mspb", [item("mspb", 1, "Seantoya Hinton v. Department of Agriculture", details=("2026 MSPB 11",)),
                        item("mspb", None, "Jeffrey Joles v. Department of Homeland Security", details=("SF-0752",))]),
          week("nlrb", [item("nlrb", None, "Trader Joe's East", details=("13-CA-394913",))])]
    for w in ws:
        for it in w.items:
            it.cite = it.details[0]
    text, _ = digest.body(ws, COVERED, END)
    for label in re.findall(r"\[([^\]]+)\]\(", text):
        assert " v. " not in label and len(label) <= 25, label


def test_lead_decision_is_not_listed_again():
    lead = item("mspb", 1, "Seantoya Hinton v. Department of Agriculture", details=("2026 MSPB 11",))
    lead.cite = "2026 MSPB 11"
    other = item("mspb", None, "Jeffrey Joles v. DHS", section="Nonprecedential decisions")
    text, _ = digest.body([week("mspb", [lead, other]), week("nlrb", [item("nlrb", None, "N")])], COVERED, END)
    assert text.count(lead.url) == 1 and text.split("\n\n")[1].count(lead.url) == 1
    assert "Jeffrey Joles" in text and "*Merit Systems Protection Board: Nonprecedential decisions*" in text
    # a board whose only decision is the lead gets no section line, and an empty part gets no heading
    text, _ = digest.body([week("mspb", [lead]), week("nlrb", [item("nlrb", None, "N")])], COVERED, END)
    assert "*Merit Systems Protection Board" not in text and text.count(lead.url) == 1
    assert "## Board-level decisions" not in text


def test_flra_not_refreshed_is_named_as_not_checked_and_logged(monkeypatch, capsys):
    cov = dict(COVERED, flra={"covered": False, "reason": "its refresh hasn't succeeded this week"},
               cbca={"covered": False, "reason": "its daily refresh is turned off"})
    text, _ = digest.body([week("mspb", [item("mspb", None, "M")])], cov, END)
    assert ("Not checked this week: Federal Labor Relations Authority (its refresh hasn't succeeded this week); "
            "Civilian Board of Contract Appeals (its daily refresh is turned off).") in text
    from boards_weekly import coverage as cov_mod, snapshot
    monkeypatch.setattr(cov_mod, "refresh_status", lambda repo, wf, s, e: cov["flra" if "flra" in repo else "mspb"])
    monkeypatch.setattr(run, "board_week", lambda b, s, e: snapshot.BoardWeek(b, items=[]))
    e = run.build(END, boards=(BY_KEY["mspb"], BY_KEY["flra"]))
    err = capsys.readouterr().err
    assert "WARNING flra: mirror not refreshed this week" in err
    assert e["meta"]["boards"]["flra"]["coverage"]["covered"] is False


def test_every_board_is_accounted_for():
    """Edition of Nov 27, 2026: FLRA, CBCA and DOL ARB had no line at all."""
    cov = dict(COVERED, flra={"covered": False, "reason": "its refresh hasn't succeeded this week"})
    ws = [week("mspb", [item("mspb", None, "M")]), week("flra", []), week("cbca", []), week("arb", []),
          week("nlrb", [item("nlrb", None, "N")])]
    text, _ = digest.body(ws, cov, END)
    assert ("No new decisions this week from the Civilian Board of Contract Appeals and the Department of Labor "
            "Administrative Review Board.") in text
    assert "Not checked this week: Federal Labor Relations Authority" in text
    assert "No new decisions this week from the Federal" not in text


def test_lead_says_what_the_case_is():
    lead = item("mspb", 1, "Seantoya Hinton v. Department of Agriculture", details=("2026 MSPB 11",))
    lead.cite, lead.about = "2026 MSPB 11", ["appeal of a removal, suspension or other adverse action", "opinion and order"]
    text, _ = digest.body([week("mspb", [lead])], COVERED, END)
    assert ("Seantoya Hinton v. Department of Agriculture, [2026 MSPB 11](https://example.gov/mspb/Seantoya Hinton v. "
            "Department of Agriculture) (appeal of a removal, suspension or other adverse action, opinion and "
            "order).") in text


def test_dab_lines_name_the_party_and_what_was_reviewed():
    """Edition of Nov 27, 2026: "DAB No. 3242, respondent Inspector General, outcome: affirmed" and "CR7033" said
    nothing about who or what."""
    rows = [{"id": "2026_board-dab-3242", "corpus": "dab", "decision_no": "3242", "decision_date": dt.date(2026, 11, 2),
             "tribunal": "Appellate Division", "respondent": "Inspector General", "dispositions": ["affirmed"],
             "source_url": "https://d", "reviews_decision_no": "CR6898",
             "text": "Darla Kay Byus, DAB No. 3242 (2026)\n\n \nDepartment of Health and Human Services"},
            {"id": "2026_alj-cr7033", "corpus": "alj", "decision_no": "CR7033", "decision_date": dt.date(2026, 11, 19),
             "tribunal": "Civil Remedies Division", "respondent": None, "dispositions": [], "source_url": "https://e",
             "reviews_decision_no": None, "text": "Nathan Samson, DAB CR7033 (2026)\n\n \nDepartment"}]
    b, a = dab_items(pd.DataFrame(rows))
    assert b.title == "Darla Kay Byus v. Inspector General" and b.cite == "DAB No. 3242"
    assert b.details == ["reviews ALJ decision CR6898", "outcome: affirmed"]
    assert a.title == "Nathan Samson" and a.cite == "CR7033"
    # a caption wrapped over two lines, and one without the form, which keeps the number as the title
    assert dab_party("Toulon Rehabilitation & Health\nCare Center, DAB CR6497\n\nx", "CR6497") == \
        "Toulon Rehabilitation & Health Care Center"
    assert dab_party("Letatia Norris, Ruling No. 2024-3 (2024)", "RULING2024-3") == ""
    line = digest.line(b, END.date(), start=dt.date(2026, 11, 20))
    assert line.endswith("(Nov 2; first seen this week)")
    assert digest.line(a, END.date(), start=dt.date(2026, 11, 20)).endswith("(Nov 19)")


def test_plain_words_for_mspb_case_types():
    from boards_weekly.text import TEXT
    for label in ("adverse action (ch. 75)", "whistleblower IRA", "performance-based (ch. 43)"):
        plain = TEXT["mspb_case_kinds"][label]
        assert "ch." not in plain and "IRA" not in plain


def test_top_item_heads_a_decision_or_batch_lead_only():
    lead = item("mspb", 1, "Hinton v. Agriculture", details=("2026 MSPB 11",))
    text, _ = digest.body([week("mspb", [lead]), week("nlrb", [item("nlrb", None, "N")])], COVERED, END)
    paras = text.split("\n\n")
    assert paras[0] == "## Top item" and paras[1].startswith("New this week: a precedential decision")
    assert text.count("## Top item") == 1
    many = [item("arb", None, f"case {i}") for i in range(12)]
    text, _ = digest.body([week("arb", many, typical=2.0)], COVERED, END)
    assert text.split("\n\n")[0] == "## Top item" and text.split("\n\n")[1].startswith("More decisions than usual")
    text, _ = digest.body([week("mspb", [item("mspb", None, "M")])], COVERED, END)   # list lead: no heading
    assert "Top item" not in text and text.startswith("New this week: decisions from")


# ---------- the subject (2026-11-30: no date; the topic's name and a short line from the lead) ----------

def test_subject_names_the_kind_of_decision_and_case_never_the_case_name():
    smith = item("mspb", 1, "Smith v. Army")
    lead = {"kind": "tier", "tier": 1, "items": [smith]}
    assert digest.subject(lead) == "Board decisions: precedential MSPB decision"   # no case type: the kind alone
    smith.about = ["whistleblower reprisal appeal", "opinion and order"]
    subj = digest.subject(lead)
    assert subj == "Board decisions: precedential MSPB decision on whistleblower appeal"
    assert "Smith" not in subj and not digest.subject_problems(subj, lead)


def test_subject_of_the_real_nov_27_lead():
    """2026-12-01 review: the Nov 23 subject was "Board decisions: Seantoya Hinton v. Department of Agriculture", the
    raw caption, naming the appellant. 2026 MSPB 11 as the mirror gave it: an adverse action appeal, opinion and order."""
    hinton = item("mspb", 1, "Seantoya Hinton v. Department of Agriculture")
    hinton.cite = "2026 MSPB 11"
    hinton.about = ["appeal of a removal, suspension or other adverse action", "opinion and order"]
    lead = {"kind": "tier", "tier": 1, "items": [hinton]}
    assert digest.subject(lead) == "Board decisions: precedential MSPB decision on adverse action appeal"
    assert "Hinton" not in digest.subject(lead)


def test_every_listed_case_type_fits_and_every_mspb_type_is_listed():
    kinds = digest.TEXT["subject_kinds"]
    shown = list(digest.TEXT["mspb_case_kinds"].values()) + list(digest.TEXT["mspb_case_codes"].values()) + \
        list(digest.TEXT["nlrb_case_types"].values()) + list(digest.TEXT["arb_programs"].values())
    assert set(shown) == set(kinds)
    nlrb, arb = set(digest.TEXT["nlrb_case_types"].values()), set(digest.TEXT["arb_programs"].values())
    for tier in range(1, 7):
        for about in kinds:
            if (about in nlrb) != (tier == 6) or (about in arb) != (tier == 5):
                continue       # NLRB case types lead only NLRB (tier 6) subjects, the Labor Department's only tier 5
            it = item("mspb", tier, "Somebody v. Agency")
            it.about = [about]
            subj = digest.subject({"kind": "tier", "tier": tier, "items": [it]})
            assert len(subj) <= digest.SUBJECT_MAX_CHARS and "Somebody" not in subj
            if tier in (1, 5, 6):
                assert subj.endswith(" on " + kinds[about]), subj


def test_subject_never_cuts_a_case_name():
    long_name = "Somebody With A Very Long Name v. Department of Housing and Urban Development"
    lead = {"kind": "tier", "tier": 6, "items": [item("nlrb", 6, long_name)]}
    assert digest.subject(lead) == "Board decisions: published NLRB Board decision"


def test_subject_with_no_case_name_says_the_kind():
    it = item("flra", 4, "73 FLRA 12")
    it.cite = "73 FLRA 12"
    lead = {"kind": "tier", "tier": 4, "items": [it]}
    assert digest.subject(lead) == "Board decisions: FLRA Authority decision"


def test_subject_batch_and_list_have_no_numbers():
    batch = {"kind": "batch", "board": "arb", "ratio": 6.0}
    assert digest.subject(batch) == "Board decisions: more DOL ARB decisions than usual"
    two = {"kind": "list", "boards": ["mspb", "dab"]}
    assert digest.subject(two) == "Board decisions: new decisions from MSPB and HHS DAB"
    six = {"kind": "list", "boards": ["mspb", "flra", "nlrb", "cbca", "arb", "dab"]}
    assert digest.subject(six) == "Board decisions: new decisions from several boards"   # never a cut list
    for lead in (batch, two, six):
        assert not digest.subject_problems(digest.subject(lead), lead)


def test_every_subject_fits():
    for tier in range(1, 7):
        lead = {"kind": "tier", "tier": tier, "items": [item("mspb", tier, "X " * 60)]}
        assert len(digest.subject(lead)) <= digest.SUBJECT_MAX_CHARS


def test_subject_with_no_lead_is_the_name_alone():
    assert digest.subject(None) == "Board decisions"
    assert digest.subject({"kind": "list", "boards": []}) == "Board decisions"


def test_subject_problems_catch_dates_counts_and_length():
    lead = {"kind": "tier", "tier": 1, "items": [item("mspb", 1, "Local 12 v. Navy")]}
    assert not digest.subject_problems("Board decisions: precedential MSPB decision in Local 12 v. Navy", lead)
    assert digest.subject_problems("Board decisions: week ending Nov 27", lead)
    assert digest.subject_problems("Board decisions: 26 new MSPB decisions", lead)
    assert digest.subject_problems("Board decisions: " + "x" * 60, lead)


def test_cut_at_word_has_no_ellipsis_or_dangling_word():
    assert digest.cut_at_word("decisions from the board of appeals", 22) == "decisions"
    assert digest.cut_at_word("one two three", 7) == "one two"
    assert digest.cut_at_word("short", 70) == "short"
    assert "\u2026" not in digest.cut_at_word("a b c d e f g h", 5)


def test_period_is_the_week_ending_label():
    assert digest.period(END) == "Week ending Nov 27"


def test_a_capped_section_says_how_many_more_and_a_full_one_does_not():
    # 2026-12-01: a list cut by Board.cap must say how many it left out; nothing when all fit
    b = BY_KEY["mspb"]
    for n in (b.cap + 5, b.cap):
        items = [item("mspb", None, f"Case {i:02d}", section="Nonprecedential decisions", details=(f"kind {i}",))
                 for i in range(n)]
        text, lead = digest.body([week("mspb", items, typical=float(n))], COVERED, END)
        sec = text.split("Nonprecedential decisions*\n\n", 1)[1].split("\n\n", 1)[0]
        listed = [x for x in sec.splitlines() if x.startswith("- ") and "Plus" not in x]
        assert len(listed) == min(n, b.cap)
        more = digest.t("more_line", n=n - b.cap, url=b.listing_url)
        assert (more in sec) == (n > b.cap) and ("Plus" in sec) == (n > b.cap)
        if n > b.cap:
            assert "- Plus 5 more: [the board's list](" in sec


def test_every_list_starts_after_a_blank_line():
    """Buttondown joins a list onto the line above it unless a blank line separates them (the Dec 4 email showed
    each section's decisions as one paragraph)."""
    ws = [week("mspb", [item("mspb", 1, "Smith v. Army", details=("2026 MSPB 12",))]
                + [item("mspb", None, f"P{i} v. Navy", section="Nonprecedential decisions", details=(f"k{i}",))
                   for i in range(3)]),
          week("nlrb", [item("nlrb", 6, f"Co {i}", section="Board decisions (published)") for i in range(2)]
                + [item("nlrb", None, f"U{i}", section="Board decisions (unpublished)") for i in range(2)])]
    text, _ = digest.body(ws, COVERED, END)
    lines = text.split("\n")
    bad = [a for a, b in zip(lines, lines[1:]) if b.startswith("- ") and a.strip() and not a.startswith("- ")]
    assert text.count("\n- ") >= 6 and not bad, bad


def test_alike_decisions_are_one_line_after_the_ones_that_differ():
    """Dec 4: ten MSPB final orders in adverse action appeals filled ten lines with the same words."""
    alike = [item("mspb", None, f"P{i} v. Navy", section="Nonprecedential decisions",
                  url=f"https://example.gov/a{i}", details=(f"D-{i}", "adverse action", "Final order")) for i in range(4)]
    for i, it in enumerate(alike):
        it.cite = f"D-{i}"
    odd = item("mspb", None, "W v. Army", section="Nonprecedential decisions", details=("D-9", "whistleblower", "Final order"))
    odd.cite = "D-9"
    two = [item("mspb", None, f"T{i} v. VA", section="Nonprecedential decisions", url=f"https://example.gov/t{i}",
                details=(f"E-{i}", "retirement", "Final order")) for i in range(2)]
    for i, it in enumerate(two):
        it.cite = f"E-{i}"
    text, _ = digest.body([week("mspb", alike + [odd] + two)], COVERED, END)
    lines = [x for x in text.split("\n") if x.startswith("- ")]
    assert lines[-1].startswith("- Adverse action, Final order (4 decisions): P0 v. Navy, [D-0](")
    assert all(it.url in lines[-1] for it in alike) and lines[-1].count("(Nov 20)") == 4
    assert any(x.startswith("- W v. Army") for x in lines[:-1])
    assert sum(x.startswith("- T") for x in lines) == 2          # two alike stay two lines (COLLAPSE_MIN is 3)


def test_every_decision_is_shown_once_or_counted_in_plus_more():
    """Collapsing and the cap must not lose a decision: each is linked once, or counted by a "plus N more" line."""
    b = BY_KEY["mspb"]
    kinds = ["adverse action"] * 20 + [f"kind {i}" for i in range(15)]
    its = []
    for i, k in enumerate(kinds):
        it = item("mspb", None, f"P{i:02d} v. Navy", section="Nonprecedential decisions",
                  url=f"https://example.gov/c{i}", details=(f"D-{i}", k, "Final order"))
        it.cite = f"D-{i}"
        its.append(it)
    text, _ = digest.body([week("mspb", its)], COVERED, END)
    shown = sum(text.count(f"(https://example.gov/c{i})") for i in range(len(its)))
    assert all(text.count(f"(https://example.gov/c{i})") <= 1 for i in range(len(its)))
    more = int(re.search(r"Plus (\d+) more", text).group(1))
    assert shown + more == len(its)
    sec = [x for x in text.split("\n") if x.startswith("- ") and "Plus" not in x]
    assert len(sec) <= b.cap


def test_parts_go_board_level_then_other_then_judges():
    ws = [week("nlrb", [item("nlrb", None, "Judge case", section="Administrative law judge decisions"),
                        item("nlrb", None, "Unpub", section="Board decisions (unpublished)"),
                        item("nlrb", 6, "Pub", section="Board decisions (published)")]),
          week("flra", [item("flra", 4, "Auth", section="Authority decisions")])]
    ws[0].items[2].cite = "375 NLRB No. 1"
    text, lead = digest.body(ws, COVERED, END)
    heads = [x for x in text.split("\n") if x.startswith("## ")]
    assert heads == ["## Top item", "## Board-level decisions", "## Other decisions", "## Administrative law judge decisions"]
    assert "*National Labor Relations Board*" in text   # the judges' part: the board alone, not "...: Administrative law..."


def test_flra_parties_drop_role_labels_only():
    from boards_weekly.boards import flra_parties
    assert flra_parties("United States Department of the Army, Fort Huachuca, Arizona (Agency) and American Federation "
                        "of Government Employees, Local 1662 (Union)") == \
        "Department of the Army, Fort Huachuca, Arizona and American Federation of Government Employees, Local 1662"
    assert flra_parties("NTEU (Charging Party/Union) and IRS (Respondent)") == "NTEU and IRS"
    assert flra_parties("Local 75 (75) and United States Air Force (Agency)") == "Local 75 (75) and United States Air Force"
    assert flra_parties(None) == ""


def test_undated_decisions_never_lead_and_are_linked_in_a_note():
    old = item("mspb", 1, "Old v. Opm", date=None, details=("X",))
    w = week("mspb", [item("mspb", 6, "New v. Army")])
    w.undated = [old]
    text, lead = digest.body([w], COVERED, END)
    assert lead["tier"] == 6 and text.count(old.url) == 1
    assert "with no decision date" in text.split(old.url)[0].split("\n\n")[-1]


def test_undated_note_says_how_many_when_cut():
    w = week("mspb", [item("mspb", 6, "New v. Army")])
    w.undated = [item("mspb", 1, f"Old {i}", date=None) for i in range(12)]
    text, _ = digest.body([w], COVERED, END)
    assert "(10 of 12 shown.)" in text and "Old 10" not in text


def test_a_board_with_only_undated_decisions_is_not_called_empty():
    w = week("cbca", [])
    w.undated = [item("cbca", 2, "C", date=None)]
    text, _ = digest.body([week("mspb", [item("mspb", 6, "N")]), w], COVERED, END)
    assert "No new decisions" not in text


def test_subject_of_the_real_dec_14_nlrb_lead():
    """2026-12-21 review: "Board decisions: published NLRB Board decision" said nothing about the case. 375 NLRB No.
    75, Oxford Valley Health LLC, case 06-CA-355351 in the mirror: CA is a charge against an employer."""
    from boards_weekly import boards
    assert boards.nlrb_kind("06-CA-355351") == "unfair labor practice charge against an employer"
    assert boards.nlrb_kind("13-RC-372880") == "union election petition"
    assert boards.nlrb_kind("05-CE-000123") == "" and boards.nlrb_kind("") == ""      # a type not listed: none
    ov = item("nlrb", 6, "Oxford Valley Health LLC")
    ov.cite, ov.about = "375 NLRB No. 75", [boards.nlrb_kind("06-CA-355351")]
    lead = {"kind": "tier", "tier": 6, "items": [ov]}
    subj = digest.subject(lead)
    assert subj == "Board decisions: NLRB Board decision on a charge against an employer", subj
    assert not digest.subject_problems(subj, lead) and len(subj) <= digest.SUBJECT_MAX_CHARS
    ov.about = []
    assert digest.subject(lead) == "Board decisions: published NLRB Board decision"   # no type: as before
