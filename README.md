# Viešpirkiai VRK

[![tests and image](https://github.com/Viespirkiu-grupe/vrk/actions/workflows/build-image.yml/badge.svg)](https://github.com/Viespirkiu-grupe/vrk/actions/workflows/build-image.yml)

Who stood for election in Lithuania, and what they declared. Look anyone up at
**<https://vrk.viespirkiai.org>**.

This repository holds the website, the scraper that reads the candidate and
results pages of the Lithuanian Central Electoral Commission (VRK), and the
open data it makes of them: **113,073 candidate records across 55 elections,
1996–2025**, with questionnaires, asset and income declarations,
private-interest declarations, campaign finance and votes.

## Get the data

From the [latest release](https://github.com/Viespirkiu-grupe/vrk/releases/latest):

| file | size | what it is |
|---|---:|---|
| [`candidacies.csv.gz`](https://github.com/Viespirkiu-grupe/vrk/releases/latest/download/candidacies.csv.gz) | 15 MB | **Start here.** One row per person and election; [every column explained](docs/CANDIDACIES.md) |
| [`vrk.sqlite.gz`](https://github.com/Viespirkiu-grupe/vrk/releases/latest/download/vrk.sqlite.gz) | 23 MB | The same as a database, with elections, people, parties and campaigns |
| [`vrk-corpus.sqlite.xz`](https://github.com/Viespirkiu-grupe/vrk/releases/latest/download/vrk-corpus.sqlite.xz) | 93 MB | Every record with its whole questionnaire; 2.4 GB unpacked |
| `vrk-photos-N.sqlite` | 5.4 GB | The full-size portraits, in three parts |

Read [the known gaps and caveats](docs/DATASET.md) before drawing conclusions.
To get one JSON file per candidacy:

```bash
gh release download -R Viespirkiu-grupe/vrk --pattern 'vrk-corpus.sqlite.xz' --pattern 'vrk-photos-*.sqlite'
python3 scripts/unpack_corpus.py vrk-corpus.sqlite.xz   # from a clone; writes ./data
```

Unpacking needs only Python's standard library. The records are not in git;
the other way to get them is to run the scrapers. The pages are kept as
fetched, and linked portraits are archived by a second pass over
the finished scrape (`scripts/run_all_elections.sh` runs both).

## Run the tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tracked fixtures run about 2,500 tests on a fresh clone. The rest skip
and name the command that produces what they need
([docs/FIXTURE_SAMPLES.md](docs/FIXTURE_SAMPLES.md)).

## Check the corpus

Each command exits non-zero on a finding:

```bash
python scripts/reparse_diff.py         # is a scraped corpus what the parsers produce?
python scripts/field_coverage.py       # did a field stop arriving?
python -m scraper anomalies-report     # did a page go wrong?
python scripts/value_plausibility.py   # is a value possible at all?
```

## Docs

- [DATA_GUIDE.md](docs/DATA_GUIDE.md): record anatomy, invariants, joining
  people across elections, traps.
- [CANDIDACIES.md](docs/CANDIDACIES.md): the comparison table and the
  release assets.
- [DATASET.md](docs/DATASET.md): inventory and analysis caveats.
- [OUTPUT_SCHEMA.md](docs/OUTPUT_SCHEMA.md): per-election schema.
- [CLI_REFERENCE.md](docs/CLI_REFERENCE.md): commands and scripts.
- [ADDING_AN_ELECTION.md](docs/ADDING_AN_ELECTION.md): from a VRK listing
  URL to a scraped election.
- [FIELD_COVERAGE.md](docs/FIELD_COVERAGE.md),
  [ANOMALY_DETECTION.md](docs/ANOMALY_DETECTION.md): the corpus gates.
- [DASHBOARD.md](docs/DASHBOARD.md): the Astro browser in `frontend/`.
- [MCP.md](docs/MCP.md): the corpus for AI assistants, at
  `https://vrk.viespirkiai.org/mcp`.
- [DEPLOY.md](docs/DEPLOY.md): production (Docker behind Cloudflare).

## Licence

- **Code:** MIT ([LICENSE](LICENSE)). The logo, icon and fonts [keep their own
  licences](frontend/public/branding/NOTICE.md).
- **Data:** CC BY 4.0. [DATA_TERMS.md](DATA_TERMS.md) has the attribution to
  use, what the licence does not cover, and how to ask for a person's record
  to be removed or corrected.
- **Personal data:** [docs/PERSONAL_DATA.md](docs/PERSONAL_DATA.md) lists which
  fields are about whom, and which the public release drops.
