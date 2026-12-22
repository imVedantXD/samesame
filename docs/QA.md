# Questions we expect, and our answers

For Vedant and Siddhant. A suggested split is marked **[V]** and **[S]**; swap freely, but decide
before the session who takes which block so that you never answer over each other.
Every number here is from `docs/RESULTS.md`. If you are asked for a number that is not there, say
"we did not measure that" and say what you would measure.

**Three rules for the session**
1. Say "on simulated feeds, on cities the model never saw" the first time you quote a result.
2. Never claim conversion uplift. We measured what a buyer is shown, not what a buyer does.
3. When you do not know, say so, and say how you would find out.

## A. The idea **[V]**

**What is the one-sentence pitch?**
SameSame knows when two supplier listings are the same product, and exactly how their offers
differ, so that a price is only ever compared with the same thing.

**What is new here? Entity matching is an old problem.**
Three things. First, we do not ask one question; we ask three, and use a different method for
each: probability for the product, logic for the variant, arithmetic for the offer. Second,
"unknown" is a value: an option we cannot prove equal is still sold, alone, and becomes a
question ranked by the money it hides. Third, the automatic merge rate is tied to an error budget
that is proven on labelled data, and if it cannot be proven the system does not merge.

**Why not just use a large language model?**
We considered it and chose not to, for this layer. A wrong merge shows the wrong price for a
product, so we want the decision to be reproducible, explainable from stored evidence, free per
listing, and fast enough to re-run on the whole catalogue. Rules plus a small model give that. A
language model has a good place here: suggesting what an unknown phrase means to the reviewer. It
would propose; the person would decide. We have not built that.

**Why is fuzzy matching not enough?**
Because the words that make two listings different are a small part of the text. "Burj Khalifa At The Top - Level 124 & 125" and the same title "with Hotel Transfers" score 80 on
plain fuzzy ratio and 100 on token-set ratio, and they are different products to the buyer. On our
held-out cities the best fuzzy pipeline we could tune priced 25.6% of hotel searches against
the wrong item. SameSame: 0.3%.

**Your recall is only 58%. Isn't that low?**
It is the automatic figure, and it is deliberate. Every missed pair is an option still on sale
at its own price; every wrong pair is a wrong price shown to a buyer. So we refuse to guess.
Recall then rises with very little human input: 25 one-line rules take hotels from
57.6% to 78.1%, and the answered queue reaches 93.2%. Even at the
automatic level, 67.4% of searches already see the true best price, against 40.6% for
the baseline, because the pairs we do find are the well-described, high-traffic ones.

## B. The evidence **[S]**

**Your data is synthetic. Why should we believe the numbers?**
You should believe them as a description of how the method behaves, not as a forecast for TBO.
We took four precautions: the model is fitted on ten cities and reported on four others; the
simulator contains wording the vocabulary has never seen; we repeated the test at half and at
double the error rates; and we ran the product tier on real data twice: a public restaurant
benchmark, and real hotels and attractions from OpenStreetMap and Wikidata. The benchmark
script runs unchanged on labelled TBO pairs, and that is the first thing we would do with access.

**You wrote both the simulator and the matcher. Isn't that circular?**
Partly, and we say so in `docs/ASSUMPTIONS.md`. Three things limit it. The baselines get the same
advantage: they are tuned on the same training cities. The simulator deliberately breaks the
matcher: it drops distinguishing words, and all 71 of our automatic wrong hotel pairs come
from exactly that. And at double the error rate our precision stays at 99.5% while recall
falls to 40.7%: the method degrades into more questions, not into wrong merges.

**What happened on real data?**
On the Fodors-Zagats restaurant benchmark, 864 real listings. With only 88 labelled matches,
a 1% error budget cannot be proven (it needs 299), so the system declined to merge and sent
22 pairs to review, 21 of them true matches. At a 5% budget it merged 19 pairs, all 19
correct. At a plain cut-off the same model scores F1 0.977. It is a small and easy benchmark;
we use it to show the product tier is not tied to our simulator, nothing more.

**And on real hotels?**
OpenStreetMap and Wikidata as two suppliers, the OpenStreetMap `wikidata` tag as truth, four
held-out cities, the models as shipped. Of 674 known hotel pairs SameSame found 93.5%; an
identical-name rule finds 56.7%. 92.8% of its merges agree with the tag. That is below the
99% on simulated feeds, for two reasons we can show: the tag is imperfect (Wikidata often has
two items for one hotel), and there are real mistakes, such as two neighbouring Paris hotels
with nearly the same name. For attractions: 73.1% found, 89.6% agreement, and most misses are
a French name against an English one. A fuzzy rule tuned on real names is behind us on hotels
(F1 0.906 against 0.931) and slightly ahead on sightseeing (0.825 against 0.805). It checks
the product level only: no rooms, no options, no prices. Say all of that; do not round it up.

