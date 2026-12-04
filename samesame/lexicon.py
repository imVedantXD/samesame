"""Slot vocabularies: the only place where domain words live.

A *slot* is one typed fact about a listing (transfers, meal, bed type...). Each slot has a
closed set of values and, for each value, the phrases suppliers use for it. The vocabulary is
open-ended on purpose: a phrase that is not listed here is never guessed at. It is kept as an
"unknown term", the listing goes to review, and the reviewer's answer is stored as an alias
(see `Lexicon.teach`), so the same phrase is understood everywhere from then on.
"""
import re

from rapidfuzz.distance import DamerauLevenshtein

# ---- sightseeing ---------------------------------------------------------------------------
SIGHT = {
    "transfers": {
        "private": ["private transfers", "private transfer", "private hotel transfers",
                    "private car pickup", "private car", "private pickup", "pvt transfers",
                    "pvt transfer", "private vehicle", "private tour"],
        "shared": ["shared transfers", "shared transfer", "shared hotel transfers",
                   "hotel transfers", "hotel transfer", "hotel pickup", "hotel pick up",
                   "pickup and drop off", "pickup and drop", "pick up and drop off",
                   "sic transfers", "sic transfer", "sic basis", "sharing transfers",
                   "round trip transfers", "coach transfers", "with transfers", "transfers",
                   "transfer"],
        "none": ["without transfers", "no transfers", "ticket only", "tickets only",
                 "entry only", "admission only"],
    },
    "meal": {
        "dinner": ["bbq dinner", "buffet dinner", "dinner included", "dinner"],
        "lunch": ["buffet lunch", "lunch included", "lunch"],
        "none": ["no meals", "without meals", "meals not included"],
    },
    "guide": {
        "live": ["guided tour", "live guide", "tour guide", "local guide", "expert guide",
                 "with guide", "guide", "guided"],
        "audio": ["audio guide", "audioguide", "audio tour"],
        "none": ["self guided", "no guide", "without guide"],
    },
    "access": {
        "vip": ["vip access", "vip", "first class"],
        "fast_track": ["skip the line", "skip the queue", "fast track", "fast lane",
                       "express pass", "priority access", "priority entry", "front of line"],
        "general": ["general admission", "general entry", "standard admission",
                    "standard entry", "standard ticket", "regular ticket"],
    },
    "time": {
        "prime": ["prime hours", "prime time", "sunset", "peak hours"],
        "any": ["non prime hours", "non prime", "off peak"],
    },
}
# value that wins when a listing mentions two values of one slot
SIGHT_PRIORITY = {"transfers": ["private", "shared", "none"], "meal": ["dinner", "lunch", "none"],
                  "guide": ["live", "audio", "none"], "access": ["vip", "fast_track", "general"],
                  "time": ["prime", "any"]}
# default when a slot is not mentioned. Inclusion slots only default when the listing carries
# a complete, fully understood inclusion list (a thin listing cannot prove an absence).
SIGHT_DEFAULT = {"transfers": "none", "meal": "none", "guide": "none", "access": "general",
                 "time": "any"}
SIGHT_INCLUSION_SLOTS = ("transfers", "meal", "guide")
# inclusion items that carry no variant information
NEUTRAL_ITEMS = {"entry ticket", "entry tickets", "admission ticket", "admission",
                 "entrance fees", "entrance fee", "entry", "ticket", "tickets", "all taxes",
                 "taxes", "vat", "bottled water", "wifi", "free wifi", "e ticket",
                 "mobile ticket"}
# words that never identify a product or a variant
STOP = set("""a an and at the of to in on for from by with without or per incl including
 ticket tickets entry entrance admission pass passes e eticket voucher official experience
 visit tour tours trip day combo package deal standard general regular basic access option
 adult child book online included includes include plus via your our tkt tkts tix""".split())

