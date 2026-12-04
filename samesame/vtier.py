"""Tier V: is it the same variant?

Variant facts are stated facts (transfers or not, king or twin), so this tier is logic, not
similarity. Two options are compared slot by slot and every slot gives one of three answers:

    same      both sides state the same value
    diff      both sides state different values     -> different variant, with certainty
    unsure    at least one side does not say        -> never treated as equal

One `diff` is enough to split. With no `diff` but some `unsure`, the option stays a variant of
its own (still sellable, never price-compared with the others) and a question goes to review.

Every option therefore ends in exactly one state; none is dropped and none is guessed:

    verified    all facts stated and identical to the other members of its variant
    reviewed    a person linked it
    separate    differs from every other variant on a stated fact (or is the only option)
    unverified  cannot be proven same or different yet: own variant, queued for review
"""
import hashlib
from collections import Counter, defaultdict

from rapidfuzz import fuzz

from .signature import HOTEL_SLOTS, SIGHT_SLOTS, residual_runs, stop_words
from .text import clean

SAME, DIFF, UNSURE = "same", "diff", "unsure"
NOT_A_FACTOR = "-"          # a slot the product's own listings never disagree on
BOARD_NAMES = {"RO": "Room only", "BB": "Breakfast", "HB": "Half board", "FB": "Full board",
               "AI": "All inclusive", None: "Board not stated"}


def slots_of(vertical):
    return SIGHT_SLOTS if vertical == "sightseeing" else HOTEL_SLOTS


def compare(a, b, vertical):
    """Three-valued comparison of two fact sets. Returns (verdict, rows); each row is
    (slot, value_a, value_b, answer)."""
    rows = []
    for s in slots_of(vertical):
        x, y = a["v"][s], b["v"][s]
        if x is None or y is None or s in a["unknown"] or s in b["unknown"]:
            r = UNSURE
        else:
            r = SAME if x == y else DIFF
        rows.append((s, x, y, r))
    if a["dist"] != b["dist"]:
        # disjoint named options are different; overlapping ones need a person
        r = DIFF if not (a["dist"] & b["dist"]) and not (a["resid"] or b["resid"]) else UNSURE
        rows.append(("named option", sorted(a["dist"]), sorted(b["dist"]), r))
    elif a["dist"]:
        rows.append(("named option", sorted(a["dist"]), sorted(b["dist"]), SAME))
    if a["resid"] != b["resid"]:
        rows.append(("unexplained words", sorted(a["resid"]), sorted(b["resid"]), UNSURE))
    answers = {r[3] for r in rows}
    return (DIFF if DIFF in answers else UNSURE if UNSURE in answers else SAME), rows


def label(vertical, v, dist=(), resid=()):
    """Short human-readable name of a variant."""
    named = [w.title() for w in sorted(dist)] + [w.title() for w in sorted(resid)]
    if vertical == "hotel":
        parts = [(v["room_class"] or "?").replace("_", " ").replace("+", " / ").title(),
                 (v["bed"] or "bed not stated").replace("+", " or ").capitalize()]
        if v["view"] not in ("none", None):
            parts.append(v["view"].replace("+", " / ").title() + " view")
        parts += [e.replace("_", " ").title() for e in v["extra"]] + named
        return " · ".join(parts + [BOARD_NAMES.get(v["board"], str(v["board"]))])
    parts = []
    if v["level"]:
        parts.append("Level " + "+".join(str(x) for x in v["level"]))
    parts += named
    parts += {"fast_track": ["Fast track"], "vip": ["VIP"]}.get(v["access"], [])
    if v["time"] == "prime":
        parts.append("Prime hours")
    if v["day"] and v["day"] > 1:
        parts.append(f"{v['day']}-day")
    if isinstance(v["duration"], (int, float)) and v["duration"]:
        d = v["duration"]
        parts.append(f"{int(round(d * 60))} min" if d < 1 else f"{d:g} h")
    parts += {"shared": ["Shared transfers"], "private": ["Private transfers"]}.get(v["transfers"], [])
    if v["meal"] not in ("none", None):
        parts.append(" + ".join(w.capitalize() for w in v["meal"].split("+")))
    parts += {"live": ["Live guide"], "audio": ["Audio guide"]}.get(v["guide"], [])
    silent = [k for k in ("transfers", "meal", "guide") if v[k] is None]
    if silent:
        parts.append("not stated: " + ", ".join(silent))
    return " · ".join(parts) if parts else "Standard entry"


def _vid(*parts):
    return "V" + hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:10]


