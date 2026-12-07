"""Second, independent count of each board's new decisions for one week. Shares no code with the digest.

    python checks/independent.py out/2026-11-23.json

The digest finds commits with huggingface_hub and diffs keys with pandas. This check finds the commits with
the Hub's REST API (requests), diffs the keys in DuckDB SQL over the downloaded files, and compares the
result with the digest's saved meta (new keys per file). Where a mirror's commit messages carry counts
(MSPB "+N decisions", NLRB "+N new"), it also sums those over the week's commits. Exit status 1 on any gap.
"""
import datetime as dt
import json
import re
import sys

import duckdb
import requests
from huggingface_hub import hf_hub_download
from huggingface_hub.errors import EntryNotFoundError

FILES = {  # board: (hf repo, [(file, key column)])
    "mspb": ("abigailhaddad/mspb-decisions", [("decisions.parquet", "id")]),
    "flra": ("abigailhaddad/flra-decisions", [("authority_decisions.parquet", "html_url"),
                                              ("fsip_decisions.parquet", "html_url")]),
    "nlrb": ("abigailhaddad/nlrb-decisions", [("decisions.parquet", "record_id")]),
    "cbca": ("abigailhaddad/cbca-decisions", [("data/decisions.parquet", "id")]),
    "arb": ("abigailhaddad/dol-arb-decisions", [("decisions.parquet", "decision_id")]),
    "dab": ("abigailhaddad/hhs-dab-decisions", [("dab.parquet", "id"), ("council.parquet", "id"), ("alj.parquet", "id")]),
}
MESSAGE_COUNT = {"mspb": r"\+(\d+) decisions", "nlrb": r"Refresh: \+(\d+) new"}


def hub_commits(repo):
    r = requests.get(f"https://huggingface.co/api/datasets/{repo}/commits/main", timeout=60)
    r.raise_for_status()
    return [(c["id"], dt.datetime.fromisoformat(c["date"].replace("Z", "+00:00")), c["title"]) for c in r.json()]


def main(meta_path):
    meta = json.load(open(meta_path))
    start = dt.datetime.fromisoformat(meta["window_start"])
    end = dt.datetime.fromisoformat(meta["window_end"])
    con = duckdb.connect()
    gaps = 0
    for board, (repo, files) in FILES.items():
        cs = hub_commits(repo)
        cur = next((c for c in cs if c[1] <= end), None)
        base = next((c for c in cs if c[1] <= start), None)
        m = meta["boards"][board]
        if cur[0] != m["commit"] or (base and base[0]) != m["base_commit"]:
            print(f"GAP {board}: commits differ: check {cur[0][:8]}/{base and base[0][:8]} "
                  f"vs digest {m['commit'] and m['commit'][:8]}/{m['base_commit'] and m['base_commit'][:8]}")
            gaps += 1
        digest_new = {f["path"]: set(f["new_keys"]) for f in m["files"]}
        total = 0
        for path, key in files:
            if base is None or base[0] == cur[0]:
                new = set()
            else:
                # whole files downloaded once each (cached by revision): range requests count one by one against
                # the Hugging Face rate limit
                u = lambda c: hf_hub_download(repo, path, repo_type="dataset", revision=c[0])
                try:
                    new = {r[0] for r in con.sql(
                        f"select distinct {key} from read_parquet('{u(cur)}') "
                        f"except select {key} from read_parquet('{u(base)}')").fetchall()}
                except (EntryNotFoundError, duckdb.Error) as exc:   # a file missing at a revision, as before
                    if isinstance(exc, EntryNotFoundError) or "404" in str(exc) or "No files found" in str(exc):
                        new = set()
                    else:
                        raise
            total += len(new)
            d = digest_new.get(path, set())
            ok = new == d
            gaps += not ok
            print(f"{'ok ' if ok else 'GAP'} {board} {path}: check {len(new)} new, digest {len(d)}"
                  + ("" if ok else f"; only in check {sorted(new - d)[:5]}, only in digest {sorted(d - new)[:5]}"))
        listed_plus = m["listed"] + m["backfill"]
        rebuilt = any(f["rebuilt"] for f in m["files"])
        left_out = m["backfill"] + m.get("undated", 0)
        if not rebuilt and len(set(m["listed_keys"])) + left_out != total:
            print(f"GAP {board}: listed {len(set(m['listed_keys']))} + older or undated {left_out} != {total} new")
            gaps += 1
        if board in MESSAGE_COUNT:
            n = sum(int(x.group(1)) for c in cs if start < c[1] <= end
                    for x in [re.search(MESSAGE_COUNT[board], c[2])] if x)
            ok = n == total
            gaps += not ok
            print(f"{'ok ' if ok else 'GAP'} {board} commit messages in the week: +{n} vs {total} new keys")
    print("no gaps" if not gaps else f"{gaps} gap(s)")
    return 1 if gaps else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
