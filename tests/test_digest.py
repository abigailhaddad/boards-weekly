import datetime as dt
import re

import pandas as pd

from boards_weekly import digest, run
from boards_weekly.boards import BY_KEY, Item, arb_items, cbca_items, mspb_items, title_case
from boards_weekly.snapshot import BoardWeek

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


def test_large_batch_beats_lower_tiers():
    many = [item("arb", None, f"case {i}") for i in range(12)]
    ws = [week("nlrb", [item("nlrb", 6, "N")]), week("arb", many, typical=2.0)]
    lead = digest.pick_lead(ws)
    assert lead == {"kind": "batch", "board": "arb", "ratio": 6.0}
    assert "about six times" in digest.lead_text(lead, END.date())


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
    first = text.split("\n\n")[0]
    stripped = re.sub(r"\]\([^)]*\)", "]", first)          # links
    stripped = re.sub(r"\d{4} MSPB \d+", "", stripped)       # the citation of the decision named
    assert len(re.findall(r"\d+", stripped)) <= 1, first
    for h in re.findall(r"^\*\*?[^*\n]+\*\*?$", text, flags=re.M):
        assert not re.search(r"\d", h), h
    assert not re.search(r"\d", digest.subject(END).replace("Nov 27", ""))
    assert text.rstrip().splitlines()[-1] == digest.FOOTER   # one footer line, last
    assert digest.FOOTER == ("[How this is made](https://data-stories.abigailhaddad.com/boards/#how) · "
                             "[Code](https://github.com/abigailhaddad/boards-weekly)")


def test_collapse_keeps_newest_file():
    a = item("mspb", 1, "Hinton v. Agriculture", url="https://www.mspb.gov/x_4215591.pdf")
    b = item("mspb", 1, "Hinton v. Agriculture", url="https://www.mspb.gov/x_4215620.pdf")
    out = digest.collapse([a, b])
    assert len(out) == 1 and out[0].url.endswith("4215620.pdf") and out[0].also == ["https://www.mspb.gov/x_4215591.pdf"]


def test_not_covered_is_named():
    cov = dict(COVERED, cbca={"covered": False, "reason": "its daily refresh is turned off"})
    text, _ = digest.body([week("mspb", [item("mspb", None, "M")])], cov, END)
    assert "Not covered this week: Civilian Board of Contract Appeals (its daily refresh is turned off)." in text


def test_title_case():
    assert title_case("DEPARTMENT OF HEALTH AND HUMAN SERVICES") == "Department of Health and Human Services"
    assert title_case("Department of the Army") == "Department of the Army"
    assert title_case("BRIAN GEE") == "Brian Gee"


def test_mspb_rows():
    df = pd.DataFrame([{"id": "a", "file": "A.pdf", "type": "precedential", "date": "2026-11-19", "docket": "DC-0752-20-0617-I-4",
                        "case_kind": "adverse action (ch. 75)", "appellant": "Seantoya Hinton", "agency": "Department of Agriculture",
                        "order_kind": "Opinion and order", "decision_number": "2026 MSPB 11", "url": "https://u"},
                       {"id": "b", "file": "B.pdf", "type": "nonprecedential", "date": "2026-11-20", "docket": "CB-7121-26-0010-V-1",
                        "case_kind": "7121", "appellant": "Gale Youngblood", "agency": "U.S. Postal Service",
                        "order_kind": "Final order", "decision_number": "", "url": "https://v"}])
    p, n = mspb_items(df)
    assert p.tier == 1 and p.details == ["2026 MSPB 11", "DC-0752-20-0617-I-4", "adverse action (ch. 75)", "Opinion and order"]
    assert n.tier is None and n.details == ["CB-7121-26-0010-V-1", "Final order"]  # bare code left out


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
