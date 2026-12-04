"""The week an edition covers goes in the post's front matter (`period`), not the subject (2026-11-30): the hub
labels boards' example editions with it, since the week ends on a Friday. topic-mail's reader is the hub's
(same rules: JSON string values, no key twice)."""
import json

from topic_mail import posts

from boards_weekly import run

def test_period_is_added_once_and_parses(tmp_path):
    p = posts.write_post(tmp_path, "Board decisions this week", "boards", "2026-11-23",
                         "Board decisions: Seantoya Hinton v. Department of Agriculture", "body\n",
                         sent_at="2026-11-28T14:00:00Z")
    assert run.add_front_matter(p, run.PERIOD_KEY, "Week ending Nov 27")
    assert not run.add_front_matter(p, run.PERIOD_KEY, "Week ending Nov 27")   # a rerun doesn't add it twice
    meta, body = posts.parse_front_matter(p.read_text())
    assert meta["period"] == "Week ending Nov 27" and meta["subject"].startswith("Board decisions: ")
    assert body == "body\n"


def test_send_writes_the_period_into_the_post(tmp_path, monkeypatch):
    import topic_mail
    monkeypatch.chdir(tmp_path)
    end = "2026-11-27T14:00:00Z"
    meta = {"edition": "2026-11-23", "period": "Week ending Nov 27", "quiet": False,
            "boards": {"mspb": {"listed": 1, "coverage": {"covered": True}}}}
    monkeypatch.setattr(run, "build", lambda e, **kw: {"meta": meta, "subject": "Board decisions: X v. Y", "body": "B"})
    monkeypatch.setattr(topic_mail, "send", lambda *a, **k: {"action": "sent", "status": "about_to_send"})
    assert run.main(["--end", end, "--mode", "send", "--out", str(tmp_path / "out")]) == 0
    meta_out, _ = posts.parse_front_matter((tmp_path / "posts" / "boards" / "2026-11-23.md").read_text())
    assert meta_out["period"] == "Week ending Nov 27" and meta_out["subject"] == "Board decisions: X v. Y"
    assert json.loads((tmp_path / "out" / "2026-11-23.json").read_text())["period"] == "Week ending Nov 27"