# ---- hotel rooms ---------------------------------------------------------------------------
HOTEL = {
    "room_class": {
        "junior_suite": ["junior suite", "jr suite", "jnr suite"],
        "suite": ["suite"], "standard": ["standard", "std", "classic"],
        "superior": ["superior", "sup"], "deluxe": ["deluxe", "dlx", "delux", "de luxe"],
        "premier": ["premier", "premium"], "executive": ["executive", "exec", "exe"],
        "club": ["club room", "club"], "family": ["family"], "studio": ["studio"],
        "apartment": ["apartment", "apt"], "villa": ["villa"],
    },
    "bed": {
        "king": ["1 king bed", "king size bed", "king bed", "king", "kng"],
        "queen": ["1 queen bed", "queen bed", "queen", "qn"],
        "twin": ["2 single beds", "two single beds", "twin beds", "2 twin beds", "twin", "twn"],
        "double": ["1 double bed", "double bed", "double", "dbl"],
        "single": ["1 single bed", "single bed", "single", "sgl"],
    },
    "view": {
        "sea": ["sea view", "seaview", "ocean view", "oceanview", "sea facing", "sv"],
        "city": ["city view", "cityview", "cv"], "garden": ["garden view", "gv"],
        "pool": ["pool view", "pv"],
    },
    "board": {
        "AI": ["all inclusive", "ai"], "FB": ["full board", "fb", "all meals"],
        "HB": ["half board", "hb", "breakfast and dinner"],
        "BB": ["bed and breakfast", "breakfast included", "with breakfast", "incl breakfast",
               "breakfast", "bb"],
        "RO": ["room only", "ro", "no meals"],
    },
    "extra": {
        "balcony": ["balcony", "terrace"], "club_access": ["club access", "lounge access"],
        "accessible": ["accessible"],
    },
    # rate-plan words that leak into room names. They describe the OFFER, not the room, so
    # they are stripped here and never take part in variant matching.
    "rate_plan": {
        "leak": ["non refundable", "nonrefundable", "nrf", "advance purchase", "early bird",
                 "member rate", "members only", "special offer", "promo", "last minute",
                 "free cancellation", "pay later", "hot deal", "mobile rate", "best rate"],
    },
}
HOTEL_DEFAULT = {"room_class": "standard", "view": "none"}       # bed and board: no default
HOTEL_STOP = set("""room rooms bed beds with and the a an of 1 one guest guests type size non
 smoking view or for in""".split())
HOTEL_NAME_STOP = set("hotel the by and at a an of".split())
# abbreviations seen in hotel names, expanded before anything else looks at the name
HOTEL_ABBR = {"htl": "hotel", "hotels": "hotel", "apts": "apartments", "apt": "apartments", "apartment": "apartments",
              "stes": "suites", "ste": "suites", "suite": "suites", "resid": "residency", "res": "residences",
              "residence": "residences", "intl": "international", "ctr": "centre", "center": "centre",
              "rst": "resort", "resorts": "resort", "twr": "tower", "towers": "tower", "villas": "villa",
              "mt": "mount", "ft": "fort", "bch": "beach", "arpt": "airport"}
# words that separate sibling properties: a different one of these means a different building
HOTEL_QUALIFIERS = set("""apartments suites resort inn residences residency villa hostel express lodge tower annex
 airport beach north south east west creek riverside waterfront station gardens downtown central plus garden
 boutique club palace plaza court house""".split())
# structured meal fields, including the enumeration used by the TBO hotel API
BOARD_FIELD = {"room_only": "RO", "room only": "RO", "ro": "RO", "breakfast": "BB", "bb": "BB",
               "bed and breakfast": "BB", "half_board": "HB", "half board": "HB", "hb": "HB",
               "full_board": "FB", "full board": "FB", "fb": "FB", "all_inclusive": "AI",
               "all inclusive": "AI", "ai": "AI"}


