# Architecture

SameSame answers three different questions about two supplier listings, and uses a different
method for each, because the evidence is different in kind.

| Tier | Question | Evidence | Method | Outcome |
|---|---|---|---|---|
| **P** product | Is it the same hotel or attraction? | Names, places, categories: noisy | Probability, with thresholds set from an error budget | merge · ask · keep apart |
| **V** variant | Does the buyer receive the same thing? | Stated facts: transfers, meal, bed, board… | Logic over typed slots; unknown is never equal | verified · separate · unverified |
| **O** offer | Which supplier should sell it? | Price, cancellation window, payment, reliability | Arithmetic, as of the search date | ranked, with a reason, or dropped as dominated |

A price is compared with another price only when P and V both say "same". That single rule is
what removes wrong-item prices from the listing page.

No language model is called anywhere. Every decision can be traced to a number, a rule or a
person.

## 1. The picture

```
 supplier feeds (6 shapes)                OFFLINE, per destination                    ONLINE, per search
┌───────────────────────┐   ┌──────────────────────────────────────────────┐   ┌──────────────────────────┐
│ TBO-shaped hotel JSON │   │ adapters → canonical listing → validate      │   │ Go ranker (stdlib only)  │
│ flat JSON, nested JSON│──▶│   └ bad rows are quarantined with a reason   │   │  reads one snapshot file │
│ gz, 4 currencies      │   │ signature: P slots | V slots | O terms       │   │  /search  listing page   │
└───────────────────────┘   │ P: block → 21 pair features → GBDT score     │   │  /product product page   │
                            │    → merge / ask / keep apart → clusters     │   │  /rank    live offers    │
        reviewers           │ V: slot logic inside each product            │   └────────────▲─────────────┘
┌───────────────────────┐   │ enrich: merged record + photo de-duplication │                │ atomic rename
│ teach a phrase        │   │ review queue: what could not be proven       │   ┌────────────┴─────────────┐
│ state a supplier habit│──▶│                                              │──▶│ snapshot (catalog.json)  │
│ answer one item, undo │   └───────────────────────┬──────────────────────┘   └──────────────────────────┘
└───────────────────────┘                           ▼
                            ┌──────────────────────────────────────────────┐   ┌──────────────────────────┐
                            │ store: listings · decisions · receipts       │◀──│ FastAPI: API + web UI    │
                            │        product ids · derived catalogue       │   │ Python fallback ranker   │
                            └──────────────────────────────────────────────┘   └──────────────────────────┘
```

Matching is slow and careful and happens before anyone searches. Ranking is fast and happens on
every search. The two only share a file.

## 2. Components

| Path | What it is | Notes |
|---|---|---|
| `samesame/adapters/` | Ingest. `tbo_hotel.py` for the hotel shape in TBO's public API docs; `fieldmap.py` reads any JSON feed from a config in `configs/` | A new supplier is a JSON file, not code |
| `samesame/text.py`, `lexicon.py` | Normalisation, currency, slot vocabularies | The only place where domain words live |
| `samesame/signature.py` | Splits one listing into P, V and O slots, keeping the words that prove each fact | Version `pvo-rules-1.1` |
| `samesame/ptier.py` | Blocking, pair features, gradient-boosted model, thresholds, constrained clustering | Version `pair-gbdt-1.1`. The fitted model is stored as plain JSON and evaluated with numpy |
| `samesame/vtier.py` | Slot-by-slot comparison and variant states | |
| `samesame/rank.py`, `listing.py` | Offer ranking and the listing page: the reference implementation | |
| `samesame/enrich.py` | Merged record with a source per field; photo de-duplication | |
| `samesame/engine.py` | The offline pipeline and the review loop | Partitioned by (vertical, city) |
| `samesame/store.py` | SQLite store; hash-chained receipts | Schema is plain SQL |
| `samesame/service.py`, `api.py` | Service layer and HTTP API | Writes are validated, attributed, idempotent |
| `samesame/cli.py` | `python -m samesame.cli build` | The offline job as a command |
| `run.py` | Starts the offline job, the Go ranker and the API together | The same command on Windows, macOS and Linux |
| `ranker/main.go` | The online ranker | Go standard library only, about 700 lines |
| `ui/` | Web demo: search, product, why-sheet, review desk, proof, audit | No framework, no build step, no network calls to third parties |
| `scripts/` | `simulate.py`, `train.py`, `benchmark.py`, `real_places.py`, `report.py` | Everything in `docs/RESULTS.md` comes from these |
| `tests/`, `ranker/main_test.go` | 103 Python tests, 13 Go tests | Include Go-versus-Python parity and the check on real places |
| `Dockerfile` | The demo and the tests in a container | Python 3.13 and Go; the service runs as an ordinary user |

## 3. The offline job

Work is partitioned by destination. A destination never needs another one, so the job runs one
destination per worker, and a reviewer's answer recomputes only the destination it touches.