**Where does it fail?**
Three places. When a supplier drops the one word that distinguishes two options, we merge them
wrongly: 71 hotel pairs out of 17,060 automatic ones. When one supplier lists two different
rooms under identical wording, an answer about one is applied to the other: after full review
66 of the 233 remaining wrong hotel pairs are of this kind. And sightseeing product
matching made 42 wrong pairs of 5,343, inside the 1% budget. None of the first two can be
fixed by reading text; the supplier has to send the fact.

**How were the baselines chosen?**
They are what a team builds first: fuzzy text plus distance, TF-IDF plus distance, and a
two-stage pipeline that matches the product and then the option. Each is tuned for its best F1
on the training cities. We report all three so that nobody can say we picked a weak one.

**How do you know 0.42% is not luck?**
The thresholds are not tuned to the test set. They are Clopper–Pearson 95% bounds computed on
cross-fitted scores from the training cities, for a 1% budget, and the held-out result came in
under the budget on both verticals. The count behind it is 71 wrong pairs in 17,060.

## C. The engineering **[S]**

**Walk us through the architecture.**
Matching is offline, per destination: adapters, signature, product tier, variant tier, merged
record, review queue. The result goes to a store and to a snapshot file. A Go service loads the
snapshot and ranks: listing page, product page, and live offers. The two halves share one file,
swapped atomically. A review answer is a row in the store; the affected destination is rebuilt.

**Why Go and Python?**
Python for the part that changes often and runs offline. Go for the part that runs on every
search: one static binary, standard library only, 13 ms at p95 for 6,296 offers on one core.
A test starts the Go binary and requires the same answers as the Python reference, down to the
reason text.

**Does it scale?**
Destinations are independent, so the offline job scales out by city; we measured
106,320 listings in 64.53 s on two CPUs and 2 GB. The honest limit is one very dense
city, where candidate pairs per record grow; we would cap block size and we already measure
what that costs in recall. Online, the ranker is stateless and held 16 MB for the demo.
We have not load-tested over a network.

**What happens when a supplier changes its feed format?**
An adapter is a JSON configuration file. Rows that do not parse are quarantined with a reason
and the run continues. Product ids are stored per supplier record, so a re-run keeps them.

**How does a new supplier get ranked with no history?**
Its reliability starts at the fleet average and moves with its own bookings: twenty
pseudo-bookings of prior. Our supplier F has 14 bookings and no failure, and is estimated at
98.0%, not 100%. Card ranking needs no click history either.

**How do you handle live prices?**
Matching is not repeated. The live response is posted to `/rank`; each offer is found by
supplier and option id and ranked with the same rules. An offer the catalogue has never seen
comes back as unmatched and is sold on its own. You saw this in the demo in about a millisecond.

**What about security and audit?**
Configuration from the environment, no secrets in the repository. Writes are validated, can
require a token, are attributed to a reviewer and are idempotent. Every build and decision is a
receipt carrying the hash of the previous one; a test edits the log and the check catches it.
We did not build accounts and roles.

**Is it tested?**
103 Python tests: each tier, the adapters, the whole pipeline against the simulator's truth, the
store including tamper detection and restart, the API, Go-versus-Python parity and the check on
real places. 13 Go tests: the ranking rules, one at a time. The same tests pass inside the Docker image.

**Did you use AI to build this?**
Yes, an AI coding agent wrote most of the code under our direction, and the README says so. The
design choices, the review of what it produced and the responsibility are ours. The product
itself calls no AI service when it runs.

## D. The business **[V]**

**What is the business impact?**
Three leaks: wrong-item prices, missed best prices, failed bookings. We measured a proxy for
each. Wrong-item prices fall from 25.6% to 0.3%; searches that see the true best price rise from
40.6% to 67.4% automatically and 94.5% after review; expected failed bookings fall from
5.33% to 4.13%. The Proof page turns these into money with inputs you can change. We do
not claim a conversion number.

**How would TBO adopt it without risk?**
Shadow mode with the kill switch on: it produces a mapping table and a queue beside the existing
mapping and changes nothing a buyer sees. Then thresholds are re-fitted on TBO's labelled pairs,
then one destination per vertical is switched on. `docs/BUSINESS_CASE.md` has a four-week plan.

**Who has to do the reviewing, and how much?**
Mapping analysts. On held-out hotels, 25 rules cleared 2,529 of 4,303 questions. What
remains is ordered by the price gap it hides, and anything unanswered is still on sale.

**How is this different from what TBO already has?**
We do not know what TBO runs internally and will not guess. What we can say is what this adds to
any hotel-level mapping: the variant level, the three-way outcome instead of yes or no, the
reason on every offer, and the proven error budget.

**What would you build next?**
Run the benchmark on TBO's labelled pairs. Then parallel workers per destination, perceptual
image matching, non-English titles, and learning the card weights from clicks.

## E. Questions to turn around

**"What does your sightseeing API return for inclusions: free text, a list, or codes?"**
It decides how much of our variant tier is parsing and how much is lookup.

**"Do you have per-supplier booking outcomes?"** Our reliability estimate needs them.

**"How do you measure a wrong mapping today?"** It tells us which of our metrics you would trust.
