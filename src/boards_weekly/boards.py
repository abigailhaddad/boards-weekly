"""The boards: where each one's Hugging Face mirror is, which column identifies a decision, and how a
row becomes one line of the email. Plain code, no model.

Every value shown in the email is a field of the mirror, copied as it is (agency names in capitals are
put in title case, and a few case-type codes are spelled out). Nothing is inferred from the text of a
decision except HHS DAB's `dispositions`, which the DAB mirror itself derives from each decision's
closing paragraph (see that dataset's card).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Callable

import pandas as pd


@dataclass
class Item:
    """One decision, as shown in the email."""
    board: str           # Board.key
    section: str         # sub-heading within the board, e.g. "Precedential decisions"
    title: str           # case name, or the decision's number when the mirror has no name
    url: str
    details: list[str]   # short facts after the title, in order, each straight from a field
    date: dt.date | None # date issued, as the mirror records it
    key: str             # the mirror's identifying column for this row
    tier: int | None = None   # lead tier (digest.TIER_PHRASE) when the decision is Board-level and citable
    order: int = 0            # sort position within a section (lower first)
    also: list[str] = field(default_factory=list)  # other files the mirror has for the same decision


@dataclass(frozen=True)
class Source:
    """One parquet file in a board's mirror."""
    path: str            # file in the HF dataset repo
    key: str             # identifying column
    date: str            # date-issued column
    columns: tuple[str, ...]
    to_items: Callable[[pd.DataFrame], list[Item]]


@dataclass(frozen=True)
class Board:
    key: str
    name: str            # full name, used as the section heading
    short: str           # used in the lead
    hf_repo: str
    sources: tuple[Source, ...]
    gh_repo: str         # GitHub repo whose workflow refreshes the mirror
    workflow: str        # that workflow's file name
    listing_url: str     # the board's own list of decisions, for "more" links
    cap: int = 12        # most decisions listed per section; the rest are a "plus N more" line
    extra: dict = field(default_factory=dict)


# ---------- small helpers ----------

SMALL = {"of", "the", "and", "for", "in", "on", "at", "to", "a", "an", "by"}


def title_case(s: str | None) -> str:
    """'DEPARTMENT OF HEALTH AND HUMAN SERVICES' -> 'Department of Health and Human Services'. Leaves mixed case alone."""
    s = (s or "").strip()
    if not s or s != s.upper():
        return s
    words = s.lower().split()
    out = [w if (i and w in SMALL) else w[:1].upper() + w[1:] for i, w in enumerate(words)]
    return " ".join(out)


def to_date(v) -> dt.date | None:
    if v is None or (isinstance(v, float) and pd.isna(v)) or v is pd.NaT:
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def clean(v) -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    return str(v).strip()


def join(*parts) -> list[str]:
    return [p for p in (clean(x) for x in parts) if p]


# ---------- MSPB ----------

def mspb_items(df: pd.DataFrame) -> list[Item]:
    out = []
    for r in df.itertuples(index=False):
        prec = r.type == "precedential"
        name = clean(r.appellant)
        agency = clean(r.agency)
        title = f"{name} v. {agency}" if name and agency else (name or clean(r.docket) or clean(r.file))
        # a bare case-type code (e.g. "3443") says nothing the docket number doesn't; leave it out
        kind = "" if clean(r.case_kind) in ("", "(unknown)") or clean(r.case_kind).isdigit() else clean(r.case_kind)
        out.append(Item(
            board="mspb",
            section="Precedential decisions" if prec else "Nonprecedential decisions",
            title=title, url=clean(r.url), key=clean(r.id), date=to_date(r.date),
            details=join(r.decision_number if prec else "", r.docket, kind, r.order_kind),
            tier=1 if prec else None,
            # nonprecedential: remand orders first (they send a case back), then by date
            order=0 if prec else (0 if clean(r.order_kind) == "Remand order" else 1)))
    return out


# ---------- FLRA ----------

FLRA_CASE_TYPES = {"AR": "arbitration exceptions", "NG": "negotiability", "CA": "unfair labor practice",
                   "CO": "unfair labor practice", "RP": "representation"}


def flra_case_type(case_number: str) -> str:
    m = re.search(r"-(AR|NG|CA|CO|RP)-", case_number or "")
    return FLRA_CASE_TYPES[m.group(1)] if m else ""


