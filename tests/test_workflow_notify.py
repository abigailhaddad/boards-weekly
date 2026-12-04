"""The weekly workflow's send step and failure notice come from topic-mail at the pinned commit: the send-mode action
(a dry-run dispatch skips the send; a held send exits 3 and fails the step) and the notify workflow, which opens an
issue when the run fails or is cancelled, but only for scheduled runs and real dispatches, never for example or
dry-run dispatches."""
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WF = yaml.safe_load((ROOT / ".github" / "workflows" / "weekly.yml").read_text())
PIN = "403906c"   # the pip pin (short)
SHA = "403906cd2f21644cdf8ec2ed8371ce395027fd9c"   # uses: lines need the full SHA


def test_send_step_uses_send_mode():
    step = next(s for s in WF["jobs"]["week"]["steps"] if s.get("name") == "Draft or send")
    assert step["uses"] == f"abigailhaddad/topic-mail/.github/actions/send-mode@{SHA}"
    w = step["with"]
    assert w["skip-dry-run"] is True
    assert w["example"] == "${{ inputs.example }}" and w["mode"] == "${{ inputs.mode }}"
    assert w["send-enabled"] == "${{ vars.SEND_ENABLED }}" and w["preview-to"] == "${{ secrets.PREVIEW_TO }}"
    assert "${{" not in w["run"]   # inputs reach the command through env
    assert step["env"] == {"END": "${{ inputs.end }}", "ANTHROPIC_API_KEY": "${{ secrets.ANTHROPIC_API_KEY }}"}


def test_notify_job_on_failure():
    job = WF["jobs"]["notify"]
    assert job["needs"] == "week" and job["if"] == "always()"
    assert job["uses"] == f"abigailhaddad/topic-mail/.github/workflows/notify.yml@{SHA}"
    assert job["permissions"] == {"issues": "write"}
    assert job["with"] == {"result": "${{ needs.week.result }}", "title": "Weekly board decisions run failed",
                           "example": "${{ inputs.example == true }}", "mode": "${{ inputs.mode || '' }}",
                           "scheduled": "${{ inputs.scheduled == true }}"}
    assert WF["permissions"] == {"contents": "write", "actions": "read"}   # the week job keeps its permissions


def test_topic_mail_pinned():
    assert f"topic-mail@{PIN}" in (ROOT / "pyproject.toml").read_text()


def test_a_scheduled_dispatch_acts_as_the_scheduled_run():
    # The newsletter-cron Worker (abigailhaddad/topic-mail cron-trigger/) starts the Friday run with a dispatch,
    # scheduled: true, because GitHub's schedule fired hours late or not at all. send-mode gives it the scheduled run's
    # arguments (the dispatch's dry-run default and skip-dry-run don't apply) and notify treats it as a real run.
    assert WF[True]["workflow_dispatch"]["inputs"]["scheduled"] == {
        "description": "Act as the scheduled run (used by the newsletter-cron Worker)", "type": "boolean", "default": False}
    step = next(s for s in WF["jobs"]["week"]["steps"] if s.get("name") == "Draft or send")
    assert step["with"]["scheduled"] == "${{ inputs.scheduled }}"
    text = (ROOT / ".github" / "workflows" / "weekly.yml").read_text()
    assert "event_name" not in text and "github.event.schedule" not in text
    assert set(WF[True]) == {"workflow_dispatch"}   # only the Worker schedules: no GitHub schedule
