#!/usr/bin/env python3
"""Real hotels and attractions: the product tier outside the simulator (docs/RESULTS.md, section 11).

    python scripts/real_places.py            evaluate the stored snapshot -> results/real_places.json (about a minute)
    python scripts/real_places.py fetch      download a new snapshot into data/open/ (network; 20 minutes or more)

Two independent open sources describe the same places: OpenStreetMap and Wikidata. Many
OpenStreetMap objects carry a `wikidata` tag that names their Wikidata item. That tag is the
ground truth here; the matcher never gets it. The two sources stand in for two suppliers, and
every record goes through the same pipeline as a supplier listing, with the models as shipped.

What this can and cannot show
  * It tests "is it the same hotel or attraction?" on real names and real coordinates.
  * It cannot test rooms, tour options or offers: neither source has them.
  * The tag is an imperfect truth. Wikidata often holds a second item for the same place (the
    building, the brand, a duplicate entry) and the tag names only one of them, so precision
    measured against the tag is a lower bound. Every disagreement is listed in the results file.
  * Only OpenStreetMap objects that carry the tag take part: the better-known places.
"""
import argparse
import gzip
import json
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OPEN = ROOT / "data" / "open"
OUT = ROOT / "results" / "real_places.json"

# The fourteen cities of the simulator, with the same split: fitted on ten, reported on four.
CITIES = {"Dubai": (25.2048, 55.2708), "Singapore": (1.3521, 103.8198), "Paris": (48.8566, 2.3522),
          "Bangkok": (13.7563, 100.5018), "London": (51.5074, -0.1278), "Rome": (41.9028, 12.4964),
          "Barcelona": (41.3851, 2.1734), "Istanbul": (41.0082, 28.9784), "Amsterdam": (52.3676, 4.9041),
          "New York": (40.7128, -74.006), "Tokyo": (35.6762, 139.6503), "Hong Kong": (22.3193, 114.1694),
          "Kuala Lumpur": (3.139, 101.6869), "Phuket": (7.8804, 98.3923)}
TEST = ["Dubai", "Singapore", "Paris", "Bangkok"]
TRAIN = [c for c in CITIES if c not in TEST]
HALF_SIDE_DEG = 0.09                      # about 10 km north and south of the centre, and the same east and west

OSM_KINDS = {"hotel": ("hotel", "hostel", "guest_house", "motel", "apartment"),
             "sightseeing": ("attraction", "museum", "gallery", "viewpoint", "zoo", "aquarium", "theme_park")}
# Wikidata classes whose members (through "instance of" and "subclass of") join the Wikidata
# side even when no OpenStreetMap object points at them. The word is checked against the
# English label of the class before the class is used. "Monument" is left out on purpose: in
# Paris alone it holds more than six thousand statues, plaques and graves.
WD_CLASSES = {"hotel": {"Q27686": "hotel"},
              "sightseeing": {"Q33506": "museum", "Q570116": "tourist attraction", "Q194195": "amusement park",
                              "Q43501": "zoo", "Q2281788": "aquarium", "Q1007870": "art gallery",
                              "Q16560": "palace", "Q23413": "castle"}}
UA = "SameSame-benchmark/1.0 (product-matching evaluation on open data; one snapshot)"
OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter",
            "https://maps.mail.ru/osm/tools/overpass/api/interpreter", "https://overpass.kumi.systems/api/interpreter")
WDQS = "https://query.wikidata.org/sparql"
CACHE = ROOT / ".cache" / "real_places"          # raw answers, so that an interrupted download resumes


def say(text):
    print(text, flush=True)


def bbox(city):
    lat, lon = CITIES[city]
    dlon = HALF_SIDE_DEG / math.cos(math.radians(lat))
    return round(lat - HALF_SIDE_DEG, 5), round(lon - dlon, 5), round(lat + HALF_SIDE_DEG, 5), round(lon + dlon, 5)


# ---- download ------------------------------------------------------------------------------
def _request(url, data=None, accept="application/json", timeout=200, tries=6):
    body = urllib.parse.urlencode(data).encode() if data else None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, data=body, headers={"User-Agent": UA, "Accept": accept})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ConnectionError) as exc:
            if attempt == tries - 1:
                raise
            wait = 15 * (attempt + 1)
            say(f"   retry in {wait} s: {url.split('/')[2]}: {str(exc)[:90]}")
            time.sleep(wait)


