# Demo script

Five minutes, live. Start the demo before the session (`python run.py`), open
`http://localhost:8000`, and press **Guided tour**. The yellow *Next* button, or the right-arrow
key, moves on. Each step sets up its own screen, so you can jump back at any time.

**Before you start:** browser zoom at 100%, window at least 1400 px wide, header shows
"Ranker: Go". If it shows "Ranker: Python" the demo still works; say "the Python reference is
answering" and move on.

| # | Screen | Say (about 25 seconds each) | Point at |
|---|---|---|---|
| 1 | Supplier feed, "burj" | "Six suppliers sell the Burj Khalifa. This is what their feeds return: 34 listings. The same ticket has many names, and different tickets have almost the same name. Sorted by price, a ticket without transfers undercuts one with transfers. That is not a better price." | Two rows with nearly the same title and different prices |
| 2 | SameSame, "burj" | "With SameSame on: one card. Six suppliers, seven variants. It leads with the best offer of one variant and says why. These five bars are the whole ranking; it needs no click history." | The five bars; "best of 3" |
| 3 | Product page | "Twenty supplier records became one product, and every merged field names its source. Below: the variants. With transfers and without are kept apart." | "from A", "from C"; the variant headers |
| 4 | Offers | "Inside a variant every position has a reason. B leads. F costs more and buys a longer cancellation window. D is dropped because B beats it on every term. And each offer shows the price at which it would lead: that is a sentence for a supplier." | "dominated by B"; "would lead at" |
| 5 | Why sheet | "Ask why about any two listings. Three questions, three methods. Same product: probability. Different variant: logic, because one includes transfers and the other does not. So the prices are never compared. Each panel shows its evidence. No language model." | The three coloured panels; the highlighted words |
| 6 | Live re-rank | *The tour shows the cached order, then presses the button itself after a second and a half.* "A live search: new prices, some offers missing. Nothing is matched again; each offer is looked up by id and the Go ranker reorders in about a millisecond." | The pulsing button; then the yellow tile with the milliseconds |
| 7 | Hotels, "atlantis" | "Hotels. The Palm and The Royal share a name and a beach. They stay two hotels. Inside each, rooms are mapped by class, bed, view and board." | Two cards |
| 8 | Review desk | "What we cannot prove, we ask. I teach one phrase…" *click "No meaning, ignore" on hollywood* "…and 55 questions are gone in a fifth of a second. Everything here can be undone." | The toast; then *Undo last decision* |
| 9 | Proof | "Measured on four cities the model never saw, against three tuned baselines, on simulated feeds. Wrong-item prices: 25.6% down to 0.3%. Best price seen: 40.6% up to 67.4% with no human input." | The four tiles; scroll to the loss calculator if asked about money |
| 10 | Audit | "Every build and every decision is a receipt chained to the one before. Match the product, keep the difference, explain the choice." | "Intact" |

## If you have two minutes

Steps 1, 2, 4, 8, 9.

## The recorded demo

The demo video shows the same ten steps on the same build, recorded from the running prototype
on a fresh store. Its narration, one paragraph per step, is below; read it over the silent
version if you would rather use your own voice. Numbers in it are from the benchmark in
`docs/RESULTS.md` (simulated feeds, held-out cities) and from the screens themselves.

1. This is SameSame, built by team Infinite Innovators for TBO's multi-supplier optimisation challenge. Everything you are about to see is running software. We start with the problem. Six suppliers sell tickets to the Burj Khalifa. Search for it, and their feeds return thirty-four listings. The same ticket appears under many names, and different tickets appear under almost the same name. Sorted by price, a ticket without transfers undercuts a ticket with transfers. That is not a better price. It is a different product.

2. Now switch SameSame on. Thirty-four listings become one card. It shows six suppliers, seven variants, and the best offer of one variant, with the reason it leads. The five small bars are the whole ranking: supplier coverage, price edge, flexibility, reliability and content. It needs no click history, so a new destination ranks sensibly on day one.

