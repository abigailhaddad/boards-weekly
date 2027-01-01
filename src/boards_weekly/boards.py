"""The boards: where each one's Hugging Face mirror is, which column identifies a decision, and how a
row becomes one line of the email. Plain code, no model.

Every value shown in the email is a field of the mirror, copied as it is (agency names in capitals are
put in title case, case-type labels and codes are put in plain words from text.yaml, and FLRA party names lose
their role labels and the "United States" before "Department": flra_parties). Nothing is taken
from the text of a decision except HHS DAB's `dispositions`, which the DAB mirror itself derives from each
decision's closing paragraph (see that dataset's card), and the HHS DAB case name, read from the caption
line each decision starts with (dab_party).
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Callable

import pandas as pd

from .text import TEXT, t


@dataclass
class Item:
    """One decision, as shown in the email."""
    board: str           # Board.key
    section: str         # sub-heading within the board (text.yaml)
    title: str           # case name, or the decision's number when the mirror has no name
    url: str
    details: list[str]   # short facts after the title, in order, each straight from a field
    date: dt.date | None # date issued, as the mirror records it
    key: str             # the mirror's identifying column for this row
    tier: int | None = None   # lead tier (digest.TIER_PHRASE) when the decision is Board-level and citable
    order: int = 0            # sort position within a section (lower first)
    also: list[str] = field(default_factory=list)  # other files the mirror has for the same decision
    cite: str = ""            # the decision's short identifier (citation, docket or case number): the link text
    about: list[str] = field(default_factory=list)  # what it's about, for the lead (case type, kind of order, outcome)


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


# kept in capitals when an all-caps name is recased (the names in flra-decisions' FSIP parties), plus Roman numerals
# and dotted initials ("U.S.", "D.C.")
ACRONYMS = set("""AFB AFGE AFL AFT ANG BOP CBP CIO CMS DCAA DDESS DHS DLA DOD DOE DOJ DOL DOT EPA FAA FBI FCI FDA FEMA FPAC
FSIP GSA HHS HUD IAM IAMAW IBT ICE IFPTE IRS LIUNA MEBA NAAE NAGE NAIL NASA NATCA NEA NFFE NIH NLRB NMEBA NOAA NTEU NUWC
NWSEO OPM POPA SEIU SSA TSA USA USAF USCIS USDA VA II III IV VI VII VIII IX XI XVIII""".split())


def _recase(w: str, i: int) -> str:
    if i and w.lower() in SMALL:
        return w.lower()
    if re.fullmatch(r"(?:[A-Z]\.){2,}[,;:)]*", w):
        return w
    parts = re.split(r"([A-Z]+)", w)
    if all(x in ACRONYMS for x in parts[1::2]) and parts[1::2]:
        return w
    low = "".join(x if x in ACRONYMS else x.lower() for x in parts)
    return low if parts[1::2] and parts[1] in ACRONYMS else low[:1].upper() + low[1:]


def title_case(s: str | None) -> str:
    """'DEPARTMENT OF HEALTH AND HUMAN SERVICES' -> 'Department of Health and Human Services'. Leaves mixed case alone."""
    s = (s or "").strip()
    if not s or any(w != w.upper() for w in s.split() if w not in SMALL):
        return s
    return " ".join(_recase(w.upper() if w.lower() not in SMALL else w, i) for i, w in enumerate(s.split()))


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

MSPB_CASE_KINDS = TEXT["mspb_case_kinds"]
MSPB_CASE_CODES = TEXT["mspb_case_codes"]


def mspb_kind(case_kind: str) -> str:
    """The mirror's case type in plain words (text.yaml). A bare code is spelled out when it's one we're sure of;
    otherwise left out, since it says nothing the docket number doesn't."""
    k = clean(case_kind)
    if k in ("", "(unknown)"):
        return ""
    if k.isdigit():
        return MSPB_CASE_CODES.get(k, "")
    return MSPB_CASE_KINDS.get(k, k)