def _cached(name, make):
    path = CACHE / f"{name}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    rows = make()
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return rows


def _overpass(query, what):
    """One Overpass query. The public servers are often busy, so go round them a few times."""
    for attempt in range(20):
        endpoint = OVERPASS[attempt % len(OVERPASS)]
        try:
            req = urllib.request.Request(endpoint, data=urllib.parse.urlencode({"data": query}).encode(),
                                         headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=120) as r:
                body = r.read()
            data = json.loads(body)
            if "elements" in data and not data.get("remark"):       # a remark reports a query that ran out of time
                return data["elements"]
            problem = str(data.get("remark"))[:80]
        except json.JSONDecodeError:
            problem = "not JSON: " + body[:80].decode("utf-8", "replace").replace("\n", " ")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            problem = str(exc)[:80]
        say(f"   {what}: {endpoint.split('/')[2]}: {problem}")
        time.sleep(5 + 10 * (attempt // len(OVERPASS)))
    raise RuntimeError(f"OpenStreetMap download failed for {what}")


def fetch_osm(city):
    s, w, n, e = bbox(city)
    rows = []
    for vertical, kinds in OSM_KINDS.items():
        elements = _overpass(f'[out:json][timeout:60][maxsize:67108864];'
                             f'nwr["wikidata"]["tourism"~"^({"|".join(kinds)})$"]({s},{w},{n},{e});out center tags;',
                             f"{city} {vertical}")
        for el in elements:
            t = el.get("tags", {})
            centre = el if "lat" in el else el.get("center") or {}
            qid = (t.get("wikidata") or "").split(";")[0].strip()
            if not re.fullmatch(r"Q\d+", qid) or not (t.get("name") or t.get("name:en")) or "lat" not in centre:
                continue
            rows.append({"id": f"{el['type']}/{el['id']}", "vertical": vertical, "city": city,
                         "name": t.get("name"), "name_en": t.get("name:en"), "kind": t["tourism"],
                         "lat": round(centre["lat"], 6), "lon": round(centre["lon"], 6), "wikidata": qid,
                         "stars": t.get("stars"), "street": t.get("addr:street"), "housenumber": t.get("addr:housenumber")})
    say(f"   OpenStreetMap {city}: {len(rows)} tagged objects")
    return rows


def _wd_rows(query):
    out = {}
    got = _request(WDQS, {"query": query, "format": "json"}, accept="application/sparql-results+json", timeout=90)
    for b in got["results"]["bindings"]:
        qid = b["item"]["value"].rsplit("/", 1)[1]
        if qid in out or not re.fullmatch(r"Q\d+", qid):
            continue
        lat = lon = None
        m = re.match(r"Point\(([-\d.eE]+) ([-\d.eE]+)\)", b.get("coord", {}).get("value", ""))
        if m:
            lon, lat = round(float(m.group(1)), 6), round(float(m.group(2)), 6)
        out[qid] = {"id": qid, "label_en": b.get("label", {}).get("value"), "lat": lat, "lon": lon,
                    "address": b.get("addr", {}).get("value")}
    return list(out.values())


WD_FIELDS = """OPTIONAL { ?item rdfs:label ?label . FILTER(LANG(?label) = "en") }
  OPTIONAL { ?item wdt:P6375 ?addr }"""


def fetch_wd_class(job):
    city, qid = job
    s, w, n, e = bbox(city)
    rows = _cached(f"wd_{city.replace(' ', '_')}_{qid}", lambda: _wd_rows(f"""SELECT ?item ?label ?coord ?addr WHERE {{
  SERVICE wikibase:box {{ ?item wdt:P625 ?coord . bd:serviceParam wikibase:cornerSouthWest "Point({w} {s})"^^geo:wktLiteral ;
                                                                wikibase:cornerNorthEast "Point({e} {n})"^^geo:wktLiteral . }}
  ?item wdt:P31/wdt:P279* wd:{qid} .
  {WD_FIELDS} }}"""))
    say(f"   Wikidata {city} {qid}: {len(rows)} items")
    return city, qid, rows


def fetch_wd_items(ids):
    rows = []
    ids = sorted(ids)
    for k in range(0, len(ids), 150):
        values = " ".join(f"wd:{q}" for q in ids[k:k + 150])
        rows += _wd_rows(f"""SELECT ?item ?label ?coord ?addr WHERE {{
  VALUES ?item {{ {values} }}
  OPTIONAL {{ ?item wdt:P625 ?coord }}
  {WD_FIELDS} }}""")
    return rows


def fetch_redirects(ids):
    """Ids of Wikidata items that were merged into another item -> the id that replaced them."""
    out, ids = {}, sorted(ids)
    for k in range(0, len(ids), 200):
        values = " ".join(f"wd:{q}" for q in ids[k:k + 200])
        got = _request(WDQS, {"query": f"SELECT ?item ?target WHERE {{ VALUES ?item {{ {values} }} ?item owl:sameAs ?target }}",
                              "format": "json"}, accept="application/sparql-results+json", timeout=90)
        for b in got["results"]["bindings"]:
            out[b["item"]["value"].rsplit("/", 1)[1]] = b["target"]["value"].rsplit("/", 1)[1]
    return out


def fetch():
    ids = "|".join(q for cl in WD_CLASSES.values() for q in cl)
    labels = _request(f"https://www.wikidata.org/w/api.php?action=wbgetentities&ids={ids}&props=labels&languages=en&format=json")
    for classes in WD_CLASSES.values():
        for qid, word in classes.items():
            label = labels["entities"][qid]["labels"]["en"]["value"]
            if word not in label.lower():
                sys.exit(f"Wikidata class {qid} is '{label}', expected '{word}': fix WD_CLASSES")
    say("Wikidata classes checked: " + ", ".join(f"{q} {labels['entities'][q]['labels']['en']['value']}"
                                                for cl in WD_CLASSES.values() for q in cl))
    vertical_of = {q: v for v, cl in WD_CLASSES.items() for q in cl}
    with ThreadPoolExecutor(2) as pool:               # Wikidata in the background, two queries at a time
        by_class = pool.map(fetch_wd_class, [(c, q) for c in CITIES for q in vertical_of])
        osm = [r for c in CITIES for r in _cached(f"osm_{c.replace(' ', '_')}", lambda c=c: fetch_osm(c))]
        wd = {}
        for city, qid, rows in by_class:
            for r in rows:
                wd.setdefault((vertical_of[qid], city, r["id"]), {**r, "vertical": vertical_of[qid], "city": city,
                                                                 "in_class": True})
    # A tag can name an item that Wikidata has merged into another one since the tag was written.
    # The old id then redirects to the new one; the truth is the item the tag leads to today.
    redirects = _cached("wd_redirects", lambda: fetch_redirects({r["wikidata"] for r in osm}))
    for r in osm:
        r["wikidata_tag"] = r["wikidata"]
        r["wikidata"] = redirects.get(r["wikidata_tag"], r["wikidata_tag"])
    say(f"   Wikidata: {sum(r['wikidata'] != r['wikidata_tag'] for r in osm)} tags followed through a redirect")
    for city in CITIES:
        for vertical in WD_CLASSES:
            linked = {r["wikidata"] for r in osm if r["city"] == city and r["vertical"] == vertical}
            rows = _cached(f"wdtagged_{city.replace(' ', '_')}_{vertical}", lambda ids=linked: fetch_wd_items(ids))
            for r in rows:                             # kept to name the tagged item in the error list; never matched
                wd.setdefault((vertical, city, r["id"]), {**r, "vertical": vertical, "city": city, "in_class": False})
        say(f"   Wikidata {city}: items that OpenStreetMap objects point at")
    wd = list(wd.values())
    OPEN.mkdir(parents=True, exist_ok=True)
    for name, rows in (("osm", osm), ("wikidata", wd)):
        rows.sort(key=lambda r: (r["vertical"], r["city"], r["id"]))
        with gzip.GzipFile(OPEN / f"{name}.jsonl.gz", "wb", mtime=0) as fh:        # no timestamp inside: same rows, same bytes
            fh.write("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows).encode("utf-8"))
    source = {"fetched_at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
              "area": f"a square of {2 * HALF_SIDE_DEG:.2f} degrees of latitude (about 20 km) around each city centre",
              "boxes_south_west_north_east": {c: bbox(c) for c in CITIES},
              "openstreetmap": {"server": "Overpass API (public servers)", "objects": len(osm),
                                "selection": "tourism = " + ", ".join(k for ks in OSM_KINDS.values() for k in ks)
                                             + "; with a name and a wikidata tag",
                                "truth": "wikidata_tag is the tag as written; wikidata is the item it leads to today "
                                         f"({sum(r['wikidata'] != r['wikidata_tag'] for r in osm)} tags name an item that "
                                         "Wikidata has merged into another one and are followed through the redirect)"},
              "wikidata": {"server": "Wikidata Query Service", "items": len(wd),
                           "selection": "in_class = true: instance of (or of a subclass of) the classes below, inside "
                                        "the box; these are the Wikidata side of the test. in_class = false: other "
                                        "items that an OpenStreetMap object above points at; the matcher never gets "
                                        "them, they only name the tagged item in the list of wrong merges",
                           "classes": {v: {q: labels["entities"][q]["labels"]["en"]["value"] for q in cl}
                                       for v, cl in WD_CLASSES.items()}}}
    (OPEN / "SOURCE.json").write_text(json.dumps(source, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    say(f"wrote {len(osm)} OpenStreetMap objects and {len(wd)} Wikidata items to {OPEN}")


# ---- evaluate ------------------------------------------------------------------------------
VERTICALS = ("hotel", "sightseeing")
SOURCES = {"osm": {"confirmed": 0, "failed": 0}, "wikidata": {"confirmed": 0, "failed": 0}}     # no booking history
# Everything the matcher gets about a place. The `wikidata` tag is not among these fields.
LISTING_FIELDS = {"supplier", "vertical", "city", "product_code", "option_code", "title", "option", "description", "attrs",
                  "lat", "lon", "price", "currency", "available", "category", "star", "address"}


def read_rows(name):
    with gzip.open(OPEN / f"{name}.jsonl.gz", "rt", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh]


def snapshot():
    """Both sources as canonical listings, and the truth kept apart from them.

    Returns (listings, truth, left_out). `truth` maps (source, product_code) to a Wikidata id.
    A listing never holds the `wikidata` tag: the matcher gets a name, a position and, where
    the source has them, a category, a star rating and an address. Nothing is removed because
    of the truth; a record is left out only when its own name has no Latin letters or digits.
    """
    from samesame.adapters import validate
    from samesame.text import clean
    left_out = Counter()
    listings, truth = [], {}

    def add(source, r, title, **more):
        code = f"{r['vertical']}:{r['id']}"
        row = {"supplier": source, "vertical": r["vertical"], "city": r["city"], "product_code": code, "option_code": code,
               "title": title, "option": "", "description": "", "attrs": {}, "lat": r.get("lat"), "lon": r.get("lon"),
               "price": 1.0, "currency": "USD", "available": True, **more}       # the adapter rule: no price, no listing
        problem = validate(row)
        if problem:
            raise ValueError(f"{source} {r['id']}: {problem}")
        if set(row) != LISTING_FIELDS:
            raise ValueError(f"{source} {r['id']}: unexpected fields {sorted(set(row) ^ LISTING_FIELDS)}")
        listings.append(row)
        return (source, code)
    for r in read_rows("osm"):
        title = r.get("name_en") or r.get("name") or ""
        if not clean(title):
            left_out[f"openstreetmap_{r['vertical']}_name_without_latin_letters"] += 1
            continue
        m = re.match(r"\d(\.\d)?", str(r.get("stars") or ""))
        key = add("osm", r, title, category=r["kind"], star=float(m.group()) if m else None,
                  address=" ".join(x for x in (r.get("housenumber"), r.get("street")) if x) or None)
        truth[key] = r["wikidata"]
    for r in read_rows("wikidata"):
        if not r["in_class"]:
            continue
        if not clean(r.get("label_en") or ""):
            left_out[f"wikidata_{r['vertical']}_without_english_label"] += 1
            continue
        truth[add("wikidata", r, r["label_en"], category=None, star=None, address=r.get("address"))] = r["id"]
    return listings, truth, dict(sorted(left_out.items()))


def key_of(l):
    return (l["supplier"], l["product_code"])


class Scorer:
    """Counts pairs made of one OpenStreetMap and one Wikidata record against the tag."""

    def __init__(self, listings, truth):
        self.truth = truth
        self.where = {key_of(l): (l["vertical"], l["city"]) for l in listings}      # only these records are counted

    def true_pair(self, a, b):
        return a[0] != b[0] and self.truth[a] == self.truth[b]

    def score(self, groups, vertical, city=None):
        from samesame.evaluate import pairwise
        inside = lambda k: self.where[k][0] == vertical and city in (None, self.where[k][1])      # noqa: E731
        m = pairwise([g for g in groups if inside(g[0])], self.truth.get, supplier_of=lambda k: k[0],
                     universe=[k for k in self.where if inside(k)])
        return {"true_pairs": m["true_pairs"], "merged_pairs": m["predicted_pairs"], "correct": m["correct_pairs"],
                "wrong": m["false_merge_pairs"], "precision": m["precision"], "recall": m["recall"], "f1": m["f1"]}


def describe(listings, sc, vertical):
    """What one vertical of one split holds."""
    from samesame.text import clean
    rows = [l for l in listings if l["vertical"] == vertical]
    title = {key_of(l): clean(l["title"]) for l in rows}
    by_item = defaultdict(lambda: ([], []))
    for k in title:
        by_item[(sc.where[k][1], sc.truth[k])][k[0] == "wikidata"].append(k)
    pairs = [(a, b) for osm, wds in by_item.values() for a in osm for b in wds]
    return {"openstreetmap_records": sum(k[0] == "osm" for k in title),
            "wikidata_records": sum(k[0] == "wikidata" for k in title),
            "true_pairs": len(pairs),
            "true_pairs_with_identical_name": sum(title[a] == title[b] for a, b in pairs),
            "openstreetmap_records_without_partner": sum(len(osm) for osm, wds in by_item.values() if not wds),
            "wikidata_records_without_partner": sum(len(wds) for osm, wds in by_item.values() if not osm)}


def tag_against_plain_evidence(listings, sc, vertical, metres=50):
    """Pairs of one OpenStreetMap and one Wikidata record with the identical cleaned name, at most
    `metres` apart: how many there are, and for how many the tag says 'different places'."""
    from samesame.text import clean, haversine_km
    by = defaultdict(lambda: ([], []))
    for l in listings:
        if l["vertical"] == vertical and None not in (l["lat"], l["lon"]):
            by[(l["city"], clean(l["title"]))][l["supplier"] == "wikidata"].append(l)
    pairs = [(a, b) for osm, wds in by.values() for a in osm for b in wds
             if haversine_km(a["lat"], a["lon"], b["lat"], b["lon"]) * 1000 <= metres]
    return {"pairs": len(pairs), "tag_says_different": sum(not sc.true_pair(key_of(a), key_of(b)) for a, b in pairs),
            "within_metres": metres}


def identical_name_groups(listings):
    from samesame.text import clean
    by = defaultdict(list)
    for l in listings:
        by[(l["vertical"], l["city"], clean(l["title"]))].append(key_of(l))
    return list(by.values())


FUZZY_KM, FUZZY_THRESHOLDS = (0.1, 0.25, 0.5, 1.0), (70, 75, 80, 85, 90, 95, 100)


def fuzzy_stages(listings):
    """The fuzzy name + distance rule of the benchmark's baseline, scored once per distance."""
    from samesame import baseline
    from samesame.lexicon import Lexicon
    from samesame.signature import extract
    lex = Lexicon()
    sigs = [extract(l, lex) for l in listings]
    return {km: baseline.product_pairs(listings, sigs, max_km=km) for km in FUZZY_KM}


def fuzzy_groups(stage, threshold):
    from samesame import baseline
    return [[r["key"] for r in recs] for prods in baseline.products_at(stage, threshold).values() for recs in prods]


def engine_run(listings, models, sc):
    """The unmodified engine on these listings: per-vertical and per-city results, and the engine."""
    from samesame.engine import Engine
    E = Engine(listings, SOURCES, models).build()
    groups = [[r["key"] for r in p["recs"]] for p in E.products.values()]
    out, by_city = {}, {}
    for v in VERTICALS:
        res = sc.score(groups, v)
        asked = [(tuple(r["a"]), tuple(r["b"])) for r in E.reviews.values() if r["kind"] == "product" and r["vertical"] == v]
        res["sent_to_a_person"] = len(asked)
        res["true_pairs_sent_to_a_person"] = sum(sc.true_pair(a, b) for a, b in asked)
        compared = 0
        for (gv, _), g in E.groups.items():
            if gv == v:
                keys = [r["key"] for r in g["recs"]]
                compared += sum(sc.true_pair(keys[i], keys[j]) for i, j in g["pairs"])
        res["true_pairs_compared"] = compared
        res["merge_from_score"], res["ask_from_score"] = float(models[v].t_high), float(models[v].t_low)
        out[v] = res
        by_city[v] = {c: sc.score(groups, v, c) for c in sorted({w[1] for w in sc.where.values()})}
    return out, by_city, E


def wrong_merges(E, sc, vertical, labels):
    """Every pair the engine merged against the tag, with what a reader needs to judge it."""
    from samesame.text import clean, haversine_km
    rows = []
    for p in E.products.values():
        if p["vertical"] != vertical:
            continue
        for a in (r for r in p["recs"] if r["key"][0] == "osm"):
            for b in (r for r in p["recs"] if r["key"][0] == "wikidata"):
                if not sc.true_pair(a["key"], b["key"]):
                    geo = None not in (a["lat"], a["lon"], b["lat"], b["lon"])
                    rows.append({"city": p["city"], "openstreetmap": a["title"], "merged_with": b["title"],
                                 "tagged_as": labels.get(sc.truth[a["key"]]),
                                 "metres_apart": round(haversine_km(a["lat"], a["lon"], b["lat"], b["lon"]) * 1000) if geo else None,
                                 "identical_name": clean(a["title"]) == clean(b["title"]),
                                 "ids": [a["key"][1].split(":", 1)[1], b["key"][1].split(":", 1)[1], sc.truth[a["key"]]]})
    return sorted(rows, key=lambda r: (r["city"], r["openstreetmap"], r["merged_with"]))


def missed_pairs(E, sc, vertical):
    """True pairs the engine neither merged nor sent to a person, with the score if they were compared."""
    from samesame.text import haversine_km
    asked = {frozenset((tuple(r["a"]), tuple(r["b"]))) for r in E.reviews.values() if r["kind"] == "product"}
    rows = []
    for (gv, city), g in sorted(E.groups.items()):
        if gv != vertical:
            continue
        recs, labels = g["recs"], g["labels"]
        score = {(int(i), int(j)): float(p) for (i, j), p in zip(g["pairs"], g["p"])}
        by_item = defaultdict(lambda: ([], []))
        for k, r in enumerate(recs):
            by_item[sc.truth[r["key"]]][r["key"][0] == "wikidata"].append(k)
        for osm, wds in by_item.values():
            for i in osm:
                for j in wds:
                    a, b = recs[i], recs[j]
                    if labels[i] == labels[j] or frozenset((a["key"], b["key"])) in asked:
                        continue
                    geo = None not in (a["lat"], a["lon"], b["lat"], b["lon"])
                    sc_ij = score.get((min(i, j), max(i, j)))
                    rows.append({"city": city, "openstreetmap": a["title"], "wikidata": b["title"],
                                 "metres_apart": round(haversine_km(a["lat"], a["lon"], b["lat"], b["lon"]) * 1000) if geo else None,
                                 "score": None if sc_ij is None else round(sc_ij, 4)})
    return sorted(rows, key=lambda r: (r["city"], r["openstreetmap"], r["wikidata"]))


def tidy(x, places=6):
    """Plain JSON values: numpy numbers become Python numbers, floats are rounded."""
    if isinstance(x, dict):
        return {k: tidy(v, places) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [tidy(v, places) for v in x]
    if x is None or isinstance(x, (bool, str, int)):
        return x
    if hasattr(x, "item"):
        x = x.item()
    return round(x, places) if isinstance(x, float) else x


def evaluate(fit=True):
    """Everything in results/real_places.json. With fit=False only the parts that need no
    scikit-learn are computed: the data description, the identical-name rule and the shipped models."""
    from samesame import ptier
    t0 = time.time()
    L, truth, left_out = snapshot()
    split = {"fit": [l for l in L if l["city"] in TRAIN], "report": [l for l in L if l["city"] in TEST]}
    on = {name: Scorer(rows, truth) for name, rows in split.items()}
    sc = on["report"]
    out = {"protocol": "Two open sources stand in for two suppliers. Truth is the wikidata tag on the OpenStreetMap "
                       "object; the matcher never gets it. Only pairs of one OpenStreetMap and one Wikidata record are "
                       "counted. Everything that is fitted or tuned uses the ten training cities of the simulator; "
                       "every number under 'report' comes from its four held-out cities.",
           "snapshot": json.loads((OPEN / "SOURCE.json").read_text(encoding="utf-8")),
           "cities": {"fit": TRAIN, "report": TEST}, "left_out": left_out,
           "data": {v: {name: describe(rows, on[name], v) for name, rows in split.items()} for v in VERTICALS},
           "identical_name_and_place": {v: {name: tag_against_plain_evidence(rows, on[name], v) for name, rows in split.items()}
                                        for v in VERTICALS},
           "report": {v: {} for v in VERTICALS}}
    say(f"snapshot: {len(L)} records ({len(split['fit'])} in the training cities, {len(split['report'])} in the held-out cities)")

    exact = identical_name_groups(split["report"])
    for v in VERTICALS:
        out["report"][v]["identical_name"] = sc.score(exact, v)

    say("held-out cities: the shipped models, fitted on simulated feeds only")
    shipped = {v: ptier.load_model(ROOT / "models", v) for v in VERTICALS}
    res, by_city, E = engine_run(split["report"], shipped, sc)
    labels = {r["id"]: r.get("label_en") for r in read_rows("wikidata")}      # also items the matcher never gets
    out["by_city"] = by_city
    out["wrong_merges"], out["missed"] = {}, {}
    for v in VERTICALS:
        out["report"][v]["samesame_as_shipped"] = res[v]
        out["data"][v]["report"]["true_pairs_compared"] = res[v].pop("true_pairs_compared")
        out["wrong_merges"][v] = wrong_merges(E, sc, v, labels)
        rows = missed_pairs(E, sc, v)
        out["missed"][v] = {"pairs": len(rows), "never_compared": sum(r["score"] is None for r in rows), "list": rows}
    if not fit:
        return tidy(out)

    say("training cities: tuning the fuzzy rule")
    stages = fuzzy_stages(split["fit"])
    best = {v: max((on["fit"].score(fuzzy_groups(stages[km], t), v)["f1"], t, km) for km in FUZZY_KM for t in FUZZY_THRESHOLDS)
            for v in VERTICALS}
    del stages
    stages = fuzzy_stages(split["report"])
    for v in VERTICALS:
        f1, t, km = best[v]
        out["report"][v]["fuzzy_name_and_distance"] = {**sc.score(fuzzy_groups(stages[km], t), v), "name_similarity_from": t,
                                                       "within_km": km, "f1_on_training_cities": f1}
    del stages

    say("training cities: fitting the pair models on the open data")
    sys.path.insert(0, str(ROOT / "scripts"))
    from train import labelled_pairs                       # prepares the data of the shipped models in the same way
    data = labelled_pairs(split["fit"], {"options": {f"{l['supplier']}|{l['option_code']}": [truth[key_of(l)]]
                                                     for l in split["fit"]}})
    fitted, out["refit_on_tag_labels"] = {}, {}
    for v in VERTICALS:
        d = data[v]
        fitted[v] = ptier.PairModel(0.01, 0.01).fit(d["X"], d["y"], d["g"])
        out["refit_on_tag_labels"][v] = {"compared_pairs": len(d["y"]), "matching_pairs": int(d["y"].sum()),
                                         "false_merge_budget": 0.01, "merges_automatically": bool(fitted[v].t_high <= 1.0)}
    del data

    say("held-out cities: the same pipeline with those models")
    res, _, _ = engine_run(split["report"], fitted, sc)
    for v in VERTICALS:
        res[v].pop("true_pairs_compared")
        out["refit_on_tag_labels"][v]["held_out"] = res[v]
    out["seconds"] = round(time.time() - t0, 1)
    return tidy(out)


def write(out):
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    say(f"wrote {OUT.relative_to(ROOT)} in {out['seconds']} s")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", nargs="?", default="evaluate", choices=("evaluate", "fetch"))
    a = ap.parse_args()
    if a.command == "fetch":
        fetch()
    else:
        write(evaluate())
