# SameSame <sub>…but different.</sub>

**Knows when two supplier listings are the same product, and exactly how their offers differ.**

Prototype for VoyageHack 4.0 (TBO.com), problem statement *Multi Supplier Optimization*, covering
both Sightseeing and Hotels. Team Infinite Innovators: Vedant Pandey, Siddhant Pandey.

> **What this is.** Working software: ingest, matching, ranking service, review desk, audit log,
> web demo, 100 tests and a reproducible benchmark.
> **What the data is.** Simulated supplier feeds with known truth. There is no TBO data here.
> Every number below was measured on four cities the model never saw, and is labelled as such.

**Demo video (4 min) and slides:** *[Team: paste the two links here after uploading.]*
The script of the video, and of a live demo, is in [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md).

## The idea in one minute

Asking "are these two listings duplicates?" is the wrong question, because it has three answers.

| | Question | How it is judged | What comes out |
|---|---|---|---|
| **P** | Same hotel or attraction? | Probability, with a proven error budget | merge · ask · keep apart |
| **V** | Does the buyer receive the same thing? | Logic over stated facts; unknown is never equal | verified · separate · unverified |
| **O** | Which supplier should sell it? | Arithmetic on price and terms, as of the search date | ranked with a reason, or dropped |

A price is compared with another price only when P and V both say "same". "Burj Khalifa, Level
124" and "Burj Khalifa, Level 124, with transfers" are one product, two variants, and never price
rivals. What cannot be proven is still sold, on its own, and becomes a question for a person.
No language model is called anywhere.

## Run it

```bash
pip install -r requirements.txt      # Python 3.10 to 3.15
python run.py                        # builds the catalogue, starts the ranker and the web demo
# open http://localhost:8000 and press "Guided tour"
```

The same two commands on Windows, macOS and Linux (where the command is named `py` or
`python3`, use that; `./run.sh` is a shortcut for the second). If Go 1.22+ is installed,
`run.py` builds and starts the Go ranker. Without Go the same rules run in Python and the
header shows "Ranker: Python".

If `pip` refuses to install outside a virtual environment, as many Linux and Homebrew Pythons
do, make one first with `python3 -m venv .venv` and use `.venv/bin/python` in place of `python`
(on Windows `.venv\Scripts\python`), starting with `.venv/bin/python -m pip install -r requirements.txt`.

The first start takes about three seconds: 7,547 demo listings from six suppliers are
ingested, matched, stored and published. The demo listens on this machine only.

| Option | Effect |
|---|---|
| `--port 9000` | Another port |
| `--host 0.0.0.0` | Reachable from other machines |
| `--fresh` | Forget earlier reviewer decisions and start from the feeds |
| `--no-automerge` | The kill switch: nothing merges without a person |

## What you will see

The **Guided tour** button walks through ten steps (arrow keys work).

1. **What suppliers send.** Search "burj": 34 listings, six suppliers, four currencies.
2. **One card per product.** The same search with SameSame on: one card, with five bars that explain its rank.
3. **Match the product, keep the difference.** 20 supplier records merged; 7 variants kept apart.
4. **Every position has a reason.** Dominated offers say who beat them; every offer says the price at which it would lead.
5. **Ask why.** Any two listings: product by probability, variant by logic, offer by arithmetic, each with evidence.
6. **Live search.** New prices arrive; nothing is matched again; the Go ranker reorders in about a millisecond.
7. **Hotels.** Atlantis The Palm and Atlantis The Royal stay two hotels; rooms are mapped by class, bed, view, board.
8. **Review desk.** Teach a phrase once, state a supplier habit, or answer one item. Undo anything.
9. **Proof.** The benchmark, three baselines, and a loss calculator with your own inputs.
10. **Audit.** Every build and decision is a hash-chained receipt.

## Measured

| Held-out cities, simulated feeds | Hotels | Sightseeing |
|---|---:|---:|
| Wrong pairs among automatic matches, **SameSame** | **0.42%** | **0.00%** |
| Wrong pairs among automatic matches, tuned two-stage fuzzy baseline | 51.8% | 46.9% |
| Searches priced against the wrong item, baseline → **SameSame** | 25.6% → **0.3%** | 25.4% → **0.0%** |
| Searches that see the true best price: no matching → baseline → **SameSame** → after review | 26.9% → 40.6% → **67.4%** → 94.5% | 29.6% → 53.7% → **68.4%** → 98.9% |
| Same hotel / attraction: precision, recall | 100.0%, 96.1% | 99.2%, 94.0% |
| Options sent to review | 17.9% | 22.9% |
| Recall after 25 / 41 one-line reviewer rules | 57.6% → 78.1% | 52.8% → 73.2% |
| Offers dropped as dominated inside a variant | 26.9% | 26.3% |
| Go ranker, whole destination, p95 | 12.7 ms for 6,296 offers | 1.9 ms for 728 offers |

Offline matching: 26,561 listings in 9.36 s on one process; 106,320
listings in 64.53 s with 995 MB peak memory. Full tables, baselines, ablations, robustness
at half and double the error rates, and a run on a real public dataset are in
[`docs/RESULTS.md`](docs/RESULTS.md).

These are results on simulated feeds. They show how the method behaves, not what it will score
on TBO inventory. `docs/ASSUMPTIONS.md` says what was assumed.

## Problem statement → where it is