def mspb_items(df: pd.DataFrame) -> list[Item]:
    out = []
    for r in df.itertuples(index=False):
        prec = r.type == "precedential"
        name = clean(r.appellant)
        agency = clean(r.agency)
        title = t("case_title", party=name, agency=agency) if name and agency else (name or clean(r.docket) or clean(r.file))
        kind = mspb_kind(r.case_kind)
        out.append(Item(
            board="mspb",
            section=TEXT["mspb_precedential"] if prec else TEXT["mspb_nonprecedential"],
            title=title, url=clean(r.url), key=clean(r.id), date=to_date(r.date),
            details=join(r.decision_number if prec else "", r.docket, kind, r.order_kind),
            tier=1 if prec else None, cite=clean(r.decision_number) if prec else clean(r.docket),
            about=join(kind, clean(r.order_kind).lower()),
            # nonprecedential: remand orders first (they send a case back), then by date
            order=0 if prec else (0 if clean(r.order_kind) == "Remand order" else 1)))
    return out


# ---------- FLRA ----------

FLRA_CASE_TYPES = TEXT["flra_case_types"]


def flra_case_type(case_number: str) -> str:
    m = re.search(r"-(AR|NG|CA|CO|RP)-", case_number or "")
    return FLRA_CASE_TYPES[m.group(1)] if m else ""


# The role labels FLRA puts after each party ("(Agency)", "(Charging Party/Union)"): the labels in the Authority
# mirror on 2026-12-04, alone, plural or joined by "/". Other parentheses ("(75)", "(MAC)") are kept.
FLRA_ROLES = ("Union", "Agency", "Activity", "Respondent", "Charging Party", "Charging Parties", "Petitioner",
              "Complainant", "Labor Organization", "Exclusive Representative", "Intervenor", "Incumbent Intervenor",
              "Incumbent", "Interested Party")
_ROLE = "(?:%s)s?" % "|".join(sorted(FLRA_ROLES, key=len, reverse=True))   # longest first; plurals too
_FLRA_ROLE = re.compile(r"\s*\(%s(?:\s*/\s*%s)*\)" % (_ROLE, _ROLE))


def flra_parties(s: str) -> str:
    """'United States Department of the Army, Fort Huachuca, Arizona (Agency) and American Federation of Government
    Employees, Local 1662 (Union)' -> 'Department of the Army, Fort Huachuca, Arizona and American Federation of
    Government Employees, Local 1662'. The names already say which is the agency and which the union."""
    s = _FLRA_ROLE.sub("", clean(s))
    return " ".join(re.sub(r"\bUnited States (?=Department\b)", "", s).split())


def flra_authority_items(df: pd.DataFrame) -> list[Item]:
    out = []
    for r in df.itertuples(index=False):
        out.append(Item(
            board="flra", section=TEXT["flra_authority"],
            title=flra_parties(r.parties_or_detail) or clean(r.citation), url=clean(r.html_url), key=clean(r.html_url),
            date=to_date(r.issuance_date),
            details=join(r.citation, r.case_number, flra_case_type(clean(r.case_number)),
                         t("arbitrator", name=clean(r.arbitrator)) if clean(r.arbitrator) else ""),
            tier=4, cite=clean(r.citation) or clean(r.case_number)))
    return out


def flra_fsip_items(df: pd.DataFrame) -> list[Item]:
    return [Item(board="flra", section=TEXT["flra_fsip"],
                 title=title_case(clean(r.parties)) or clean(r.case_number), url=clean(r.html_url), key=clean(r.html_url),
                 date=to_date(r.issuance_date), details=join(r.case_number), cite=clean(r.case_number))
            for r in df.itertuples(index=False)]


# ---------- NLRB ----------

NLRB_SECTIONS = TEXT["nlrb_sections"]
NLRB_CASE_TYPES = TEXT["nlrb_case_types"]


def nlrb_kind(case_number: str) -> str:
    """The case type NLRB's case number carries ("06-CA-355351": CA, a charge against an employer), in plain words
    (text.yaml nlrb_case_types); "" for a type not listed there."""
    m = re.search(r"\b\d{2}-([A-Z]{2})-\d+", case_number or "")
    return NLRB_CASE_TYPES.get(m.group(1), "") if m else ""


