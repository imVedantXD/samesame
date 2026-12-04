"""Enrichment: one merged ("golden") record per product, and image de-duplication.

For each attribute the merged record keeps the best available value and remembers which
supplier it came from, so every field on a product card can be traced to its source.
"""
import re
from collections import Counter, defaultdict

import numpy as np

from .text import clean

ATTRS = ("name", "geo", "category", "star", "address", "description", "images")


def dhash(image, size=8):
    """64-bit difference hash of a PIL image. Copies of one photo that were resized or
    re-compressed by different suppliers land within a few bits of each other."""
    g = np.asarray(image.convert("L").resize((size + 1, size)), dtype=np.int16)
    bits = (g[:, 1:] > g[:, :-1]).flatten()
    return int("".join("1" if b else "0" for b in bits), 2)


def hamming(a, b):
    return bin(a ^ b).count("1")


def group_images(hashes, max_bits=6):
    """Group near-identical image hashes (ints or 16-digit hex strings). Returns one group
    number per hash; a hash joins the first earlier image within `max_bits` bits."""
    kept, out = [], []
    for h in hashes:
        v = int(h, 16) if isinstance(h, str) else h
        g = next((k for k, ref in enumerate(kept) if hamming(v, ref) <= max_bits), None)
        if g is None:
            kept.append(v)
            g = len(kept) - 1
        out.append(g)
    return out


def dedupe_images(hashes, max_bits=6):
    """Keep the first image of each group of near-identical ones."""
    seen, out = set(), []
    for h, g in zip(hashes, group_images(hashes, max_bits)):
        if g not in seen:
            seen.add(g)
            out.append(h)
    return out


def _filled(l):
    return {"name": bool(l.get("title")), "geo": l.get("lat") is not None,
            "category": bool(l.get("category")), "star": l.get("star") is not None,
            "address": bool(l.get("address")), "description": bool(l.get("description")),
            "images": len(l.get("images") or ()) >= 3}


def display_name(listings):
    """The name on the card: the spelling most suppliers agree on once case and punctuation
    are set aside (shortest on a tie), shown in mixed case. Returns (name, source supplier)."""
    spellings = defaultdict(list)
    for l in listings:
        if l.get("title"):
            spellings[clean(l["title"])].append(l)
    if not spellings:
        return "", None
    best = max(spellings, key=lambda k: (len(spellings[k]), -len(k), k))
    mixed = [l for l in spellings[best] if not l["title"].isupper() and not l["title"].islower()]
    pick = min(mixed or spellings[best], key=lambda l: (len(l["title"]), l["supplier"]))
    name = " ".join(pick["title"].split())
    if not mixed:                                # only 'ATLANTIS THE PALM' was supplied
        name = re.sub(r"[A-Za-z]+", lambda m: m.group(0).capitalize(), name)
        name = re.sub(r"'S\b", "'s", name)
    return name, pick["supplier"]


def golden_record(listings, vertical):
    """Merge the listings of one product. Returns the record, with per-field sources."""
    attrs = [a for a in ATTRS if not (vertical == "sightseeing" and a in ("star", "address"))]
    src = {}
    name, src["name"] = display_name(listings)
    geo = [(l["lat"], l["lon"], l["supplier"]) for l in listings if l.get("lat") is not None]
    lat = float(np.median([g[0] for g in geo])) if geo else None
    lon = float(np.median([g[1] for g in geo])) if geo else None
    src["geo"] = sorted({g[2] for g in geo}) if geo else None

    def majority(field):
        vals = Counter(l[field] for l in listings if l.get(field) not in (None, ""))
        if not vals:
            return None
        best = vals.most_common(1)[0][0]
        src[field] = next(l["supplier"] for l in listings if l.get(field) == best)
        return best
    category, star, address = majority("category"), majority("star"), majority("address")
    desc = max((l for l in listings if l.get("description")),
               key=lambda l: len(l["description"]), default=None)
    src["description"] = desc["supplier"] if desc else None
    all_images = [h for l in listings for h in (l.get("images") or ())]
    images = dedupe_images(all_images)
    src["images"] = sorted({l["supplier"] for l in listings if l.get("images")})
    rec = {"name": name, "lat": lat, "lon": lon, "category": category, "star": star,
           "address": address, "description": desc["description"] if desc else "",
           "images": images, "sources": src,
           "suppliers": sorted({l["supplier"] for l in listings})}
    filled = {"name": bool(name), "geo": lat is not None, "category": bool(category),
              "star": star is not None, "address": bool(address), "description": bool(desc),
              "images": len(images) >= 3}
    per_supplier = {}
    for l in listings:
        f = _filled(l)
        cur = per_supplier.setdefault(l["supplier"], {a: False for a in attrs})
        for a in attrs:
            cur[a] = cur[a] or f[a]
    rec["fill_rate"] = sum(filled[a] for a in attrs) / len(attrs)
    rec["best_single_fill_rate"] = max(sum(v.values()) / len(attrs) for v in per_supplier.values())
    rec["images_before"], rec["images_after"] = len(all_images), len(images)
    return rec
