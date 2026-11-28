# boards-weekly

The weekly "Board decisions this week" topic of the Federal Data Stories newsletter: decisions newly recorded in the Hugging Face mirrors of several federal boards' websites. Written by code only.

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
- Independent recount: [checks/independent.py](checks/independent.py)
- Schedule and send rules: [.github/workflows/weekly.yml](.github/workflows/weekly.yml)

## Running locally

```bash
pip install -e ".[test,check]"
boards-weekly --out out                       # dry run for the latest week, sends nothing
python checks/independent.py out/<week>.json  # recount with separate code
pytest
```

## License

Code: MIT ([LICENSE](LICENSE)). The decisions are public records of the boards.