def nlrb_items(df: pd.DataFrame) -> list[Item]:
    out = []
    for r in df.itertuples(index=False):
        listing = clean(r.listing)
        details = join(r.citation, r.case_number) if listing == "board" else \
            join(r.case_number, r.jd_number, t("judge", name=title_case(clean(r.judge))) if clean(r.judge) else "") if listing == "alj" else \
            join(r.case_number)
        out.append(Item(
            board="nlrb", section=NLRB_SECTIONS.get(listing, clean(r.listing_title) or listing),
            title=clean(r.case_name) or clean(r.case_number), url=clean(r.document_url), key=clean(r.record_id),
            date=to_date(r.issuance_date), details=details,
            tier=6 if listing == "board" else None,
            cite=(clean(r.citation) if listing == "board" else "") or clean(r.case_number),
            order={"board": 0, "unpublished": 1, "alj": 2}.get(listing, 3),
            about=[k] if (k := nlrb_kind(clean(r.case_number))) else []))
    return out


# ---------- CBCA ----------

def cbca_items(df: pd.DataFrame) -> list[Item]:
    out = []
    for r in df.itertuples(index=False):
        dtype = clean(r.decision_type)
        full = "full board" in dtype.lower()
        party, agency = clean(r.party), title_case(clean(r.agency))
        title = t("case_title", party=party, agency=agency) if party and agency else (party or clean(r.case_number))
        out.append(Item(
            board="cbca", section=TEXT["cbca_section"],
            title=title, url=clean(r.decision_url), key=clean(r.id), date=to_date(r.decision_date),
            details=join(r.case_number, r.case_type, dtype, t("judge", name=title_case(clean(r.judge))) if clean(r.judge) else ""),
            tier=2 if full else None, order=0 if full else 1, cite=clean(r.case_number)))
    return out


# ---------- DOL ARB ----------

# DOL Office of Administrative Law Judges case-type codes used in ARB file names, spelled out (text.yaml).
ARB_PROGRAMS = TEXT["arb_programs"]


def arb_items(df: pd.DataFrame) -> list[Item]:
    out = []
    for r in df.itertuples(index=False):
        prog = clean(r.program)
        out.append(Item(
            board="arb", section=TEXT["arb_section"],
            title=clean(r.case_name) or clean(r.decision_id), url=clean(r.url), key=clean(r.decision_id),
            date=to_date(r.decision_date),
            details=join(t("arb_number", number=clean(r.arb_numbers)) if clean(r.arb_numbers) else "",
                         ARB_PROGRAMS.get(prog, prog), r.decision_title),
            tier=5 if clean(r.issued_by) == "ARB" else None,
            cite=t("arb_number", number=clean(r.arb_numbers)) if clean(r.arb_numbers) else "",
            about=[ARB_PROGRAMS[prog]] if prog in ARB_PROGRAMS else []))
    return out


# ---------- HHS DAB ----------

DAB_SECTIONS = TEXT["dab_sections"]
DAB_PREFIX = TEXT["dab_prefix"]


def dab_party(text: str, decision_no: str) -> str:
    """The case name from the decision's own caption, its first lines: "Darla Kay Byus, DAB No. 3242 (2026)" gives
    "Darla Kay Byus". Empty when the caption doesn't have that form (rulings, missing numbers)."""
    no = clean(decision_no)
    if not no:
        return ""
    head = " ".join(clean(text).split("\n\n")[0].split())
    m = re.match(rf"^(.{{2,200}}?)\s*,?\s*(?:\(\d{{4}}\),?\s*)?(?:DAB\s+)?(?:No\.?\s*)?{re.escape(no)}\b", head, re.I)
    return m.group(1).strip(" ,") if m else ""