| The statement asks for | Where it is in the prototype | Evidence |
|---|---|---|
| **Sightseeing:** identify duplicate or equivalent attractions, tours and experiences across suppliers | Product tier (`samesame/ptier.py`) | Tour step 2; RESULTS §2 |
| …while distinguishing transfers, meals, activity options, duration, access types | Variant slots: transfers, meal, guide, access, time, level, day, duration, named options (`signature.py`, `vtier.py`) | Tour steps 3 and 5; RESULTS §1 |
| …and cancellation policies | Cancellation is an offer term, read from text and compared as of the search date (`rank.py`) | Tour step 4; RESULTS §6 |
| Accurate matching and comparison without losing meaningful differences | Prices compared only inside a verified variant; unknown never equals | RESULTS §3: wrong-item prices |
| Optimise listing-page ranking | One card per product, scored on five visible components (`listing.py`, `ranker/main.go`) | Tour step 2 |
| **Hotels:** identify and consolidate duplicate hotel listings | Product tier with sibling protection ("Hotel" versus "Hotel Apartments") | Tour step 7; RESULTS §2 |
| Map equivalent room types | Variant slots: room class, bed, view, board, extras | Tour step 7; RESULTS §1 |
| Enrich property content and images | Merged record with a source per field; photo de-duplication (`enrich.py`) | Product page; RESULTS §6 |
| Compare bookable options on price, availability, cancellation, payment terms, supplier reliability | Dominance filter, then effective price per buyer profile; reliability from booking outcomes | Tour step 4; RESULTS §5 |
| Optimise hotel listing-page ranking | Same card ranking | Tour step 7 |
| **Objective:** price competitiveness | Share of searches that see the true best price | RESULTS §3 |
| **Objective:** discoverability and conversion | One card instead of many rows; reasons on every offer. Conversion itself is **not measured**: there was no traffic | — |

## How it is built

```
feeds → adapters → signature (P | V | O) → product tier → variant tier → merged record
                                                   │
                         reviewers ──▶ decisions ──┤            ┌─▶ Go ranker ─▶ /search /product /rank
                                                   ▼            │
                                    store (SQLite, receipts) ─▶ snapshot ─▶ FastAPI + web UI
```

Matching runs offline, per destination. Ranking runs online from a snapshot file. The details,
the data model, failure behaviour and the PostgreSQL notes are in
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

| Path | Content |
|---|---|
| `samesame/` | The engine: adapters, signature, the three tiers, enrichment, store, service, API |
| `ranker/` | The online ranker in Go, standard library only |
| `ui/` | The web demo: no framework, no build step, no third-party requests |
| `scripts/` | `simulate.py`, `train.py`, `benchmark.py`, `report.py`, `reproduce.sh` |
| `tests/` | 100 tests, including Go-versus-Python parity |
| `run.py` | One command to start everything, on any system |
| `data/demo/` | Demo feeds (Dubai, Singapore) |
| `models/` | The two pair models as plain JSON (200 small trees each), and their training report |
| `results/metrics.json` | Every measured number |
| `docs/` | Architecture, results, scaling and cost, business case, data rules, assumptions, Q&A, demo script |

## Test it

```bash
python -m pytest tests -q            # 100 tests, about a minute
```

Three of them need Go, one needs scikit-learn and one needs a POSIX shell signal; where those
are missing they are skipped and the summary line says so.

The tests cover each tier, the adapters, the whole pipeline against the simulator's truth, the
store (tamper detection, undo, restart), the HTTP API (validation, token, request keys) and
parity between the Go ranker and the Python reference, down to the reason text.

## Reproduce every number

```bash
./scripts/reproduce.sh               # simulate → train → benchmark → docs/RESULTS.md, about ten minutes
```

The training and held-out feeds are generated, not committed. The public dataset used in
RESULTS §10 is downloaded by `scripts/fetch_public_data.py` and is not redistributed here.

## API

Interactive documentation is at `/api/docs` when the demo is running.

| Call | Purpose |
|---|---|
| `GET /api/search?vertical=&city=&q=&days=&profile=&sort=` | Listing page: one card per product |
| `GET /api/product/{id}` | Variants, ranked offers, merged record, evidence |
| `GET /api/why?a=&b=` | Why two listings are, or are not, the same |
| `POST /api/rank` | Live path: rank offers that suppliers have just returned |
| `GET /api/review` · `POST /api/teach` · `POST /api/decide` · `POST /api/undo` | The review loop |
| `GET /api/audit` | Receipts and chain check |

Configuration is by environment variable; see `.env.example`. `SAMESAME_AUTOMERGE=0` is the kill
switch: nothing merges without a person.

## Limits

- Simulated data. No TBO feeds, no real traffic, no conversion measurement.
- The TBO hotel adapter follows the public API documentation and has not been run against live responses. The sightseeing feed shape is assumed.
- English only. Photos are identifiers, so image de-duplication is exact, not perceptual.
- Largest run: 106,320 listings on a 2-CPU, 2 GB machine.
- Run on Linux only, on Python 3.10, 3.11, 3.12, 3.13, 3.14 and 3.15. For Windows and macOS every
  dependency has a ready-made build for those Python versions, but the software was not run there.
- The PostgreSQL port is described, not run. No accounts or roles.

More in [`docs/ASSUMPTIONS.md`](docs/ASSUMPTIONS.md).

## Tools used

Python (scikit-learn, NumPy, SciPy, RapidFuzz, FastAPI), Go, SQLite, plain HTML/CSS/JavaScript.

**AI assistance.** This prototype was built with an AI coding agent in Arena.ai's Agent Mode.
Arena does not disclose which model serves a session, so we cannot name one. The team set the
direction, reviewed the output and is responsible for it. *[Team: add any other AI tools you
used.]* The product itself calls no AI service at run time: the matcher is a gradient-boosted
model trained locally, plus explicit rules.

## Licence

Code: MIT (`LICENSE`). Fonts in `ui/fonts/`: SIL Open Font License. Data: see `docs/DATA_RULES.md`.
