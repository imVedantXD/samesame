# Demo script

Five minutes, live. Start the demo before the session (`./run.sh`), open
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
| 5 | Why sheet | "Three questions, three methods. Same product: probability. Same variant: logic. Which offer: arithmetic. Each shows its evidence. No language model." | The three coloured panels |
| 6 | Live re-rank | "A live search: new prices, some offers missing. Nothing is matched again; each offer is looked up by id and the Go ranker reorders in about a millisecond." | The yellow tile with the milliseconds |
| 7 | Hotels, "atlantis" | "Hotels. The Palm and The Royal share a name and a beach. They stay two hotels. Inside each, rooms are mapped by class, bed, view and board." | Two cards |
| 8 | Review desk | "What we cannot prove, we ask. I teach one phrase…" *click "No meaning, ignore" on hollywood* "…and 55 questions are gone in a fifth of a second. Everything here can be undone." | The toast; then *Undo last decision* |
| 9 | Proof | "Measured on four cities the model never saw, against three tuned baselines, on simulated feeds. Wrong-item prices: 25.6% down to 0.3%. Best price seen: 40.6% up to 67.4% with no human input." | The four tiles; scroll to the loss calculator if asked about money |
| 10 | Audit | "Every build and every decision is a receipt chained to the one before. Match the product, keep the difference, explain the choice." | "Intact" |

## If you have two minutes

Steps 1, 2, 4, 8, 9.

## If something breaks

- **The page does not load.** Check the terminal. `./run.sh` again takes three seconds.
- **The Go ranker is missing.** The demo runs on the Python path. Nothing else changes.
- **No network at the venue.** The demo needs none: fonts and scripts are local.
- **The laptop fails.** Play the demo video; it shows the same ten steps on the same build.
- **A question takes you off script.** Close the tour with ✕, use the tabs, and restart the tour
  from any step later.

## After step 8, reset

The demo keeps reviewer decisions in `data/catalog.db`. To start clean before the next audience:
press *Undo last decision* until it is greyed out, or stop the demo and run
`python -m samesame.cli build --fresh`.

## Things a judge may ask you to do live

- *"Search something else."* Sightseeing: cruise, desert, museum. Hotels: marriott, atlantis.
- *"Change the travel date."* "Tomorrow" closes most free-cancellation windows; the order changes and the reasons change with it.
- *"Change the buyer."* Price first, balanced, flexible: the penalties are stated in `samesame/rank.py`.
- *"Show me a wrong one."* Proof page, hotels: the wrong pairs come from listings where the supplier dropped the distinguishing word. Say that plainly.
- *"Turn the model off."* `SAMESAME_AUTOMERGE=0 ./run.sh`: nothing merges without a person.
