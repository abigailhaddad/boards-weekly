"""Health of this week's decisions in the mirrors: are they complete, not just present? Shares no code with the digest.

    python checks/mirror_health.py out/2026-11-30.json [out/2026-11-30.md]

For each board, reads the mirror at the exact commits the digest used (fields at the window-end commit, text at the
newest commit when the run read it, `text_commit`) and, for the decisions new this week
(the run's JSON lists their keys per file), reports:

- fields: every field a line of the email needs is filled (an empty FSIP `parties` showed only a case number);
- text: the decision's full text is in the mirror (MSPB and NLRB mirrors had none; FLRA's lagged a week);
- the email, if given: every list starts after a blank line (Buttondown ran the Dec 4 lists into one paragraph),
  and every decision link answers (HTTP status below 400), except on sites that refuse all scripts (NO_SCRIPTS),
  whose links are listed as not checked.

- summaries: the run's JSON says whether the summaries (Claude) were made: a missing ANTHROPIC_API_KEY or API errors
  are problems (since 2026-12-06 they also hold the send before it happens: run.py, topic_mail.LLMCheck); a summary
  that failed its checks twice is not (its decision was shown as a plain line; the check did its job) and is only
  counted;

Exit status 1 on any problem not in KNOWN_GAPS. A known gap is still printed every week, so it isn't forgotten;
remove its entry when the mirror is fixed. The weekly workflow runs this before the send: a problem here blocks the
email, turns the run red and opens an issue.
"""
import json
import re
import sys
import urllib.request

import pandas as pd
from huggingface_hub import hf_hub_download, list_repo_files

REPOS = {"mspb": "abigailhaddad/mspb-decisions", "flra": "abigailhaddad/flra-decisions",
         "nlrb": "abigailhaddad/nlrb-decisions", "cbca": "abigailhaddad/cbca-decisions",
         "arb": "abigailhaddad/dol-arb-decisions", "dab": "abigailhaddad/hhs-dab-decisions"}

# file in the mirror: (its key column, fields that must be filled on a new row)
FIELDS = {
    ("mspb", "decisions.parquet"): ("id", ["appellant", "agency", "docket", "date", "url", "case_kind"]),
    ("flra", "authority_decisions.parquet"): ("html_url", ["citation", "case_number", "issuance_date", "parties_or_detail"]),
    ("flra", "fsip_decisions.parquet"): ("html_url", ["case_number", "issuance_date", "parties"]),
    ("nlrb", "decisions.parquet"): ("record_id", ["case_name", "case_number", "issuance_date", "document_url"]),
    ("cbca", "data/decisions.parquet"): ("id", ["case_number", "party", "agency", "decision_date", "decision_url"]),
    ("arb", "decisions.parquet"): ("decision_id", ["case_name", "decision_date", "url"]),
    ("dab", "dab.parquet"): ("id", ["decision_date", "source_url"]),
    ("dab", "alj.parquet"): ("id", ["decision_date", "source_url"]),
    ("dab", "council.parquet"): ("id", ["decision_date", "source_url"]),
}
EMPTY = {"", "(unknown)", "nan", "None", "NaT"}

# Where each board's text is: (file, key column in that file, key column of the decisions file, column of text
# length). None: the same file as the decisions. A decision has text when the length is at least MIN_TEXT_CHARS.
TEXT = {
    "mspb": ("text.parquet", "id", "id", "text_chars"),
    "flra": ("decision_text.parquet", "html_url", "html_url", "text_chars"),
    "nlrb": ("text.parquet", "record_id", "record_id", "text_chars"),
    "cbca": (None, "id", "id", "text_chars"),
    "arb": (None, "decision_id", "decision_id", "text_chars"),
    "dab": (None, "id", "id", "num_chars"),
}
MIN_TEXT_CHARS = 500   # shorter is a stub (a cover page, an error page), not a decision
MIN_TEXT_SHARE = 0.9   # a board's new decisions with text, at least this share

# Known gaps, printed every week but not failing the run. Each says when it was found; delete it once fixed.
KNOWN_GAPS = {
    ("nlrb", "text"): "2026-12-04: the NLRB mirror has no text yet (being added)",
}


# Sites that refuse every script, so their links can't be checked from here; listed as unchecked each week.
NO_SCRIPTS = {"www.dol.gov": "2026-12-25: refuses GitHub's runners; an ARB decision link opened in a browser that day",
              "www.hhs.gov": "2026-12-04: answers 403 Access Denied to any script (Akamai), whatever the client",
              "www.flra.gov": "2026-12-04: answers 403 to GitHub's runners (the same block that stops the FLRA mirror's "
                              "refresh there); the links answer 200 from elsewhere"}


def filled(v) -> bool:
    return v is not None and not (isinstance(v, float) and pd.isna(v)) and str(v).strip() not in EMPTY


def read(repo, path, rev, columns=None):
    return pd.read_parquet(hf_hub_download(repo, path, repo_type="dataset", revision=rev), columns=columns)


