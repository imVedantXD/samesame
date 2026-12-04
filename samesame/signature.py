"""PVO signature: split one supplier listing into Product, Variant and Offer slots.

    P  product   what it is         name tokens, place, category
    V  variant   what you receive   typed slots, each with the text that proves it
    O  offer     how you buy it     price, cancellation window, payment, availability

A slot value is one of three things: a stated value, a default that the evidence allows, or
None (unknown). Unknown is never treated as equal to anything later on.
"""
import re

from .lexicon import (BOARD_FIELD, HOTEL_ABBR, HOTEL_DEFAULT, HOTEL_NAME_STOP, HOTEL_STOP, NEUTRAL_ITEMS,
                      SIGHT_DEFAULT, SIGHT_INCLUSION_SLOTS, SIGHT_PRIORITY, STOP)
from .text import clean, parse_cancel, to_usd

EXTRACTOR_VERSION = "pvo-rules-1.1"
SIGHT_SLOTS = ("transfers", "meal", "guide", "access", "time", "level", "day", "duration")
HOTEL_SLOTS = ("room_class", "bed", "view", "board", "extra")

_WORDNUM = [(re.compile(r"\b%s (?=floor|level|day)" % w), "%d " % n)
            for w, n in (("first", 1), ("second", 2), ("third", 3), ("one", 1), ("two", 2),
                         ("three", 3))]
_HOURS = re.compile(r"(?<![a-z0-9.])(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|h)(?![a-z0-9])")
_MINS = re.compile(r"(?<![a-z0-9.])(\d+)\s*(?:minutes?|mins?)(?![a-z0-9])")
_DAYS = re.compile(r"(?<![a-z0-9.])(\d)\s*days?(?![a-z0-9])")
_NUMS = r"((?:\d{1,3}(?:st|nd|rd|th)?\s*(?:and\s+|\+\s*|to\s+)?)+)"
_LVL_AFTER = re.compile(r"(?<![a-z0-9])(?:levels?|lvl|floors?|fl|storey)\s*" + _NUMS)
_LVL_BEFORE = re.compile(_NUMS + r"\s*(?:floors?|levels?)(?![a-z0-9])")
_LVL_L = re.compile(r"(?<![a-z0-9])l(\d{2,3}(?:\s+\d{2,3})*)(?![a-z0-9])")
_INCL = re.compile(r"(?i)\b(?:inclusions?|includes?|included)\s*:\s*([^.]+)")


def _numbers(text):
    """Pull numeric facts out of cleaned text. Returns (remaining text, {unit: value})."""
    for rx, rep in _WORDNUM:
        text = rx.sub(rep, text)
    out = {}
    m = _HOURS.search(text)
    if m:
        out["hours"] = float(m.group(1))
    else:
        m = _MINS.search(text)
        if m:
            out["hours"] = round(int(m.group(1)) / 60.0, 2)
    text = _MINS.sub(" | ", _HOURS.sub(" | ", text))
    m = _DAYS.search(text)
    if m:
        out["day"] = int(m.group(1))
        text = _DAYS.sub(" | ", text)
    levels = set()
    for rx in (_LVL_BEFORE, _LVL_AFTER, _LVL_L):
        for m in rx.finditer(text):
            levels.update(int(d) for d in re.findall(r"\d+", m.group(1)))
        text = rx.sub(" | ", text)
    if levels:
        out["level"] = tuple(sorted(levels))
    return " ".join(text.split()), out


def inclusion_items(listing):
    """The supplier's inclusion list as cleaned strings, or None when there is none.
    A structured list is used as it is; otherwise an 'Includes: a, b, c' sentence in the
    free-text description is split into items."""
    items = (listing.get("attrs") or {}).get("inclusions")
    if items is None:
        m = _INCL.search(listing.get("description") or "")
        if not m:
            return None
        body = m.group(1)
        items = re.split(r"[;•|]", body) if re.search(r"[;•|]", body) else body.split(",")
    return [c for c in (clean(i) for i in items) if c]


def _pick(slot, values):
    """One value per slot when a listing mentions several: the highest-priority one."""
    for v in SIGHT_PRIORITY.get(slot, ()):
        if v in values:
            return v
    return sorted(values)[0]


_EXPLICIT_SHARED = {"shared", "sharing", "sic", "coach"}
_BOARD_ORDER = ["RO", "BB", "HB", "FB", "AI"]