def flra_authority_items(df: pd.DataFrame) -> list[Item]:
    out = []
    for r in df.itertuples(index=False):
        out.append(Item(
            board="flra", section="Authority decisions",
            title=clean(r.parties_or_detail) or clean(r.citation), url=clean(r.html_url), key=clean(r.html_url),
            date=to_date(r.issuance_date),
            details=join(r.citation, r.case_number, flra_case_type(clean(r.case_number)),
                         f"arbitrator {clean(r.arbitrator)}" if clean(r.arbitrator) else ""),
            tier=4))
    return out


def flra_fsip_items(df: pd.DataFrame) -> list[Item]:
    return [Item(board="flra", section="Federal Service Impasses Panel decisions",
                 title=title_case(clean(r.parties)) or clean(r.case_number), url=clean(r.html_url), key=clean(r.html_url),
                 date=to_date(r.issuance_date), details=join(r.case_number))
            for r in df.itertuples(index=False)]


# ---------- NLRB ----------

NLRB_SECTIONS = {"board": "Board decisions (published)", "unpublished": "Board decisions (unpublished)",
                 "alj": "Administrative law judge decisions"}


def nlrb_items(df: pd.DataFrame) -> list[Item]:
    out = []
    for r in df.itertuples(index=False):
        listing = clean(r.listing)
        details = join(r.citation, r.case_number) if listing == "board" else \
            join(r.case_number, r.jd_number, f"Judge {title_case(clean(r.judge))}" if clean(r.judge) else "") if listing == "alj" else \
            join(r.case_number)
        out.append(Item(
            board="nlrb", section=NLRB_SECTIONS.get(listing, clean(r.listing_title) or listing),
            title=clean(r.case_name) or clean(r.case_number), url=clean(r.document_url), key=clean(r.record_id),
            date=to_date(r.issuance_date), details=details,
            tier=6 if listing == "board" else None,
            order={"board": 0, "unpublished": 1, "alj": 2}.get(listing, 3)))
    return out


# ---------- CBCA ----------

def cbca_items(df: pd.DataFrame) -> list[Item]:
    out = []
    for r in df.itertuples(index=False):
        dtype = clean(r.decision_type)
        full = "full board" in dtype.lower()
        party, agency = clean(r.party), title_case(clean(r.agency))
        title = f"{party} v. {agency}" if party and agency else (party or clean(r.case_number))
        out.append(Item(
            board="cbca", section="Decisions",
            title=title, url=clean(r.decision_url), key=clean(r.id), date=to_date(r.decision_date),
            details=join(r.case_number, r.case_type, dtype, f"Judge {title_case(clean(r.judge))}" if clean(r.judge) else ""),
            tier=2 if full else None, order=0 if full else 1))
    return out


# ---------- DOL ARB ----------

# DOL Office of Administrative Law Judges case-type codes used in ARB file names, spelled out.
# Only codes whose meaning is certain are listed; any other code is shown as it is.
ARB_PROGRAMS = {
    "AIR": "AIR21 whistleblower", "STA": "STAA whistleblower", "FRS": "FRSA whistleblower",
    "SOX": "Sarbanes-Oxley whistleblower", "ERA": "ERA whistleblower", "NTS": "NTSSA whistleblower",
    "PSI": "Pipeline Safety whistleblower", "ACA": "Affordable Care Act whistleblower",
    "CFP": "Consumer Financial Protection Act whistleblower", "DBA": "Davis-Bacon Act", "SCA": "Service Contract Act",
    "LCA": "H-1B (labor condition application)",
}


def arb_items(df: pd.DataFrame) -> list[Item]:
    out = []
    for r in df.itertuples(index=False):
        prog = clean(r.program)
        out.append(Item(
            board="arb", section="Decisions",
            title=clean(r.case_name) or clean(r.decision_id), url=clean(r.url), key=clean(r.decision_id),
            date=to_date(r.decision_date),
            details=join(f"ARB No. {clean(r.arb_numbers)}" if clean(r.arb_numbers) else "",
                         ARB_PROGRAMS.get(prog, prog), r.decision_title),
            tier=5 if clean(r.issued_by) == "ARB" else None))
    return out


# ---------- HHS DAB ----------

DAB_SECTIONS = {"dab": "Board (Appellate Division) decisions", "alj": "Administrative law judge decisions",
                "council": "Medicare Appeals Council decisions"}
