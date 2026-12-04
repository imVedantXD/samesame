# Scaling, performance and cost

Measured numbers first, then what they imply, with every assumption named. The measurements are
from `results/metrics.json` and the running demo, on a 2-CPU, 2 GB machine.

## 1. Measured

**Offline matching (after the feeds are parsed), one process, cold start**

| Listings | Seconds | Listings / s | Peak memory |
|---:|---:|---:|---:|
| 13,159 | 3.01 | 4,372 | 263 MB |
| 26,561 | 9.11 | 2,916 | 361 MB |
| 54,883 | 22.46 | 2,444 | 557 MB |
| 106,320 | 64.53 | 1,648 | 995 MB |

All four runs cover the same four cities; the larger runs make the cities denser. Throughput
falls as density rises because each record meets more candidates
(29 candidate pairs per hotel record at the smallest size,
118 at the largest).

On the standard held-out set (26,561 listings, 8 destinations) the slowest destination took
1.98 s of the 7.44 s spent in destinations. Scoring pairs is the largest stage
(4.55 s), then clustering (2.643 s) and reading listings into signatures (1.914 s).

**The demo, end to end** (7,547 listings): parse six feeds, match, write the store and publish the
snapshot in 2.5 to 2.9 s. Store 11.1 MB; snapshot 1.6 MB.

**Online ranking, Go, in process** (2,000 searches per destination)

| Destination | Offers ranked | p50 | p95 | p99 |
|---|---:|---:|---:|---:|
| hotel / Bangkok | 5,878 | 8.96 ms | 12.31 ms | 16.32 ms |
| hotel / Dubai | 5,612 | 8.48 ms | 11.83 ms | 16.29 ms |
| hotel / Paris | 6,277 | 9.37 ms | 12.02 ms | 16.07 ms |
| hotel / Singapore | 6,296 | 9.53 ms | 12.69 ms | 16.72 ms |
| sightseeing / Bangkok | 603 | 0.92 ms | 1.72 ms | 2.28 ms |
| sightseeing / Dubai | 609 | 0.91 ms | 1.63 ms | 2.22 ms |
| sightseeing / Paris | 558 | 0.80 ms | 1.43 ms | 2.00 ms |
| sightseeing / Singapore | 728 | 1.05 ms | 1.94 ms | 2.51 ms |

Through the HTTP API on the same machine (FastAPI in front of the ranker, 60 requests each): a
whole hotel destination of 3,425 offers p50 11.7 ms, p95 14.2 ms; a sightseeing destination of
435 offers p50 5.1 ms; a keyword search ("burj") p50 1.9 ms. The ranker process held 16 MB for
the demo catalogue.

**Review**: one rule is applied in 0.2 to 1.3 s on the demo (only the destinations that contain
the phrase are recomputed). An undo rebuilds the catalogue in about 2 s.

## 2. What grows with what

| Quantity | Grows with | Why |
|---|---|---|
| Offline time | Listings, and density inside a destination | Blocking keeps comparisons local; a dense city has more neighbours per record |
| Offline memory | The largest destination being processed | Destinations are independent and can be processed one at a time |
| Online time | Offers in the destination being ranked | Linear pass; dominance is checked inside one variant only |
| Online memory | Catalogue size | About 0.2 KB of snapshot per listing in the demo |
| Reviewer time | New wording, not volume | A phrase is taught once and applies to every listing that uses it |

## 3. Projection, with assumptions

These are estimates, not measurements.

- **A million listings over many destinations.** At the measured 2,838 listings per second per
  process, one million listings are about 6 process-minutes. Destinations are
  independent, so eight workers finish in roughly a minute plus the largest destination.
  *Assumption:* destinations are no denser than the held-out set. At the density of our largest run
  (1,648 listings/s) the same job is about 10 process-minutes.
- **One very large destination** (tens of thousands of hotels) is the case we did not measure.
  Candidate pairs per record grow with density, so cost grows faster than linearly. The planned
  remedy is a cap on block size with a tighter geographic cell for hotels, which trades a small
  amount of blocking recall for bounded work; the benchmark already reports blocking recall so the
  trade can be measured.
- **Daily operation is incremental.** Only destinations whose feeds changed are rebuilt. Product
  ids are stable across rebuilds, so downstream systems see changes, not a new catalogue.
- **Online.** One core ranks a destination of about 6,000 offers roughly 105 times per second
  and a destination of about 700 offers roughly 954 times per second. The ranker is stateless
  apart from the snapshot, so it scales by adding copies behind a load balancer; a snapshot is
  swapped atomically and each copy reloads on its own.
- **Live search** does not re-match. A live offer is a dictionary lookup by supplier and option id.

## 4. Cost

- **Compute is small.** The whole benchmark, including 106,320 listings, runs on a 2-CPU, 2 GB
  machine. A catalogue of a million listings needs minutes of CPU per full rebuild and well under
  a gigabyte of ranker memory at the measured 0.2 KB per listing. We do not quote a currency
  figure because it depends on TBO's infrastructure prices; the driver is CPU-minutes, not GPUs.
- **No per-listing inference fee.** Nothing is sent to a hosted model. Re-running the catalogue
  costs the same CPU-minutes every time.
- **The real cost is reviewer time, and it is front-loaded.** On the held-out hotels
  (24,063 options) the automatic run left 4,303 questions. 25 one-line rules cleared
  2,529 of them. The remaining 1,774 needed 1,890 individual answers in the
  simulation. *Assumption:* at 20 seconds per answer that is about 10 hours, once, for
  2,014 hotel records; rules persist, so the next feed from the same suppliers raises far
  fewer questions. Real reviewers will be slower and less accurate than the simulated one.
- **What is not answered still sells.** An unanswered question costs price competitiveness on
  that option, not availability. Items are ordered by the price gap they hide, so the first hour
  of review is the most valuable one.

## 5. What we would do next for scale

1. Run destinations in parallel worker processes (the engine is already partitioned this way).
2. Cap block size for dense cities; report the blocking recall that it costs.
3. Move the store to PostgreSQL with partitions per destination (`docs/ARCHITECTURE.md` §6).
4. Stream listings per destination instead of holding all of them in memory.
5. Load-test the ranker over the network; the figures above are compute time.
