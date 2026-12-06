"""What each decision decided and why, written by Claude and accepted only if code can check it against the decision.

For each new decision whose text is in its board's mirror (TEXT_SOURCES, read at the mirror's newest commit when the
run read it, BoardWeek.text_commit: text often lands an hour to days after the decision's row),
Claude returns a structured answer: who came out ahead (`side`), one sentence on what the board did, one or two
on the crux (why), the passages it rests on (`quotes`), and whether the decision is routine. The code then checks
the answer against the decision's own text (check()):

- every quote is in the decision word for word (whitespace, quote marks, hyphens at a line break and footnote
  numbers inside a sentence are ignored);
- every number and every capitalized word in the two sentences is in the decision;
- no he, she, him, her, his or hers (a person's role or surname instead);
- no characters that could be read as email formatting, and the length limits.

A failed answer gets one retry that says which checks failed. A decision still failing is shown as its plain line:
nothing unchecked is ever printed. The run's JSON records every decision's status, the summary, its quotes, the
checks, the tries and the token use (summary_record), so a reader can audit them.

Money and reliability: summaries are reused from an earlier run of the same week (`prior`, the run's JSON in out/)
when the decision's text, the prompt and the model are unchanged; at most MAX_SUMMARIES decisions are summarized
per week, most important first (the rest are plain lines, logged); with no ANTHROPIC_API_KEY, or after
MAX_API_ERRORS API errors in a row, the email is built without summaries, the problem is logged and recorded in the
JSON (`summary_run.errors`).

Held sends (owner's rule, 2026-12-05; record() and topic_mail.LLMCheck): the email is not sent, only saved as a
draft, when any summary call still failed after both passes, when ANTHROPIC_API_KEY is missing, when more decisions
had text than MAX_SUMMARIES (the cap left some unsummarized), or when more than half of the decisions with a text
source have no usable text: its text file failed to load, the mirror records a failed fetch or extraction for it
(FAILED_TEXT), or it has no text row at all at the newest commit (not_in_text_file). One or a few of those go out as
plain lines and are logged (llm.notes). A summary that failed
its checks twice does not hold the send (the checks did their job), and neither does text the mirror says isn't
there by nature or policy (a scan with no text layer, a document robots.txt keeps it from fetching, no link).

NLRB text: the NLRB's robots.txt disallows its documents; the owner decided on 2026-12-04 that the mirror reads them
anyway (public records, no API, fetched politely), so NLRB decisions get summaries like the others.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import unicodedata
from dataclasses import dataclass
from time import sleep
from typing import Callable, Literal

import pandas as pd

from . import digest
from .boards import BOARDS, Item
from .snapshot import file_exists, local_file
from .text import YAML

MODEL = "claude-sonnet-5-5"
MAX_SUMMARIES = 40        # decisions summarized per week, most important first; the rest are plain lines
MAX_API_ERRORS = 3        # API errors in a row before the pass stops; the stopped decisions get one more pass
RETRY_PAUSE = 60          # seconds before that second pass (a timeout streak is usually the API, briefly)
MIN_TEXT_CHARS = 500      # shorter text is a stub (a cover page, an error page), not a decision
MAX_TEXT_CHARS = 150000   # most of a decision sent to Claude
MAX_TOKENS = 2000
WHAT_WORDS, CRUX_WORDS = 34, 56   # the prompt asks for 30 and 50; this much slack for a counting difference
OK_STATUSES = {"ok", "ok_pdf", "ok_ocr"}    # the mirrors' text_status values that mean the whole text was read
                                             # (ok_ocr: a scan, OCR'd; the quote check still holds it to the text)
SIDES = ("employee or union", "agency or employer", "partly each", "sent back for more proceedings",
         "no ruling on the merits", "no two sides")
SHOWN = ("shown", "cached")       # statuses whose summary is printed
# the mirrors' text_status values (prefixes) that record a fetch or extraction that went wrong, as opposed to text
# that isn't there by nature or policy ("no text layer", "not fetched: robots.txt disallows", "no document link")
FAILED_TEXT = ("fetch failed", "extract failed", "HTTP ")
API_KEY_ENV = "ANTHROPIC_API_KEY"

PROMPT = YAML["summary_prompt"]
PROMPT_SHA = hashlib.sha256((PROMPT + YAML["summary_decision_intro"] + YAML["summary_retry"] + MODEL).encode()).hexdigest()


@dataclass(frozen=True)
class TextSource:
    """Where a board's decision text is in its mirror: a file, the column that matches the decision's key, the text
    column, and the column that says whether the text is whole (None: judged by length alone)."""
    path: str
    key: str
    text: str = "text"
    status: str | None = None


TEXT_SOURCES: dict[str, tuple[TextSource, ...]] = {
    "mspb": (TextSource("text.parquet", "id", "text", "text_status"),),
    "flra": (TextSource("decision_text.parquet", "html_url", "text", "text_status"),),
    "cbca": (TextSource("data/decisions.parquet", "id", "text", "text_status"),),
    "arb": (TextSource("decision_text.parquet", "decision_id", "text", "text_status"),),
    "dab": tuple(TextSource(p, "id") for p in ("dab.parquet", "council.parquet", "alj.parquet")),
    "nlrb": (TextSource("text.parquet", "record_id", "text", "text_status"),),
}


# ---------- reading the text from the mirrors ----------

def read_text_rows(repo: str, rev: str, src: TextSource, keys: list[str]) -> pd.DataFrame:
    """The text file downloaded whole, once (snapshot.local_file), then filtered here: one request per file, never
    one per decision."""
    cols = [src.key, src.text] + ([src.status] if src.status else [])
    df = pd.read_parquet(local_file(repo, rev, src.path), columns=cols)
    return df[df[src.key].isin(keys)]


def load_texts(weeks, reader: Callable = read_text_rows) -> dict[str, dict]:
    """{decision url: {"text": str | None, "why": reason there is none}} for every listed decision, read at the
    mirror's newest commit when the run read it (text_commit; the decisions themselves are picked at the
    window-end commit). Owner's call 2026-12-05: text that landed after the window still counts; text still
    missing at that commit is an item failure (text_failed)."""
    out: dict[str, dict] = {}
    for w in weeks:
        if not w.items:
            continue
        sources = TEXT_SOURCES.get(w.board.key)
        if not sources:
            for it in w.items:
                out[it.url] = {"text": None, "why": "no_text_source"}
            continue
        found: dict[str, tuple[str, str | None]] = {}
        error = None
        keys = sorted({it.key for it in w.items})
        for src in sources:
            try:
                rev = w.text_commit or w.commit
                if not file_exists(w.board.hf_repo, rev, src.path):
                    continue
                df = reader(w.board.hf_repo, rev, src, keys)
            except Exception as exc:   # an unreadable text file costs this board's summaries, nothing else
                error = f"{type(exc).__name__}"
                print(f"WARNING summaries: {w.board.key} {src.path}: {exc!r}", file=sys.stderr)
                continue
            for r in df.to_dict("records"):
                txt = r[src.text]
                txt = "" if txt is None or (isinstance(txt, float) and pd.isna(txt)) else str(txt)
                found[str(r[src.key])] = (txt, r.get(src.status) if src.status else None)
        for it in w.items:
            if it.key not in found:
                out[it.url] = {"text": None, "why": f"text_unreadable: {error}" if error else "not_in_text_file"}
                continue
            txt, status = found[it.key]
            if status is not None and status not in OK_STATUSES:
                out[it.url] = {"text": None, "why": f"text_status: {status}"}
            elif len(txt.strip()) < MIN_TEXT_CHARS:
                out[it.url] = {"text": None, "why": f"text_too_short: {len(txt.strip())} characters"}
            else:
                out[it.url] = {"text": txt, "why": None}
    return out


# ---------- the checks ----------

def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace("‑", "-").replace("‐", "-").replace("­", "")
    s = re.sub(r"-\s*\n\s*", "-", s)        # a word hyphenated at a line break
    return re.sub(r"\s+", " ", s).strip().lower()


# Words a sentence may capitalize without the decision having them (sentence starts, the board's own name): text.yaml.
STOP = set(YAML["summary_stop_words"])
PRONOUN = re.compile(r"\b(he|she|him|her|his|hers|himself|herself)\b", re.I)
FORMATTING = re.compile(r"[*_\[\]<>`|\\\n\r]")   # email formatting a sentence must not carry


def forms(text: str) -> tuple[str, str]:
    """The decision as it reads, and again without footnote numbers sitting inside a sentence."""
    t = norm(text)
    return t, re.sub(r"(?<=[a-z,;]) \d{1,2} (?=[a-z])", " ", t)


def check(r: dict, text: str) -> list[str]:
    """Problems with an answer (empty = every check passed)."""
    t, t2 = forms(text)
    probs = []
    if r.get("side") not in SIDES:
        probs.append(f"side is not one of the allowed values: {r.get('side')!r}")
    if not (r.get("what_happened") or "").strip() or not (r.get("crux") or "").strip():
        probs.append("what_happened or crux is empty")
    if not r.get("quotes"):
        probs.append("no quotes")
    for q in r.get("quotes") or []:
        if not norm(q) or (norm(q) not in t and norm(q) not in t2):
            probs.append(f"quote not in decision: {q[:80]!r}")
    prose = f"{r.get('what_happened', '')} {r.get('crux', '')}"
    for n in re.findall(r"\d[\d,.]*\d|\d", prose):
        if n.rstrip(".,") not in t:
            probs.append(f"number not in decision: {n}")
    for w in re.findall(r"\b[A-Z][A-Za-z'’\-]+\b", prose):
        w = re.sub(r"['’]s?$", "", w)                       # Adams's, Protection's
        if w.lower() not in STOP and w.lower() not in t:
            probs.append(f"word not in decision: {w}")
    m = PRONOUN.search(prose)
    if m:
        probs.append(f"gendered pronoun: {m.group(0)}")
    if FORMATTING.search(prose):
        probs.append("formatting characters in the sentences")
    if len(r.get("what_happened", "").split()) > WHAT_WORDS:
        probs.append("what_happened too long")
    if len(r.get("crux", "").split()) > CRUX_WORDS:
        probs.append("crux too long")
    return probs


# ---------- asking Claude ----------

_CLIENT = None


def client():
    """The run's one model client: topic_mail.anthropic_client retries overloads and rate limits for minutes (a
    600 s waiting budget shared by the process) before a failed call holds the send. Built on first use."""
    global _CLIENT
    if _CLIENT is None:
        import topic_mail
        _CLIENT = topic_mail.anthropic_client()
    return _CLIENT


def ask_claude(text: str, prev: dict | None = None, probs: list[str] | None = None) -> tuple[dict, dict]:
    """One structured call: (answer, token use). `prev` and `probs` make it the retry."""
    from pydantic import BaseModel

    class Answer(BaseModel):
        side: Literal[SIDES]   # type: ignore[valid-type]
        what_happened: str
        crux: str
        quotes: list[str]
        routine: bool

    msgs = [{"role": "user", "content": YAML["summary_decision_intro"] + text[:MAX_TEXT_CHARS]}]
    if prev:
        msgs += [{"role": "assistant", "content": json.dumps(prev)},
                 {"role": "user", "content": YAML["summary_retry"].format(problems="; ".join(probs or []))}]
    r = client().beta.messages.parse(model=MODEL, max_tokens=MAX_TOKENS, system=PROMPT, messages=msgs,
                                     output_format=Answer)
    if r.parsed_output is None:
        raise ValueError("the answer could not be parsed")
    return r.parsed_output.model_dump(), {"input_tokens": r.usage.input_tokens, "output_tokens": r.usage.output_tokens}


# ---------- one week ----------

def priority(weeks, lead_item: Item | None) -> list[Item]:
    """Every listed decision, most important first: the lead, then board-level decisions, other decisions and judges'
    decisions, boards in their usual order."""
    order = {b.key: i for i, b in enumerate(BOARDS)}
    items = [it for w in weeks for it in w.items]
    return sorted(items, key=lambda it: (it is not lead_item, digest.GROUPS.index(digest.group_of(it)),
                                         order[it.board], digest.sort_key(it)))


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _one(it: Item, rec: dict, text: str, ask: Callable, run: dict, shown: dict) -> bool:
    """Ask for one decision's summary (one retry if the checks fail) and record the outcome in rec. False on an API
    error (rec["status"] == "api_error"), True otherwise."""
    rec.update(model=MODEL, prompt_sha256=PROMPT_SHA, usage={"input_tokens": 0, "output_tokens": 0, "calls": 0})
    try:
        answer, u = ask(text)
        _add(rec, run, u)
        probs = check(answer, text)
        rec.update(tries=1, first_problems=probs)
        if probs:   # one retry, told what failed
            answer, u = ask(text, {k: answer[k] for k in ("side", "what_happened", "crux", "quotes", "routine")}, probs)
            _add(rec, run, u)
            probs = check(answer, text)
            rec["tries"] = 2
    except Exception as exc:
        rec.update(status="api_error", reason=f"{type(exc).__name__}: {str(exc)[:200]}")
        msg = f"{it.board} {it.cite or it.url}: {type(exc).__name__}"
        run["errors"].append(msg)
        print(f"WARNING summaries: {msg}", file=sys.stderr)
        return False
    rec.pop("reason", None)
    rec.update(answer=answer, problems=probs)
    if probs:
        rec["status"] = "failed_checks"
        print(f"summaries: {it.board} {it.cite or it.url} failed its checks twice; plain line", file=sys.stderr)
    else:
        rec["status"] = "shown"
        shown[it.url] = answer
    return True


def summarize(weeks, texts: dict[str, dict], prior: dict | None = None, ask: Callable | None = None,
              cap: int | None = None, environ=None) -> dict:
    """Summaries for the week's listed decisions (collapsed already: digest.collapse). Returns
    {"shown": {url: answer}, "records": {url: record}, "run": {...}}; only `shown` reaches the email, and only
    answers whose checks all passed. `ask` replaces the Claude call (tests); with the default and no
    ANTHROPIC_API_KEY, nothing is asked and the failure is recorded."""
    cap = MAX_SUMMARIES if cap is None else cap
    environ = os.environ if environ is None else environ
    prior = prior or {}
    live = ask is not None or bool(environ.get(API_KEY_ENV))
    ask = ask or ask_claude
    shown, records = {}, {}
    run = {"model": MODEL, "prompt_sha256": PROMPT_SHA, "cap": cap, "decisions": 0, "eligible": 0, "calls": 0,
           "input_tokens": 0, "output_tokens": 0, "errors": []}
    lead = digest.lead_top(digest.pick_lead([w for w in weeks if w.items]))
    items = priority(weeks, lead)
    run["decisions"] = len(items)
    errors_in_a_row, considered = 0, 0
    retry = []   # (item, text) whose call failed or was skipped after errors: one more pass at the end
    for it in items:
        rec = {"url": it.url, "board": it.board, "cite": it.cite, "title": it.title}
        records[it.url] = rec
        info = texts.get(it.url) or {"text": None, "why": "no_text_source"}
        if info["text"] is None:
            rec.update(status="no_text_source" if info["why"] == "no_text_source" else "no_text", reason=info["why"])
            continue
        run["eligible"] += 1
        text = info["text"]
        rec.update(text_chars=len(text), text_sha256=sha(text))
        considered += 1
        if considered > cap:
            rec.update(status="over_cap", reason=f"more than {cap} decisions this week")
            continue
        old = prior.get(it.url)
        if old and old.get("status") in SHOWN and old.get("text_sha256") == rec["text_sha256"] \
                and old.get("prompt_sha256") == PROMPT_SHA and old.get("model") == MODEL and old.get("answer"):
            rec.update({k: old.get(k) for k in ("model", "prompt_sha256", "answer", "tries", "first_problems",
                                                "problems")}, status="cached", usage_when_made=old.get("usage"),
                       usage={"input_tokens": 0, "output_tokens": 0, "calls": 0})
            shown[it.url] = old["answer"]
            continue
        if not live:
            rec.update(status="no_api_key", reason=f"{API_KEY_ENV} is not set")
            continue
        if errors_in_a_row >= MAX_API_ERRORS:
            rec.update(status="skipped_after_errors", reason=f"{MAX_API_ERRORS} API errors in a row")
            retry.append((it, text))
            continue
        errors_in_a_row = 0 if _one(it, rec, text, ask, run, shown) else errors_in_a_row + 1
        if rec["status"] == "api_error":
            retry.append((it, text))
            if errors_in_a_row == MAX_API_ERRORS:
                run["errors"].append(f"stopped after {MAX_API_ERRORS} API errors in a row; the rest get a second pass")
    if retry:   # the second pass: errors from the first pass are kept in run["errors"]; the records show the outcome
        print(f"summaries: second pass for {len(retry)} decisions after {RETRY_PAUSE}s", file=sys.stderr)
        sleep(RETRY_PAUSE)
        errors_in_a_row = 0
        for it, text in retry:
            rec = records[it.url]
            if errors_in_a_row >= MAX_API_ERRORS:
                rec.update(status="skipped_after_errors", reason=f"{MAX_API_ERRORS} API errors in a row, twice")
                continue
            rec["first_pass"] = rec.get("reason") or rec["status"]
            errors_in_a_row = 0 if _one(it, rec, text, ask, run, shown) else errors_in_a_row + 1
            if errors_in_a_row == MAX_API_ERRORS:
                run["errors"].append(f"second pass stopped after {MAX_API_ERRORS} API errors in a row")
        # an error the second pass made good is not a problem for the run: move it to run["recovered"]
        ok = {f"{it.board} {it.cite or it.url}: " for it, _ in retry
              if records[it.url]["status"] not in ("api_error", "skipped_after_errors")}
        run["recovered"] = [e for e in run["errors"] if any(e.startswith(k) for k in ok)]
        run["errors"] = [e for e in run["errors"] if e not in run["recovered"]]
        if len(ok) == len(retry):
            run["errors"] = [e for e in run["errors"] if not e.startswith("stopped after")]
    if not live and run["eligible"] and any(r.get("status") == "no_api_key" for r in records.values()):
        run["errors"].append(f"{API_KEY_ENV} is not set")
        print(f"WARNING summaries: {API_KEY_ENV} is not set; the email is built without summaries", file=sys.stderr)
    run["counts"] = {s: sum(1 for r in records.values() if r["status"] == s) for s in sorted({r["status"] for r in records.values()})}
    run["shown"] = len(shown)
    import topic_mail
    run["retry_waited_s"] = round(topic_mail.retry_waited(), 1)   # seconds spent waiting to retry model calls
    over = run["counts"].get("over_cap", 0)
    if over:
        print(f"WARNING summaries: cap of {cap} reached; {over} more decisions are plain lines", file=sys.stderr)
    return {"shown": shown, "records": records, "run": run}


def text_failed(why: str | None) -> bool:
    """Whether a decision's missing text is a failed read, fetch or extraction (holds the send) rather than text
    that isn't there (load_texts' reasons). A decision the board lists whose text still isn't in the mirror at its
    newest commit (not_in_text_file) is one too. Each is one item failing upstream (LLMCheck.item_failed): it doesn't
    hold the send unless more than half of the decisions with a text source fail."""
    why = why or ""
    if why.startswith("text_unreadable") or why == "not_in_text_file":
        return True
    return why.startswith("text_status: ") and why[len("text_status: "):].startswith(FAILED_TEXT)


def record(llm, sm: dict) -> None:
    """Add the week's summary outcomes (summarize()'s result) to llm, a topic_mail.LLMCheck: each call that still
    failed (holds), each decision whose text is missing or failed to load, fetch or extract (item_failed: holds only
    past half of the decisions with a text source), and the cap if it left decisions out (holds). A missing key is
    LLMCheck's own problem already. The item count is every listed decision except the no_text_source ones."""
    over = 0
    llm.items(sum(1 for r in sm["records"].values() if r["status"] != "no_text_source"))
    for rec in sm["records"].values():
        label = f"{rec['board']} {rec.get('cite') or rec['url']}"
        status = rec["status"]
        if status in ("api_error", "skipped_after_errors"):
            llm.failed(f"summary {label}", rec.get("reason") or status)
        elif status == "no_text" and text_failed(rec.get("reason")):
            llm.item_failed(f"text {label}", rec.get("reason"))
        elif status == "over_cap":
            over += 1
        elif status in SHOWN or status == "failed_checks":
            llm.ok()
    if over:   # the cap is there for cost: a week it cuts short is held, not sent with plain lines
        llm.capped("summaries", f"{over} decisions with text past the cap of {sm['run']['cap']}")


def _add(rec: dict, run: dict, u: dict) -> None:
    for k in ("input_tokens", "output_tokens"):
        rec["usage"][k] += u.get(k, 0)
        run[k] += u.get(k, 0)
    rec["usage"]["calls"] += 1
    run["calls"] += 1
