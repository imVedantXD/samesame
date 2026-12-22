# Assumptions and limits

Stated so that a reader can judge the results, and so that we do not defend what we have not shown.

## About the data

1. **The feeds are simulated.** We had no TBO inventory. `scripts/simulate.py` generates six
   suppliers in six feed shapes and four currencies, with a hidden true product and variant for
   every listing. Its error rates are our estimate of real feeds, not a measurement of them:
   per supplier, 4–30% of listings are thin (a fact is missing), 3–10% use wording outside the
   vocabulary, 1–7% carry a typo. The exact rates are printed in `results/metrics.json`
   (`test_set.feed_rates`). One assumption has already shown its cost: in the simulated tour
   feeds a supplier's coordinates are a meeting point and can be kilometres off, so the
   sightseeing model trusts the name more than the distance. On real museums it merged two sites
   of one museum 6.5 km apart (`docs/RESULTS.md`, section 11).
2. **The simulator and the matcher were written by the same team.** To limit the advantage this
   gives, the model is fitted on ten cities and reported on four others; the simulator injects
   phrases that the vocabulary does not contain; the benchmark is repeated at half and double the
   error rates; and the product tier is also run on real data twice, a public restaurant
   benchmark and real hotels and attractions from OpenStreetMap and Wikidata
   (`docs/RESULTS.md`, sections 9, 10 and 11).
3. **Some listings cannot be resolved from text.** The simulator sometimes drops the one word
   that distinguishes two options. Wrong pairs caused by this are counted and reported
   separately, not excluded.
4. **English only.** Titles, inclusions and cancellation text are English. Nothing is translated:
   on real Paris attractions most of the missed pairs are a French name against an English one
   (`docs/RESULTS.md`, section 11).
5. **Photos are identifiers.** Image de-duplication in the demo detects the same asset under
   different URLs. Perceptual matching of real photos is not built.

## About TBO's systems

6. **Hotel feed shape.** `samesame/adapters/tbo_hotel.py` follows the samples in TBO's public
   hotel API documentation (HotelCode, HotelName, Map, Rooms[], Inclusion, MealType, TotalFare,
   IsRefundable, CancelPolicies[]). It has not been run against live responses.
7. **Sightseeing feed shape.** We found no public field documentation for the sightseeing API.
   Supplier A's sightseeing feed is an assumed shape, read by a config file, so correcting it is
   a config change.
8. **Booking outcomes exist per supplier.** Reliability is computed from counts of confirmed and
   failed bookings per supplier. We assume TBO can provide these.
9. **A city master exists.** Destinations are matched by normalised name here; production would
   use TBO city codes.
10. **Live search returns supplier and option ids** that are stable between the static feed and
    the live response. The `/rank` call depends on this. Where a supplier's ids are not stable,
    its offers come back as `unmatched` and are sold on their own.

## About the method

11. **The error budget is 1% wrong merges at the product tier, at 95% confidence.** This is a
    choice. It is one constant in `scripts/train.py`.
12. **The buyer profiles and their weights are stated constants**, not learned. They are in
    `samesame/rank.py` and `samesame/listing.py`, and the API returns them.
13. **Currency conversion uses a fixed table.**
14. **The simulated reviewer is always right.** Real reviewers are not, which is why answers are
    attributed and reversible.

## About the event

15. We built to the published problem statement ("Multi Supplier Optimization", Sightseeing and
    Hotels). We did not have the judging rubric, sandbox credentials or sample data for this
    round at the time of building.

## Limits you should know before you rely on this

- Largest run: about 106,000 listings on a 2-CPU, 2 GB machine. Nothing larger was tested.
- Environments. The requirements were installed into a clean environment and all 103 Python tests
  run on Linux (x86-64) with Python 3.10, 3.11, 3.12, 3.13, 3.14 and 3.15; all six built the same
  demo catalogue, byte for byte. The 13 Go tests ran with Go 1.24. For Windows and macOS we checked
  that every dependency has a ready-made build for those Python versions, so nothing has to be
  compiled, and the code avoids what differs there (text encodings, file types, process handling).
  It was not run on either.
- Docker. The image was built with Docker 26 and run on Linux (x86-64): the demo answered within
  twelve seconds of the start, with the Go ranker, and every test passed inside the container. It
  was not built on Apple or other ARM machines, and not on Docker Desktop.
- Dense destinations cost more than linearly, because candidate pairs per record grow
  (`docs/RESULTS.md`, section 8).
- The PostgreSQL port is described, not run.
- No load test over the network was run; ranker latency is compute time in process.
- No real traffic: nothing here measures conversion.