**3.1 Ingest.** Each feed becomes the same canonical listing: one row per bookable option. A row
without an id, a title, a destination, a positive price or a known currency is quarantined with
its reason; it is not fixed by guessing and it does not stop the run. City names are normalised
to one spelling per destination.

**3.2 Signature.** Each listing is split into three groups of slots.

- *P slots*: name tokens with variant words removed, coordinates, category, address, star rating.
  "Burj Khalifa At The Top with Hotel Transfers" and "Burj Khalifa At The Top" get the same name.
- *V slots*: sightseeing has transfers, meal, guide, access, time, level, day and duration;
  hotels have room class, bed, view, board and extras. A slot is a stated value, a default the
  evidence allows, or unknown. Each stated value keeps the words that prove it and where they
  came from (title, option name, inclusions, meal field, description).
- *O terms*: price in one currency, free-cancellation window in hours, pay-later, availability.
  Cancellation text is parsed by rule; text that is not understood is flagged and treated as
  non-refundable.

A listing that contradicts itself (title says "no transfers", inclusions list a pickup) has that
slot set to unknown. A word in a title that the vocabulary has never seen is kept as an
"unexplained phrase" and is never silently ignored.

**3.3 Product tier.**

1. *Blocking.* Records are only compared when they share a rare name token, a five-letter prefix
   or a one-kilometre cell. This avoids most comparisons and still reaches almost every true pair
   (measured in `docs/RESULTS.md`, section 2).
2. *Features.* 21 numbers per pair: weighted name overlap, typo-tolerant token overlap, distance,
   address overlap, category, star difference, and a conflict flag for property-type words
   ("Hotel" versus "Hotel Apartments").
3. *Score.* A gradient-boosted model per vertical gives a score between 0 and 1. It is fitted
   with scikit-learn and saved as plain numbers (`models/pair_*.json`: 200 small trees and a
   calibration table), which the service evaluates with numpy. So the service does not depend
   on one scikit-learn version, and the file carries 64 real pairs with their expected scores
   that are checked every time it is loaded.
4. *Thresholds.* Three cut-offs are chosen on scores from city-held-out cross-fitting, as
   Clopper–Pearson 95% bounds on an error budget: merge above `t_high` (at most 1% wrong
   merges), ask a person between `t_low` and `t_high`, and never chain through a pair below
   `t_block`. If the labelled data cannot prove the budget, `t_high` is set above 1 and nothing
   merges automatically.
5. *Clustering.* Merges are applied in descending score. A record joins a cluster only if no
   reviewer decision forbids it and no pair inside would fall below the block threshold. This
   stops A=B and B=C from joining A and C that are clearly different.

**3.4 Variant tier.** Inside one product, options are compared slot by slot. Each slot answers
*same*, *differs* or *unsure*.

- One *differs* is enough: different variant, never price-compared.
- All *same*: verified, the prices are rivals.
- No *differs* but some *unsure*: the option stays a variant of its own. It is still sold, it is
  not compared with anything, and a question goes to the review desk with the candidates it might
  equal and the price gap it hides.

Guessing the only remaining candidate is available as a switch and is off: on held-out data it
bought little recall and introduced wrong pairs (ablation in `docs/RESULTS.md`, section 7).

**3.5 Enrichment.** One merged record per product. Each field takes the best available value and
remembers the supplier it came from. Coordinates are the median across suppliers, which repairs
swapped or missing coordinates. Photos that are the same asset under different URLs are kept once.

**3.6 Product ids are stable.** The store remembers which supplier record belongs to which
product id. A re-run, or a seventh supplier joining, keeps the ids of existing products
(tested: at least 97% unchanged when a supplier is added).

## 4. The online path

The Go ranker loads the snapshot into memory and serves three calls.

- `/search`: one card per product for a destination. A card leads with the best offer of one
  variant. Its score is a weighted sum of five visible numbers: supplier coverage, price edge
  against the variant's median, flexibility, supplier reliability and content completeness.
  The weights depend on the buyer profile and are printed in the API. No click history is
  needed, so a new destination ranks sensibly on day one.
- `/product`: every variant with its ranked offers.
- `/rank`: the live path. The caller posts the offers suppliers have just returned. Each offer
  is found by `(supplier, option id)` in the catalogue, grouped by variant and ranked. Nothing is
  matched again. An offer the catalogue has never seen is returned under `unmatched`, to be sold
  on its own and queued for ingest.

Offer ranking inside a variant:

1. Read each offer's terms as of this search. A free-cancellation window that has already closed
   is worth nothing.
2. Drop every offer that another offer beats or equals on all terms. The dropped offer says who
   beat it and by how much.
3. Order the rest by effective price: the price plus stated penalties for missing flexibility,
   pay-now, lower reliability and on-request confirmation. The penalties per buyer profile are
   in `samesame/rank.py`.
4. Every offer carries a reason ("free cancellation for $3.39 more") and the price at which it
   would lead. The second is what a supply manager can send to a supplier.

Supplier reliability is the share of confirmed bookings, shrunk towards the fleet average with
20 pseudo-bookings, so a supplier with 14 bookings is not ranked as perfect.