def board_problems(board, m):
    """(problems, known) for one board's new decisions this week."""
    repo, rev = REPOS[board], m["commit"]
    out, known = [], []
    new_by_file = {f["path"]: set(f["new_keys"]) for f in m["files"] if f.get("new_keys")}
    listed = set(m["listed_keys"])
    if not listed:
        return out, known
    trev = m.get("text_commit") or rev   # runs before 2026-12-05 read text at the window-end commit
    files = set(list_repo_files(repo, repo_type="dataset", revision=rev))
    tfiles = files if trev == rev else set(list_repo_files(repo, repo_type="dataset", revision=trev))
    for path, keys in new_by_file.items():
        keys &= listed   # backfill (old decisions added late) isn't in the email
        if not keys or (board, path) not in FIELDS:
            continue
        key, need = FIELDS[(board, path)]
        df = read(repo, path, rev)
        rows = df[df[key].astype(str).isin(keys)]
        for col in need:
            bad = rows[~rows[col].map(filled)] if col in rows else rows
            # one row the board left blank is logged, not a reason to hold the email (owner's rule: don't block for
            # one item broken on the government side); a field blank on most of several new rows is our parser
            if len(bad):
                broken = len(bad) > 1 and len(bad) > len(rows) / 2
                msg = f"{board} {path}: {col} empty on {len(bad)} of {len(rows)} new rows: {sorted(bad[key].astype(str))[:5]}"
                (known if (board, path, col) in KNOWN_GAPS or not broken else out).append(msg)
    tfile, tkey, dkey, tlen = TEXT[board]
    gap = (board, "text")
    if tfile and tfile not in tfiles:
        (known if gap in KNOWN_GAPS else out).append(f"{board}: no {tfile} in the mirror")
        return out, known
    have = set()
    for path in ([tfile] if tfile else [p for (b, p) in FIELDS if b == board and p in tfiles]):
        t = read(repo, path, trev)
        if tlen in t:
            have |= set(t.loc[t[tlen].fillna(0) >= MIN_TEXT_CHARS, tkey].astype(str))
    missing = sorted(listed - have)
    share = 1 - len(missing) / len(listed)
    if share < MIN_TEXT_SHARE:
        msg = f"{board}: text for {len(listed) - len(missing)} of {len(listed)} new decisions ({share:.0%}); without: {missing[:5]}"
        (known if gap in KNOWN_GAPS else out).append(msg)
    return out, known


def summary_problems(meta):
    """(problems, notes) about the summaries in the run's JSON. Errors (no key, API errors) are problems; a
    decision whose summary failed its checks, had no text or was over the cap is a note."""
    run = meta.get("summary_run")
    if run is None:
        return [], ["no summary_run in the run's JSON (an earlier format?)"]
    problems = [f"summaries: {e}" for e in run.get("errors", [])]
    counts = run.get("counts", {})
    notes = [f"summaries: {run.get('shown', 0)} shown of {run.get('decisions', 0)} decisions; "
             + ", ".join(f"{n} {k}" for k, n in counts.items())
             + f"; {run.get('input_tokens', 0)} input and {run.get('output_tokens', 0)} output tokens in {run.get('calls', 0)} calls"]
    return problems, notes


def email_problems(md):
    """(problems, unchecked links)."""
    out, unchecked = [], []
    lines = md.split("\n")
    glued = [a for a, b in zip(lines, lines[1:]) if b.startswith("- ") and a.strip() and not a.startswith("- ")]
    if glued:
        out.append(f"email: a list follows a non-blank line (renders as one paragraph): {glued[:3]}")
    links = [u for u in re.findall(r"\]\((https?://[^)]+)\)", md) if "data-stories" not in u and "github.com" not in u]
    for u in dict.fromkeys(links):
        host = re.sub(r"^https?://([^/]+).*", r"\1", u)
        if host in NO_SCRIPTS:
            unchecked.append(u)
            continue
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "newsletter-link-check"})
            code = urllib.request.urlopen(req, timeout=30).status
        except urllib.error.HTTPError as e:
            code = e.code
        except Exception as e:   # a link that can't be reached is a problem, not a skip
            code = type(e).__name__
        if not isinstance(code, int) or code >= 400:
            out.append(f"email: link answers {code}: {u}")
    return out, unchecked


def main(meta_path, md_path=None):
    meta = json.load(open(meta_path))
    problems, known = [], []
    for board, m in meta["boards"].items():
        if m.get("problem") or not m.get("commit"):
            continue   # the email already names a mirror that couldn't be read (coverage.py)
        p, k = board_problems(board, m)
        problems += p
        known += k
        print(f"{'ok ' if not p else 'GAP'} {board}: {m['listed']} new" + "".join(f"\n    {x}" for x in p + k))
    sp, notes = summary_problems(meta)
    problems += sp
    print(("ok  " if not sp else "GAP ") + "summaries" + "".join(f"\n    {x}" for x in sp + notes))
    if md_path:
        e, unchecked = email_problems(open(md_path).read())
        problems += e
        print(("ok  email: lists and links" if not e else "GAP email") + "".join(f"\n    {x}" for x in e))
        for u in unchecked:
            known.append(f"link not checked ({NO_SCRIPTS[re.sub(r'^https?://([^/]+).*', r'\1', u)]}): {u}")
    if known:
        print("Not failing (known gaps, single blank fields, unchecked links):\n" + "\n".join(f"  - {x}" for x in known))
    print("healthy" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