def _core_tokens(options):
    """Split the title words of a product cluster into two sets.

    core   name words: used by at least two suppliers (or by the only supplier), on every
           record of each supplier that uses them
    local  words a supplier puts on some of its records but not others. The supplier itself
           uses them to tell its records apart, so they can never be mere naming.
    """
    by_sup, seen = defaultdict(list), set()
    for o in options:
        if o["rec"] not in seen:
            seen.add(o["rec"])
            by_sup[o["key"][0]].append(set(o["sig"]["p_seq"]))
    if len(by_sup) >= 2:
        count = Counter(t for sets in by_sup.values() for t in set().union(*sets))
        core = {t for t, c in count.items() if c >= 2}
    else:
        core = set().union(*next(iter(by_sup.values())))
    local = set()
    for sets in by_sup.values():
        if len(sets) > 1:
            every = set().union(*sets)
            for t in every - set.intersection(*sets):
                # a typo of a word on a sibling record is not a discriminator
                if not any(u != t and len(t) >= 4 and fuzz.ratio(t, u) >= 80 for u in every):
                    local.add(t)
    return core - local, local


def _facts(o, vertical, core, local, city, ignore, distinct, stop, variant_words):
    sig = o["sig"]
    text = sig["o_rest"]
    if vertical == "sightseeing":
        def is_name(t):
            if t in core or t in city or t in stop:
                return True
            if t in local:
                return False                      # the supplier tells its own records apart with it
            if len(t) >= 4 and any(len(c) >= 4 and fuzz.ratio(t, c) >= 80 for c in core):
                return True                       # a typo of a name word
            # A title word no other supplier uses. The product tier has already weighed it
            # as naming. It is kept as a variant question only if suppliers use that word
            # to tell options apart somewhere in the catalogue.
            return variant_words is not None and t not in variant_words
        title = " ".join("|" if (t == "|" or is_name(t)) else t for t in sig["t_rest"].split())
        text = title + " | " + text
    def scrub(text):
        """Apply taught phrase rules; return (runs, words, named options found)."""
        text, named = " " + " ".join(text.split()) + " ", set()
        for ph, canonical in distinct:
            if f" {ph} " in text:
                named |= {w for w in canonical.split() if w not in stop}
                text = text.replace(f" {ph} ", " | ")
        for ph in ignore:
            text = text.replace(f" {ph} ", " | ")
        runs = residual_runs(text, stop)
        words = {t for r in runs for t in r.split() if t not in stop and not t.isdigit() and len(t) > 1}
        return runs, words, named
    runs, words, dist = scrub(text)
    i_runs, i_words, i_named = scrub(sig["i_rest"])
    return {"v": dict(sig["v"]), "unknown": list(sig["unknown"]), "dist": dist | i_named,
            "resid": words | i_words, "runs": runs + i_runs, "incl_words": i_words,
            "has_list": sig["has_list"], "conflict": set(sig.get("conflict", ()))}


def _close_inclusions(f):
    """A complete inclusion list with nothing left unexplained proves what is absent."""
    if f["has_list"] and not (f["incl_words"] & f["resid"]):
        for slot in ("transfers", "meal", "guide"):
            if f["v"][slot] is None and slot not in f["conflict"]:
                f["v"][slot] = "none"
                f["unknown"] = [u for u in f["unknown"] if u != slot]


def _discriminating_slots(facts):
    """Level and duration only matter where the product's own listings show they vary."""
    if any(f["v"]["level"] for f in facts):
        for f in facts:
            if not f["v"]["level"]:
                f["unknown"].append("level")
    groups = []
    for h in sorted({f["v"]["duration"] for f in facts if f["v"]["duration"]}):
        if groups and h / groups[-1][0] <= 1.34:
            groups[-1].append(h)
        else:
            groups.append([h])
    rep = {h: g[0] for g in groups for h in g}
    for f in facts:
        d = f["v"]["duration"]
        if len(groups) <= 1:
            f["v"]["duration"] = NOT_A_FACTOR       # nobody disagrees: not part of the variant
        elif d:
            f["v"]["duration"] = rep[d]
        else:
            f["unknown"].append("duration")


def _self_competition(options, facts, slots):
    """A supplier does not list the same ticket twice under two names. When one supplier has
    two options with identical slot facts, the words that tell them apart name a variant."""
    words = set()
    by_sup = defaultdict(list)
    for o, f in zip(options, facts):
        by_sup[o["key"][0]].append(f)
    for fs in by_sup.values():
        for i in range(len(fs)):
            for j in range(i + 1, len(fs)):
                a, b = fs[i], fs[j]
                if (a["resid"] != b["resid"] and a["dist"] == b["dist"]
                        and set(a["unknown"]) == set(b["unknown"])
                        and all(a["v"][s] == b["v"][s] for s in slots)):
                    words |= a["resid"] ^ b["resid"]
    for f in facts:
        hit = f["resid"] & words
        f["dist"] |= hit
        f["resid"] -= hit
    return words


