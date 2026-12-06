# boards-weekly

The weekly "Board decisions this week" topic of the Federal Data Stories newsletter: decisions newly recorded in the Hugging Face mirrors of several federal boards' websites. For each decision whose text is in its mirror, Claude writes what happened and why; code accepts it only if every quote and detail checks against the decision's own text, so nothing unchecked is printed. Everything else is written by code.

## Links

- Datasets: [mspb-decisions](https://huggingface.co/datasets/abigailhaddad/mspb-decisions), [flra-decisions](https://huggingface.co/datasets/abigailhaddad/flra-decisions), [nlrb-decisions](https://huggingface.co/datasets/abigailhaddad/nlrb-decisions), [cbca-decisions](https://huggingface.co/datasets/abigailhaddad/cbca-decisions), [dol-arb-decisions](https://huggingface.co/datasets/abigailhaddad/dol-arb-decisions), [hhs-dab-decisions](https://huggingface.co/datasets/abigailhaddad/hhs-dab-decisions)
- Newsletter topic and past editions: [data-stories.abigailhaddad.com/boards/](https://data-stories.abigailhaddad.com/boards/)
- How the email is made: [data-stories.abigailhaddad.com/boards/#how](https://data-stories.abigailhaddad.com/boards/#how)
- Sign up: [data-stories.abigailhaddad.com/#subscribe](https://data-stories.abigailhaddad.com/#subscribe)

## How it works

- Boards and mirrors: [src/boards_weekly/boards.py](src/boards_weekly/boards.py)
- What counts as new: [src/boards_weekly/snapshot.py](src/boards_weekly/snapshot.py)
- Whether each mirror refreshed: [src/boards_weekly/coverage.py](src/boards_weekly/coverage.py)
- The email: [src/boards_weekly/digest.py](src/boards_weekly/digest.py), [src/boards_weekly/run.py](src/boards_weekly/run.py), sent through [topic-mail](https://github.com/abigailhaddad/topic-mail)
- Email wording (topic name, subject, board names, headings, labels, every sentence): [src/boards_weekly/text.yaml](src/boards_weekly/text.yaml)
- Summaries (the prompt is in text.yaml; the model, the checks, the cap and the cache are in the code): [src/boards_weekly/summaries.py](src/boards_weekly/summaries.py)
- Held sends: if a summary call fails after its retries, the API key is missing, the cap leaves decisions out, a whole mirror can't be read, or more than half of the decisions with a text source have no usable text (missing from the mirror, or its fetch or extraction failed; text is read at the mirror's newest commit, since it often lands after the decision's row), the email is saved as a draft instead of sent and the run fails. One or a few such decisions go out as plain lines and are listed in the run's JSON (`llm.notes`) ([src/boards_weekly/run.py](src/boards_weekly/run.py)). A summary that fails the code's checks doesn't hold it.
- Independent recount: [checks/independent.py](checks/independent.py)
- Schedule and send rules: [.github/workflows/weekly.yml](.github/workflows/weekly.yml)

## Running locally

```bash
pip install -e ".[test,check]"
export ANTHROPIC_API_KEY=...                  # without it the email has no summaries and a send is held
boards-weekly --out out                       # dry run for the latest week, sends nothing
python checks/independent.py out/<week>.json  # recount with separate code
python checks/mirror_health.py out/<week>.json out/<week>.md   # mirror text, summaries made, the email's lists and links
pytest
```

## License

Code: MIT ([LICENSE](LICENSE)). The decisions are public records of the boards.
