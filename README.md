# boards-weekly

The "Board decisions this week" topic of the Federal Data Stories newsletter: every Friday, the decisions that six
federal boards' Hugging Face mirrors first recorded in the past seven days. Code only; no model writes any of it.

Boards and mirrors: MSPB, FLRA (Authority and Impasses Panel), NLRB, CBCA, DOL ARB, HHS DAB (Board, ALJs, Medicare
Appeals Council). How the list is made, in plain words: [methods/boards.md](methods/boards.md), shown on
[data-stories.abigailhaddad.com/boards](https://data-stories.abigailhaddad.com/boards/#how).

```bash
pip install -e ".[test,check]"
boards-weekly --out out                       # dry run for the last Friday-to-Friday week
boards-weekly --end 2026-11-27T14:00:00Z      # a given week
python checks/independent.py out/<week>.json  # recount with separate code
pytest
```

- `src/boards_weekly/boards.py`: each board's files, key column, and how a row becomes a line.
- `snapshot.py`: "new" = key in the mirror's newest commit at or before the week's end, not in the newest at or
  before its start. Backfill and rebuild guards.
- `coverage.py`: whether each mirror's refresh job ran successfully during the week.
- `digest.py`: the lead rule and the email.
- `run.py`: CLI; sends through [topic-mail](https://github.com/abigailhaddad/topic-mail).

The workflow (`.github/workflows/weekly.yml`) runs Fridays 14:00 UTC, builds the email, recounts it with
`checks/independent.py`, then saves a Buttondown draft, or sends when the repository variable `SEND_ENABLED` is
`true`. Real sends are saved to `posts/boards/` for the site.