def dab_items(df: pd.DataFrame) -> list[Item]:
    out = []
    for r in df.itertuples(index=False):
        corpus = clean(r.corpus)
        no = clean(r.decision_no)
        disp = [clean(d) for d in (r.dispositions if r.dispositions is not None else []) if clean(d)]
        cite = (DAB_PREFIX.get(corpus, "") + no) if no else clean(r.id)
        party = dab_party(getattr(r, "text", ""), no)
        resp = clean(r.respondent)
        title = (t("case_title", party=party, agency=resp) if resp else party) if party else cite
        reviews = clean(getattr(r, "reviews_decision_no", ""))
        outcome = t("outcome", outcomes=", ".join(disp)) if disp else ""
        out.append(Item(
            board="dab", section=DAB_SECTIONS.get(corpus, corpus),
            title=title, url=clean(r.source_url), key=clean(r.id),
            date=to_date(r.decision_date),
            about=join(t("reviews", number=reviews) if reviews else "", outcome),
            details=join(r.tribunal if corpus == "council" else "",
                         t("respondent", name=resp) if resp and not party else "",
                         t("reviews", number=reviews) if reviews else "", outcome),
            tier=3 if corpus == "dab" else None, order={"dab": 0, "council": 1, "alj": 2}.get(corpus, 3),
            cite=cite))
    return out


NAMES = TEXT["boards"]   # each board's name (its heading) and short name
DAB_COLS = ("id", "corpus", "decision_no", "decision_date", "tribunal", "respondent", "dispositions", "source_url",
            "reviews_decision_no", "text")

BOARDS: tuple[Board, ...] = (
    Board("mspb", NAMES["mspb"]["name"], NAMES["mspb"]["short"], "abigailhaddad/mspb-decisions",
          (Source("decisions.parquet", "id", "date",
                  ("id", "file", "type", "date", "docket", "case_kind", "appellant", "agency", "order_kind", "decision_number",
                   "url"),
                  mspb_items),),
          "abigailhaddad/mspb-decisions", "refresh.yml", "https://www.mspb.gov/decisions/nonprecdec.htm"),
    Board("flra", NAMES["flra"]["name"], NAMES["flra"]["short"], "abigailhaddad/flra-decisions",
          (Source("authority_decisions.parquet", "html_url", "issuance_date",
                  ("citation", "issuance_date", "case_number", "arbitrator", "parties_or_detail", "html_url"),
                  flra_authority_items),
           Source("fsip_decisions.parquet", "html_url", "issuance_date", ("case_number", "issuance_date", "parties", "html_url"),
                  flra_fsip_items)),
          "abigailhaddad/flra-decisions", "refresh.yml", "https://www.flra.gov/decisions/authority-decisions"),
    Board("nlrb", NAMES["nlrb"]["name"], NAMES["nlrb"]["short"], "abigailhaddad/nlrb-decisions",
          (Source("decisions.parquet", "record_id", "issuance_date",
                  ("record_id", "listing", "listing_title", "citation", "case_name", "case_number", "issuance_date",
                   "jd_number", "judge", "document_url"),
                  nlrb_items),),
          "abigailhaddad/nlrb-decisions", "refresh.yml", "https://www.nlrb.gov/cases-decisions/decisions"),
    Board("cbca", NAMES["cbca"]["name"], NAMES["cbca"]["short"], "abigailhaddad/cbca-decisions",
          (Source("data/decisions.parquet", "id", "decision_date",
                  ("id", "case_type", "case_number", "party", "judge", "decision_type", "decision_date", "agency",
                   "decision_url"),
                  cbca_items),),
          "abigailhaddad/cbca-decisions", "refresh.yml", "https://www.cbca.gov/decisions/"),
    Board("arb", NAMES["arb"]["name"], NAMES["arb"]["short"], "abigailhaddad/dol-arb-decisions",
          (Source("decisions.parquet", "decision_id", "decision_date",
                  ("decision_id", "decision_date", "issued_by", "decision_title", "case_name", "arb_numbers", "program",
                   "url"),
                  arb_items),),
          "abigailhaddad/dol-arb-decisions", "refresh.yml", "https://www.dol.gov/agencies/oalj/topics/libraries/LIBARB"),
    Board("dab", NAMES["dab"]["name"], NAMES["dab"]["short"], "abigailhaddad/hhs-dab-decisions",
          (Source("dab.parquet", "id", "decision_date", DAB_COLS, dab_items),
           Source("council.parquet", "id", "decision_date", DAB_COLS, dab_items),
           Source("alj.parquet", "id", "decision_date", DAB_COLS, dab_items)),
          "abigailhaddad/HHS_DAB_Collect-Sort", "daily.yml", "https://www.hhs.gov/about/agencies/dab/decisions/index.html"),
)

BY_KEY = {b.key: b for b in BOARDS}
