# Business case

## 1. Three ways a multi-supplier catalogue loses money

| Leak | What happens | Who pays |
|---|---|---|
| **Wrong-item price** | Two listings are merged that are not the same thing, and the cheaper price is shown for the dearer product | The buyer finds out at the hotel or the attraction. TBO pays in refunds, disputes and trust |
| **Missed best price** | The same thing from another supplier is not recognised, so the buyer is shown a higher price than TBO could offer | TBO loses the booking to whoever shows the lower price |
| **Failed booking** | The cheapest offer comes from a supplier that confirms less often | Operations cost, re-accommodation, a lost agent |

A matcher that merges more reduces the second leak and increases the first. That trade-off is
why "more aggressive fuzzy matching" does not solve the problem. SameSame separates the two:
it merges only what it can prove, and turns the rest into questions ordered by money.

## 2. What we measured

On four held-out cities of simulated feeds (26,561 listings, six suppliers):

| | Hotels | Sightseeing |
|---|---:|---:|
| Searches priced against the wrong item, tuned fuzzy baseline | 25.6% | 25.4% |
| Searches priced against the wrong item, SameSame | 0.3% | 0.0% |
| Searches that see the true best price, no matching | 26.9% | 29.6% |
| …tuned fuzzy baseline | 40.6% | 53.7% |
| …SameSame, no human input | 67.4% | 68.4% |
| …SameSame, review queue answered | 94.5% | 98.9% |
| Expected failed bookings, cheapest-first → ranked (balanced buyer) | 5.33% → 4.13% | 5.43% → 4.14% |
| Lead offer has free cancellation, cheapest-first → ranked | 18% → 50% | 21% → 50% |
| Price paid for that, on average | +2.4% | +2.3% |

These are proxies measured on simulated feeds. They are not conversion figures.

## 3. A loss model you can fill in

The Proof page of the demo has this calculator. The **rates** are the measured ones above. The
**volumes and unit costs are examples**, chosen only to show the arithmetic. Replace them.

```
wrong-item cost  = bookings × wrong-item rate × share that ends in a claim × cost of a claim
margin lost      = bookings × (overpay × elasticity) × booking value × margin
failed bookings  = bookings × expected failure rate × cost of a failure
```

Example inputs: 100,000 hotel bookings a month, $260 average booking value, 8% margin, 5% of
wrong-item displays end in a claim costing $45, a failed booking costs $30, and 1% of bookings
is lost for each 1% of overpay.

| Per month, example inputs | Wrong-item claims | Margin lost to overpricing | Failed bookings | Total |
|---|---:|---:|---:|---:|
| Tuned fuzzy baseline, cheapest-first | $57,488 | $65,728 | $159,900 | $283,116 |
| SameSame, ranked | $675 | $47,008 | $123,900 | $171,583 |
| **Difference** | | | | **$111,532** |

This is a model with stated inputs, not a forecast. Its purpose is to show which input matters:
with these inputs the largest term is failed bookings, then margin lost to overpricing.

## 4. Who uses it

| Person | What they get |
|---|---|
| Travel agent (the buyer) | One card per hotel or attraction; one price per variant; a reason on every offer |
| Mapping analyst | A queue ordered by money, where one answer about a phrase clears every listing that uses it |
| Supply manager | For every offer that is not first, the price at which it would lead: a sentence to send to the supplier |
| Engineering | One mapping table (supplier option → product, variant) and one ranking call; ids that survive re-runs |
| Compliance and finance | A receipt for every change, with who and when, that cannot be edited quietly |

## 5. Why TBO could adopt it

- **It runs beside the existing mapping.** In shadow mode with the kill switch on, it changes
  nothing a buyer sees and produces a mapping table and a queue to compare.
- **Its risk is a setting.** The share of wrong automatic merges is bounded by a budget that is
  proven on labelled pairs. Without enough labels it does not merge at all.
- **It is cheap to run.** CPU only, no per-listing fee, a 16 MB ranker for the demo catalogue.
- **A new supplier is a configuration file.**

## 6. A four-week pilot

| Week | Step | What is measured |
|---|---|---|
| 1 | Adapters on two suppliers per vertical, one destination each. Shadow mode, kill switch on | Rows quarantined; share of options verified, separate, unverified |
| 2 | Re-fit thresholds on TBO's labelled pairs. Compare with the existing mapping on an audited sample of 500 pairs | False-merge rate on the sample; recall against the existing mapping |
| 3 | Two analysts work the queue for a week | Answers per hour; questions cleared per rule; queue age |
| 4 | Automatic merging on for those destinations; A/B on the listing page | Look-to-book; wrong-item complaints; failed bookings; share of searches where the lead is not the cheapest |

## 7. Risks

| Risk | What we do about it |
|---|---|
| Real feeds are messier than our simulator | At double the error rates precision held and recall fell (RESULTS §9): the cost is review time, not wrong merges. On real hotel names from open data the product tier found 93.5% of the known pairs, and 92.8% of its merges agreed with an imperfect truth (RESULTS §11): close to the simulator, not equal to it |
| Too many questions | Rules first; items ordered by money; unanswered options still sell |
| A reviewer answers wrongly | Named receipts; undo; decisions are data and can be audited in bulk |
| Supplier ids change between feed and live search | Those offers return as unmatched and are sold on their own |
| A supplier drops the word that distinguishes two options | No text method can recover it. We count these separately and would raise them with the supplier |