DAB_PREFIX = {"dab": "DAB No. ", "alj": "", "council": ""}


def dab_items(df: pd.DataFrame) -> list[Item]:
    out = []
    for r in df.itertuples(index=False):
        corpus = clean(r.corpus)
        no = clean(r.decision_no)
        disp = [clean(d) for d in (r.dispositions if r.dispositions is not None else []) if clean(d)]
        out.append(Item(
            board="dab", section=DAB_SECTIONS.get(corpus, corpus),
            title=(DAB_PREFIX.get(corpus, "") + no) if no else clean(r.id), url=clean(r.source_url), key=clean(r.id),
            date=to_date(r.decision_date),
            details=join(r.tribunal if corpus == "council" else "",
                         f"respondent {clean(r.respondent)}" if clean(r.respondent) else "",
                         ("outcome: " + ", ".join(disp)) if disp else ""),
            tier=3 if corpus == "dab" else None, order={"dab": 0, "council": 1, "alj": 2}.get(corpus, 3)))
    return out


DAB_COLS = ("id", "corpus", "decision_no", "decision_date", "tribunal", "respondent", "dispositions", "source_url")

BOARDS: tuple[Board, ...] = (
    Board("mspb", "Merit Systems Protection Board", "MSPB", "abigailhaddad/mspb-decisions",
          (Source("decisions.parquet", "id", "date",
                  ("id", "file", "type", "date", "docket", "case_kind", "appellant", "agency", "order_kind", "decision_number",
                   "url"),
                  mspb_items),),
          "abigailhaddad/mspb-decisions", "refresh.yml", "https://www.mspb.gov/decisions/nonprecdec.htm"),
    Board("flra", "Federal Labor Relations Authority", "FLRA", "abigailhaddad/flra-decisions",
          (Source("authority_decisions.parquet", "html_url", "issuance_date",
                  ("citation", "issuance_date", "case_number", "arbitrator", "parties_or_detail", "html_url"),
                  flra_authority_items),
           Source("fsip_decisions.parquet", "html_url", "issuance_date", ("case_number", "issuance_date", "parties", "html_url"),
                  flra_fsip_items)),
          "abigailhaddad/flra-decisions", "refresh.yml", "https://www.flra.gov/decisions/authority-decisions"),
    Board("nlrb", "National Labor Relations Board", "NLRB", "abigailhaddad/nlrb-decisions",
          (Source("decisions.parquet", "record_id", "issuance_date",
                  ("record_id", "listing", "listing_title", "citation", "case_name", "case_number", "issuance_date",
                   "jd_number", "judge", "document_url"),
                  nlrb_items),),
          "abigailhaddad/nlrb-decisions", "refresh.yml", "https://www.nlrb.gov/cases-decisions/decisions"),
    Board("cbca", "Civilian Board of Contract Appeals", "CBCA", "abigailhaddad/cbca-decisions",
          (Source("data/decisions.parquet", "id", "decision_date",
                  ("id", "case_type", "case_number", "party", "judge", "decision_type", "decision_date", "agency",
                   "decision_url"),
                  cbca_items),),
          "abigailhaddad/cbca-decisions", "refresh.yml", "https://www.cbca.gov/decisions/"),
    Board("arb", "Department of Labor Administrative Review Board", "DOL ARB", "abigailhaddad/dol-arb-decisions",
          (Source("decisions.parquet", "decision_id", "decision_date",
                  ("decision_id", "decision_date", "issued_by", "decision_title", "case_name", "arb_numbers", "program",
                   "url"),
                  arb_items),),
          "abigailhaddad/dol-arb-decisions", "refresh.yml", "https://www.dol.gov/agencies/oalj/topics/libraries/LIBARB"),
    Board("dab", "HHS Departmental Appeals Board", "HHS DAB", "abigailhaddad/hhs-dab-decisions",
          (Source("dab.parquet", "id", "decision_date", DAB_COLS, dab_items),
           Source("council.parquet", "id", "decision_date", DAB_COLS, dab_items),
           Source("alj.parquet", "id", "decision_date", DAB_COLS, dab_items)),
          "abigailhaddad/HHS_DAB_Collect-Sort", "daily.yml", "https://www.hhs.gov/about/agencies/dab/decisions/index.html"),
)

BY_KEY = {b.key: b for b in BOARDS}