3. Open the card. Twenty supplier records were merged into one product, and every field of the merged record names the supplier it came from. Below are the variants. Levels one twenty-four and one twenty-five with shared transfers is one variant. The same levels without transfers is another. Prices are compared inside a variant, and never across.

4. Inside a variant, every position has a reason. Supplier B leads, with the lowest price and free cancellation. Supplier F costs two dollars more and buys a longer cancellation window. Supplier D is dropped, because B is cheaper on equal or better terms. Each offer also shows the price at which it would lead. That is a sentence a supply manager can send to a supplier.

5. Pick any two listings and ask why. SameSame answers three questions with three methods. Is it the same product? That is a probability, from a model with a proven error budget. Is it the same variant? That is logic over stated facts, and unknown is never treated as equal. Here one listing includes transfers and the other does not, so they are never price compared. Which offer is better? That is arithmetic. Each answer shows its evidence, and no language model is involved.

6. Now a live search. Suppliers answer again with new prices, and a few offers do not come back. Nothing is matched again. Each offer is found by its supplier and option id, and the Go ranker reorders the page in about a millisecond. On our held-out cities, ranking a whole destination of more than six thousand hotel offers takes under thirteen milliseconds at the ninety-fifth percentile.

7. Hotels work the same way. Atlantis The Palm and Atlantis The Royal share a name and a beach. SameSame keeps them as two hotels. Inside each one, rooms are mapped by class, bed, view and board, so a twin room with breakfast is only compared with a twin room with breakfast.

8. What cannot be proven is never guessed. It is still sold, on its own, and a question goes to the review desk, ordered by the price gap it hides. A reviewer teaches a phrase once. Here, the word Hollywood carries no meaning. One click, and fifty-five questions are gone, in a fifth of a second. Every answer can be undone.

9. Does it work? We measured on four cities the model never saw, against three baselines tuned on the same data. A tuned fuzzy matcher prices one hotel search in four against the wrong item. SameSame: three in a thousand, and for sightseeing, none. With no human input, two thirds of searches already see the true best price. After review, that rises above ninety-four percent for hotels and ninety-eight for sightseeing. These are results on simulated feeds, and every screen says so.

10. Finally, every build and every human decision leaves a receipt, chained to the one before it, so history cannot be edited quietly. That is SameSame. Match the product. Keep the difference. Explain the choice. The code, one hundred tests, and every number shown here are in the repository. Thank you.

Two things have changed since the recording. It says "one hundred tests": there are 116 now
(103 in Python, 13 in Go). And step 9 can add one sentence: "On real hotels from OpenStreetMap and
Wikidata, with the models unchanged, it found 93.5% of 674 known pairs, and 92.8% of its merges agree
with the tag." Say both live. If asked why 92.8% and not 100, the answer is in `docs/RESULTS.md`,
section 11: the tag is imperfect, and some merges are real mistakes.

## If something breaks

- **The page does not load.** Check the terminal. `python run.py` again takes a few seconds.
- **The Go ranker is missing.** The demo runs on the Python path. Nothing else changes.
- **No network at the venue.** The demo needs none: fonts and scripts are local.
- **The laptop fails.** Play the demo video; it shows the same ten steps on the same build.
- **A question takes you off script.** Close the tour with ✕, use the tabs, and restart the tour
  from any step later.

## After step 8, reset

The demo keeps reviewer decisions in `data/catalog.db`. To start clean before the next audience:
press *Undo last decision* until it is greyed out, or stop the demo and start it with
`python run.py --fresh`.

## Things a judge may ask you to do live

- *"Search something else."* Sightseeing: cruise, desert, museum. Hotels: marriott, atlantis.
- *"Change the travel date."* "Tomorrow" closes most free-cancellation windows; the order changes and the reasons change with it.
- *"Change the buyer."* Price first, balanced, flexible: the penalties are stated in `samesame/rank.py`.
- *"Show me a wrong one."* Proof page, hotels: the wrong pairs come from listings where the supplier dropped the distinguishing word. Say that plainly.
- *"Turn the model off."* `python run.py --no-automerge`: nothing merges without a person.