def _settle(slot, got):
    """One value per slot from everything a listing says about it.
    Returns (value, contradiction?). A listing that contradicts itself is never guessed at:
    the slot becomes unknown and a person looks at it.
    `got` maps each value found to the phrases that stated it."""
    vals = set(got)
    if len(vals) == 1:
        return next(iter(vals)), False
    if slot in ("transfers", "meal", "guide") and "none" in vals:
        return None, True                        # "ticket only" and "hotel pickup" in one listing
    if slot == "time":
        return None, True
    if slot == "transfers":                       # "hotel pickup" says nothing about shared or private
        explicit = any(w in _EXPLICIT_SHARED for ph in got.get("shared", ()) for w in ph.split())
        return (None, True) if explicit else ("private", False)
    if slot == "meal":
        return "+".join(sorted(vals)), False      # lunch and dinner is its own promise
    return _pick(slot, vals), False


def _board(values):
    vals = set(values)
    if len(vals) == 1:
        return next(iter(vals)), False
    if "RO" in vals:
        return None, True                         # "room only" and a meal plan in one listing
    return max(vals, key=_BOARD_ORDER.index), False


def _join(values, weak=()):
    """Hotel slots keep every stated value ('king+twin' is a real, different promise).
    Weak values ('double' often means occupancy) give way to specific ones."""
    strong = set(values) - set(weak)
    return "+".join(sorted(strong or values))


def _offer(listing):
    hours, understood = parse_cancel(listing.get("cancel_text"))
    if listing.get("free_cancel_hours") is not None or listing.get("refundable") is False:
        hours, understood = listing.get("free_cancel_hours"), True
    return {"price_usd": to_usd(listing.get("price", 0), listing.get("currency")),
            "cancel_h": hours, "pay_later": bool(listing.get("pay_later")) and hours is not None,
            "available": bool(listing.get("available", True)), "terms_understood": understood}


def _sightseeing(listing, lex):
    t_rest, hits, fixes = lex.match(clean(listing.get("title", "")), "sightseeing")
    o_rest, o_hits, o_fixes = lex.match(clean(listing.get("option", "")), "sightseeing")
    t_rest, nums = _numbers(t_rest)
    o_rest, o_nums = _numbers(o_rest)
    nums.update(o_nums)
    found, ev = {}, {}
    for slot, value, phrase in hits + o_hits:
        found.setdefault(slot, {}).setdefault(value, []).append(phrase)
        ev.setdefault(slot, (phrase, "title"))
    items = inclusion_items(listing)
    unexplained = []
    for item in items or ():
        _, ihits, _ = lex.match(item, "sightseeing")
        if ihits:
            for slot, value, phrase in ihits:
                found.setdefault(slot, {}).setdefault(value, []).append(phrase)
                ev.setdefault(slot, (phrase, "inclusions"))
        elif item not in NEUTRAL_ITEMS:
            unexplained.append(item)           # an inclusion nobody has explained yet
    v, unknown, conflict = {}, [], []
    for slot in ("transfers", "meal", "guide", "access", "time"):
        if slot in found:
            v[slot], clash = _settle(slot, found[slot])
            if clash:
                unknown.append(slot)
                conflict.append(slot)
                ev[slot] = (" / ".join(ph for phs in found[slot].values() for ph in phs), "conflict")
        elif slot not in SIGHT_INCLUSION_SLOTS:
            v[slot] = SIGHT_DEFAULT[slot]
            ev[slot] = ("", "default")
        else:
            # Absence can only be concluded from a complete, fully understood inclusion
            # list. The variant tier decides that once it knows which words are explained.
            v[slot] = None
            unknown.append(slot)
    v["level"] = nums.get("level", ())
    v["day"] = nums.get("day", 1)
    v["duration"] = nums.get("hours")
    for k, n in (("level", "level"), ("day", "day"), ("duration", "hours")):
        if n in nums:
            ev[k] = (str(v[k]), "title")
    p_seq = [t for t in t_rest.split() if t not in STOP and t != "|" and not t.isdigit()]
    title_words = clean(listing.get("title", "")).split()
    combo = "combo" in title_words or "+" in title_words     # a bundle of two attractions
    return {"p_seq": p_seq, "t_rest": t_rest, "o_rest": o_rest, "i_rest": " | ".join(unexplained),
            "has_list": items is not None, "v": v, "unknown": unknown, "conflict": conflict, "ev": ev,
            "fixes": list(fixes + o_fixes), "combo": combo}