class Lexicon:
    """Compiled phrase tables for both verticals, plus everything learned from review."""

    def __init__(self, aliases=()):
        self.aliases = []            # (vertical, phrase, kind, slot, value, scope)
        self._terms = {"sightseeing": [], "hotel": []}       # (phrase, kind, scope)
        self._tables = {"sightseeing": self._flatten(SIGHT), "hotel": self._flatten(HOTEL)}
        self._rx, self._cache, self._vocab = {}, {}, {}
        self.conventions = {}        # (vertical, supplier, slot) -> value when the supplier is silent
        for a in aliases:
            self.teach(*a)

    @staticmethod
    def _flatten(vocab):
        return {p: (slot, value) for slot, vals in vocab.items()
                for value, phrases in vals.items() for p in phrases}

    def teach(self, vertical, phrase, kind, slot=None, value=None, scope=None):
        """Store a reviewer's answer about a phrase nobody had explained.

        kind 'slot'     the phrase means slot=value            (everywhere)
        kind 'ignore'   the phrase carries no variant meaning  (everywhere, or one product)
        kind 'distinct' the phrase names a separate variant    (everywhere, or one product);
                        `value` may give its canonical name, so that 'quad biking' and
                        'quad bike' count as the same named option
        kind 'convention' `phrase` is a supplier id: when this supplier says nothing at all
                        about `slot`, it means `value` ("no meal mentioned = room only")
        `scope` is a product id, or None for everywhere.
        """
        phrase = " ".join(str(phrase).split())
        self.aliases.append((vertical, phrase, kind, slot, value, scope))
        if kind == "convention":
            self.conventions[(vertical, phrase, slot)] = value
        elif kind == "slot":
            self._tables[vertical][phrase] = (slot, value)
            self._rx.pop(vertical, None)
            self._vocab.pop(vertical, None)
        else:
            self._terms[vertical].append((phrase, kind, scope, value))
        self._cache.clear()

    def term_rules(self, vertical, scopes=()):
        """(ignored phrases, distinguishing phrases) that apply to a product, longest first."""
        keys = set(scopes)
        ign = {p for p, k, sc, _ in self._terms[vertical] if k == "ignore" and (sc is None or sc in keys)}
        dis = {(p, v or p) for p, k, sc, v in self._terms[vertical] if k == "distinct" and (sc is None or sc in keys)}
        return sorted(ign, key=lambda p: (-len(p), p)), sorted(dis, key=lambda pv: (-len(pv[0]), pv[0]))

    def global_terms(self, vertical, kind):
        return {v or p for p, k, sc, v in self._terms[vertical] if k == kind and sc is None}

    def _regex(self, vertical):
        if vertical not in self._rx:
            phrases = sorted(self._tables[vertical], key=len, reverse=True)
            self._rx[vertical] = re.compile(
                r"(?<![a-z0-9])(" + "|".join(re.escape(p) for p in phrases) + r")(?![a-z0-9])")
        return self._rx[vertical]

    def _words(self, vertical):
        """Single vocabulary words long enough to be safe spelling targets."""
        if vertical not in self._vocab:
            every = {w for p in self._tables[vertical] for w in p.split()}
            self._vocab[vertical] = (every, sorted(w for w in every if len(w) >= 6))
        return self._vocab[vertical]

    def _spell(self, text, vertical):
        """Repair one-edit typos of vocabulary words ('brekfast' -> 'breakfast'). Only long
        words, same first letter, and only when exactly one vocabulary word is that close."""
        every, targets = self._words(vertical)
        out, fixes = [], []
        for tok in text.split():
            if len(tok) >= 5 and tok.isalpha() and tok not in every:
                near = [w for w in targets if w[0] == tok[0] and abs(len(w) - len(tok)) <= 1
                        and DamerauLevenshtein.distance(tok, w, score_cutoff=1) == 1]
                if len(near) == 1:
                    fixes.append((tok, near[0]))
                    tok = near[0]
            out.append(tok)
        return " ".join(out), fixes

    def spell(self, text, vertical):
        return self._spell(text, vertical)[0]

    def match(self, text, vertical, spell=True):
        """Find slot phrases in cleaned text.

        Returns (rest, hits, fixes): `rest` is the text with every recognised phrase replaced
        by '|' (so that words on either side are not read as one phrase), `hits` is
        [(slot, value, phrase)], `fixes` is [(typo, correction)].
        """
        key = (vertical, text, spell)
        got = self._cache.get(key)
        if got is None:
            fixed, fixes = self._spell(text, vertical) if spell else (text, [])
            hits, table = [], self._tables[vertical]

            def take(m):
                slot, value = table[m.group(1)]
                hits.append((slot, value, m.group(1)))
                return " | "
            rest = " ".join(self._regex(vertical).sub(take, fixed).split())
            got = self._cache[key] = (rest, tuple(hits), tuple(fixes))
        return got

    def suggest(self, phrase, vertical):
        """Nearest known phrase, as a hint for the reviewer (never applied automatically)."""
        from rapidfuzz import fuzz, process
        table = self._tables[vertical]
        best = process.extractOne(phrase, list(table), scorer=fuzz.WRatio, score_cutoff=86)
        if not best:
            return None
        slot, value = table[best[0]]
        return {"slot": slot, "value": value, "like": best[0], "score": round(best[1])}