`samesame/listing.py` and `samesame/rank.py` are the specification. `ranker/main.go` is the
implementation that serves. `tests/test_parity.py` starts the Go binary and requires identical
output, including reason text, on the listing page, the product page and the live path. If the
Go process is down, the API answers from the Python path and the UI says which engine ranked.

## 5. The review loop

What could not be proven is a question, ordered by leverage:

1. **Teach a phrase.** "kingsize" means bed: king; "hollywood" carries no meaning; "platinum"
   names a separate option. Every listing that uses the phrase is re-read.
2. **State a supplier habit.** "Supplier E, silent on board, means room only."
3. **Answer one item.** Same as this candidate, or none of them. Items are ordered by the price
   gap they hide.

Each answer is stored as a decision and wins over the model from then on. Undo switches off every
row of the last action and rebuilds; nothing is deleted. The kill switch
(`SAMESAME_AUTOMERGE=0`) stops all automatic product merges, for a first week on new data.

## 6. Data model

Durable tables hold what cannot be recomputed. Everything else is derived and can be rebuilt at
any time from listings, decisions and the model.

| Table | Kind | Content |
|---|---|---|
| `listing` | durable | Canonical supplier rows, unique on (supplier, option_code) |
| `supplier` | durable | Confirmed and failed booking counts |
| `decision` | durable | Everything a person decided. `active` is switched off by undo; `action_id` groups the rows of one click |
| `receipt` | durable, append-only | Who did what, when, with the SHA-256 of the previous receipt |
| `product_id` | durable | Supplier record → product id |
| `request_key` | durable | Answers already given to a write, so a retry acts once |
| `product`, `merged_attribute` | derived | Merged record and the source of each field |
| `variant`, `mapping` | derived | **The deliverable for other systems:** (supplier, option_code) → (product_id, variant_id, how) |
| `signature_slot` | derived | Every fact with its evidence text and source field |
| `review_item` | derived | Open questions |

**PostgreSQL.** The schema is plain SQL. For PostgreSQL: `INTEGER PRIMARY KEY AUTOINCREMENT`
becomes `BIGINT GENERATED ALWAYS AS IDENTITY`; `doc`, `payload`, `detail`, `facts` become `JSONB`;
`ts` becomes `TIMESTAMPTZ`; `active` becomes `BOOLEAN`. Partition `listing` and `mapping` by
vertical and destination. Take one advisory lock per destination in the offline job so two
workers never rebuild the same city. Revoke `UPDATE` and `DELETE` on `receipt` from the
application role; the hash chain then detects tampering by anyone else. This port has not been
run; only the SQLite store is tested.

## 7. What happens when something goes wrong

| Event | Behaviour |
|---|---|
| A feed row is malformed | Quarantined with file, line and reason; the run continues |
| Cancellation text is not understood | Flagged; the offer is treated as non-refundable |
| A title contains an unknown phrase | The option is not compared; a question is raised |
| A listing contradicts itself | The slot becomes unknown; a question is raised |
| The labelled data cannot prove the error budget | Nothing merges automatically |
| The Go ranker is down | The API ranks with the Python reference; the UI shows "Ranker: Python". It is tried again after ten seconds, and reloads the snapshot before it answers again |
| A live offer is not in the catalogue | Returned under `unmatched`, not dropped and not guessed |
| The browser retries a write | The request key returns the first answer; nothing happens twice |
| A reviewer makes a mistake | Undo; the receipt stays |
| The process restarts | The same catalogue is rebuilt from the store (tested) |
| A snapshot is being written | Written to a temporary file and renamed, so the ranker never reads half a file |

## 8. Security and configuration

Configuration is environment only (`.env.example`). There are no secrets in the repository.
Reads are open in the demo. Writes can require a bearer token (`SAMESAME_REVIEW_TOKEN`), are
validated against the slot vocabulary, are attributed to a reviewer and leave a receipt. The
catalogue holds supplier inventory only; the one personal datum is the reviewer's name on a
receipt. The UI loads no third-party scripts or fonts.

Not built: user accounts and roles, TLS termination, rate limiting. These belong to the platform
the service would sit behind.

## 9. How it would sit beside TBO's systems

1. Write or configure one adapter per supplier feed. The hotel adapter follows TBO's public API
   documentation and has not been run against live responses.
2. Run in shadow mode with the kill switch on: SameSame produces a mapping table and a review
   queue, and changes nothing a buyer sees.
3. Compare its mapping with the existing one on an audited sample. Re-fit the thresholds on
   TBO's labelled pairs with `scripts/train.py`.
4. Turn automatic merging on for one destination per vertical, then widen.

The integration surface is one table (`mapping`) and one call (`/rank`).

## 10. What is not built

- Perceptual matching of real photos (the demo de-duplicates identical assets only).
- Non-English titles and transliteration.
- Incremental ingest of a single changed listing; the unit of recomputation is a destination.
- Learning the card weights from click data; the weights are stated constants.
- Multi-tenant access control.
