"""Hugging Face counts every range request (HfFileSystem, a parquet read over a resolve/ URL) against the account's
rate limit, so data is read in whole files with hf_hub_download, once per revision."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = sorted([*(ROOT / "src").rglob("*.py"), *(ROOT / "checks").rglob("*.py")])


def test_no_piecemeal_reads_of_hugging_face_data():
    bad = []
    for f in FILES:
        for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("#")[0]
            if "HfFileSystem" in code or re.search(r"resolve/", code) or re.search(r"read_parquet\(\s*f?[\"']https?://", code):
                bad.append(f"{f.relative_to(ROOT)}:{n}: {line.strip()}")
    assert not bad, bad


def test_the_scan_sees_the_files():
    assert any(f.name == "snapshot.py" for f in FILES) and any(f.name == "independent.py" for f in FILES)


def test_file_listing_is_one_request_per_repo_and_revision(monkeypatch):
    from boards_weekly import snapshot
    calls = []

    class Api:
        def __init__(self, **kw): pass
        def list_repo_files(self, repo, repo_type, revision): calls.append((repo, revision)); return ["a.parquet"]
    monkeypatch.setattr(snapshot, "HfApi", Api)
    snapshot._FILES.clear()
    assert snapshot.file_exists("r/x", "v1", "a.parquet") and not snapshot.file_exists("r/x", "v1", "b.parquet")
    assert snapshot.file_exists("r/x", "v1", "a.parquet") and calls == [("r/x", "v1")]
    snapshot._FILES.clear()