def resolve_variants(options, vertical, city, lex, anchor, must=(), cannot=(), infer=False,
                     variant_words=None):
    """Group the options of one product into variants.

    options  [{"key": (supplier, option_code), "rec": record key, "row": int, "sig": signature}]
    must     pairs of option keys a reviewer declared the same variant
    cannot   pairs of option keys a reviewer declared different
    infer    experiment only: when an option is silent on a fact and exactly one variant
             could hold it, merge it there. Measured to be wrong about one time in five on
             the test feeds, so it is OFF; the single candidate is shown to the reviewer as
             a suggestion instead.
    variant_words  words seen in option position anywhere in the catalogue; None = treat
             every unmatched title word as a variant question (strictest)
    Returns (variants, review_items, info).
    """
    slots, stop = slots_of(vertical), stop_words(vertical)
    core, local = _core_tokens(options) if vertical == "sightseeing" else (set(), set())
    ignore, distinct = lex.term_rules(vertical, [anchor])
    city_tokens = set(clean(city).split())
    facts = [_facts(o, vertical, core, local, city_tokens, ignore, distinct, stop, variant_words)
             for o in options]
    auto_words = set()
    if vertical == "sightseeing":
        auto_words = _self_competition(options, facts, slots)
        for f in facts:
            _close_inclusions(f)
        _discriminating_slots(facts)

    # 1. nodes: options whose stated facts are identical
    nodes, index = [], {}
    for o, f in zip(options, facts):
        base = (tuple(f["v"][s] for s in slots), tuple(sorted(f["dist"])), tuple(sorted(f["resid"])))
        is_open = bool(f["unknown"])
        key = ("O", o["key"][0], base, tuple(sorted(set(f["unknown"])))) if is_open else ("K", base)
        if key not in index:
            index[key] = len(nodes)
            nodes.append({"key": key, "open": is_open, "facts": f, "members": [], "how": {}})
        nodes[index[key]]["members"].append(o)
    order = sorted(range(len(nodes)), key=lambda i: (nodes[i]["open"], -len(nodes[i]["members"]),
                                                    repr(nodes[i]["key"])))
    nodes = [nodes[i] for i in order]
    where = {o["key"]: i for i, n in enumerate(nodes) for o in n["members"]}
    for n in nodes:
        for o in n["members"]:
            n["how"][o["key"]] = "verified" if not n["open"] else "own"

    # 2. reviewer links: merge nodes, the earlier (better known) one hosts
    parent = list(range(len(nodes)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def merge(i, j, how):
        i, j = find(i), find(j)
        if i == j:
            return
        host, guest = min(i, j), max(i, j)
        for o in nodes[guest]["members"]:
            nodes[host]["how"][o["key"]] = how
        for k, v in nodes[guest]["how"].items():
            nodes[host]["how"].setdefault(k, v)
        nodes[host]["members"] += nodes[guest]["members"]
        parent[guest] = host
    for a, b in must:
        if a in where and b in where:
            merge(where[a], where[b], "reviewed")
    apart = {frozenset((find(where[a]), find(where[b]))) for a, b in cannot if a in where and b in where}

    def verdict(i, j):
        if frozenset((i, j)) in apart:
            return DIFF
        return compare(nodes[i]["facts"], nodes[j]["facts"], vertical)[0]

    # 3. single-candidate inference: silent on a slot, and only one variant could hold it
    roots = sorted({find(i) for i in range(len(nodes))})
    unsure = {i: [j for j in roots if j != i and verdict(i, j) == UNSURE] for i in roots}
    if infer:
        for i in roots:
            f = nodes[i]["facts"]
            if nodes[i]["open"] and len(unsure[i]) == 1:
                j = unsure[i][0]
                g = nodes[j]["facts"]
                if not nodes[j]["open"] and f["resid"] == g["resid"] and f["dist"] == g["dist"]:
                    merge(j, i, "inferred")
    roots = sorted({find(i) for i in range(len(nodes))})

    # 4. variants and the questions that remain
    variants, reviews = [], []
    for i in roots:
        n, f = nodes[i], nodes[i]["facts"]
        earlier = [j for j in roots if j < i and verdict(i, j) == UNSURE]
        rep = min(o["key"] for o in n["members"])
        suppliers = {o["key"][0] for o in n["members"]}
        status = "unverified" if earlier else "verified" if len(suppliers) > 1 else "separate"
        vid = _vid(anchor, n["key"]) if not n["open"] else _vid(anchor, rep)
        variants.append({"id": vid, "status": status, "open": n["open"], "facts": f,
                         "label": label(vertical, f["v"], f["dist"], f["resid"]),
                         "members": n["members"], "how": n["how"], "rep": rep,
                         "unknown": sorted(set(f["unknown"])), "node": i})
        if earlier:
            reviews.append({
                "kind": "variant", "product": anchor, "vertical": vertical, "option": rep,
                "unknown": sorted(set(f["unknown"])), "runs": f["runs"],
                "candidates": [{"option": min(o["key"] for o in nodes[j]["members"]),
                                "label": label(vertical, nodes[j]["facts"]["v"], nodes[j]["facts"]["dist"],
                                               nodes[j]["facts"]["resid"]),
                                "suppliers": len({o["key"][0] for o in nodes[j]["members"]}),
                                "runs": nodes[j]["facts"]["runs"]} for j in earlier]})
    return variants, reviews, {"core": sorted(core), "auto_words": sorted(auto_words)}