def _hotel(listing, lex):
    o_rest, hits, fixes = lex.match(clean(listing.get("option", "")), "hotel")
    found, ev = {}, {}
    for slot, value, phrase in hits:
        if slot != "rate_plan":
            found.setdefault(slot, set()).add(value)
            ev.setdefault(slot, (phrase, "room name"))
    field = clean(str((listing.get("attrs") or {}).get("meal") or ""))
    board = BOARD_FIELD.get(field) or BOARD_FIELD.get(field.replace(" ", "_"))
    if board:
        found.setdefault("board", set()).add(board)
        ev["board"] = (field, "meal field")
    elif field:                                # a meal field written as prose
        f_rest, f_hits, _ = lex.match(field, "hotel")
        for slot, value, phrase in f_hits:
            if slot == "board":
                found.setdefault("board", set()).add(value)
                ev["board"] = (phrase, "meal field")
        o_rest = (o_rest + " | " + f_rest).strip()          # what the field said that nobody understood
    v, unknown, conflict = {}, [], []
    leftover = set(o_rest.split())
    for slot in ("room_class", "bed", "view", "board"):
        if slot == "board" and slot in found:
            v[slot], clash = _board(found[slot])
            if clash:
                unknown.append(slot)
                conflict.append(slot)
                ev[slot] = (" / ".join(sorted(found[slot])), "conflict")
        elif slot in found:
            v[slot] = _join(found[slot], weak=("double", "single") if slot == "bed" else ())
        elif slot in HOTEL_DEFAULT and not (slot == "view" and leftover & {"view", "facing"}):
            v[slot] = HOTEL_DEFAULT[slot]
            ev[slot] = ("", "default")
        else:
            v[slot] = None                     # e.g. a view is mentioned but not understood
            unknown.append(slot)
    v["extra"] = tuple(sorted(found.get("extra", ())))
    p_seq = [t for t in (HOTEL_ABBR.get(w, w) for w in clean(listing.get("title", "")).split())
             if t not in HOTEL_NAME_STOP]
    return {"p_seq": p_seq, "t_rest": "", "o_rest": o_rest, "i_rest": "", "has_list": False,
            "v": v, "unknown": unknown, "conflict": conflict, "ev": ev, "fixes": list(fixes), "combo": False}


def extract(listing, lex):
    """Build the PVO signature of one listing."""
    vertical = listing["vertical"]
    sig = _sightseeing(listing, lex) if vertical == "sightseeing" else _hotel(listing, lex)
    if lex.conventions and sig["unknown"]:
        # A supplier convention speaks only for true silence: the slot is not stated, not
        # contradicted, and no unexplained words are left that might be about it.
        stop = stop_words(vertical)
        silent = not residual_runs(sig["o_rest"] + " | " + sig["i_rest"], stop)
        for slot in list(sig["unknown"]):
            value = lex.conventions.get((vertical, listing["supplier"], slot))
            if value is not None and silent and slot not in sig["conflict"]:
                sig["v"][slot] = value
                sig["unknown"].remove(slot)
                sig["ev"][slot] = (f"supplier {listing['supplier']} says nothing", "convention")
    sig["o"] = _offer(listing)
    sig["version"] = EXTRACTOR_VERSION
    return sig


def residual_runs(text, stop):
    """Split leftover text into runs of words nobody has explained. '|' marks a removed
    phrase. Stop words and numbers are trimmed from both ends of a run."""
    runs = []
    for part in text.split("|"):
        toks = part.split()
        while toks and (toks[0] in stop or toks[0].isdigit() or len(toks[0]) < 2):
            toks.pop(0)
        while toks and (toks[-1] in stop or toks[-1].isdigit() or len(toks[-1]) < 2):
            toks.pop()
        if toks:
            runs.append(" ".join(toks))
    return runs


def stop_words(vertical):
    return STOP if vertical == "sightseeing" else HOTEL_STOP


def variant_words(listings, sigs, lex):
    """Words that suppliers use in option position anywhere in the catalogue.

    An unmatched word in a product title is usually naming ('Observation Deck'). It is
    treated as a possible variant only if suppliers use that word to tell options apart
    somewhere: in an option name or an inclusion list of at least two products.
    """
    seen = {}
    for l, s in zip(listings, sigs):
        if l["vertical"] != "sightseeing":
            continue
        for run in residual_runs(s["o_rest"] + " | " + s["i_rest"], STOP):
            for w in run.split():
                if w not in STOP and len(w) > 1 and not w.isdigit():
                    seen.setdefault(w, set()).add((l["supplier"], l["product_code"]))
    named = {w for ph in lex.global_terms("sightseeing", "distinct") for w in ph.split()}
    return frozenset(w for w, where in seen.items() if len(where) >= 2) | named
