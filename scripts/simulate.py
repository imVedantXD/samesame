#!/usr/bin/env python3
"""Supplier-feed simulator with hidden ground truth.

Why it exists: TBO's supplier data is not public, so the prototype needs feeds that fail in
the same ways real ones do, plus the one thing real feeds never carry: the right answer.

What it produces, per split (train / test / demo):
    feeds/<supplier>_<vertical>.jsonl.gz   raw records, each supplier in its own shape
    feeds/manifest.json                    which adapter reads which file
    suppliers.json                         booking history (confirmed / failed) per supplier
    truth.json                             hidden answers; read only by benchmarks and tests

Six suppliers write in six house styles (structured, verbose, terse, descriptive, mixed) and
make the mistakes real feeds make: reordered and abbreviated names, typos, missing or swapped
coordinates, variant facts moved between title, option name and free text, thin listings with
no inclusion list, rate-plan words leaking into room names, and cancellation rules written
as prose. A stated share of the wording is deliberately absent from the shipped vocabulary
(`lt` below), so the system has to cope with phrases it has never seen.

Names of landmarks and hotel brands are public names used for realism. Everything else
(prices, suppliers, availability, photos) is synthetic. Nothing here is TBO data.
"""
import argparse
import gzip
import io
import json
import math
import random
import sys
import zlib
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from samesame.enrich import dhash          # noqa: E402
from samesame.text import FX_TO_USD        # noqa: E402

CITIES = {
    "Dubai": (25.2048, 55.2708, ["Deira", "Bur Dubai", "Jumeirah", "Marina", "Downtown", "Al Barsha", "Palm Jumeirah", "Business Bay", "Al Rigga", "Festival City"]),
    "Singapore": (1.3521, 103.8198, ["Orchard", "Marina Bay", "Sentosa", "Chinatown", "Bugis", "Clarke Quay", "Little India", "Novena", "Katong", "Harbourfront"]),
    "Paris": (48.8566, 2.3522, ["Montmartre", "Le Marais", "Opera", "Bastille", "Saint Germain", "La Defense", "Bercy", "Montparnasse", "Trocadero", "Pigalle"]),
    "Bangkok": (13.7563, 100.5018, ["Sukhumvit", "Silom", "Siam", "Riverside", "Pratunam", "Khao San", "Sathorn", "Chatuchak", "Thonglor", "Asok"]),
    "London": (51.5074, -0.1278, ["Westminster", "Kensington", "Soho", "Camden", "Greenwich", "Canary Wharf", "Paddington", "Mayfair", "Shoreditch", "Covent Garden"]),
    "Rome": (41.9028, 12.4964, ["Trastevere", "Termini", "Vaticano", "Monti", "Prati", "Testaccio", "Esquilino", "Navona", "Spagna", "Aventino"]),
    "Barcelona": (41.3851, 2.1734, ["Eixample", "Gracia", "Barceloneta", "Gothic Quarter", "Sants", "Poblenou", "Raval", "Montjuic", "Sarria", "Diagonal"]),
    "Istanbul": (41.0082, 28.9784, ["Sultanahmet", "Taksim", "Besiktas", "Kadikoy", "Galata", "Sisli", "Fatih", "Ortakoy", "Levent", "Karakoy"]),
    "Amsterdam": (52.3676, 4.9041, ["Jordaan", "De Pijp", "Centrum", "Zuid", "Oost", "Noord", "Westerpark", "Leidseplein", "Rembrandtplein", "Museumplein"]),
    "New York": (40.7128, -74.006, ["Midtown", "SoHo", "Chelsea", "Harlem", "Tribeca", "Brooklyn", "Times Square", "Upper East Side", "Financial District", "Queens"]),
    "Tokyo": (35.6762, 139.6503, ["Shinjuku", "Shibuya", "Ginza", "Asakusa", "Roppongi", "Ueno", "Akihabara", "Ikebukuro", "Odaiba", "Shinagawa"]),
    "Hong Kong": (22.3193, 114.1694, ["Central", "Tsim Sha Tsui", "Mong Kok", "Causeway Bay", "Wan Chai", "Kowloon", "Lantau", "Sheung Wan", "Admiralty", "Stanley"]),
    "Kuala Lumpur": (3.139, 101.6869, ["Bukit Bintang", "KLCC", "Chow Kit", "Bangsar", "Cheras", "Sentral", "Petaling", "Ampang", "Mont Kiara", "Brickfields"]),
    "Phuket": (7.8804, 98.3923, ["Patong", "Karon", "Kata", "Kamala", "Rawai", "Bang Tao", "Surin", "Chalong", "Mai Khao", "Nai Harn"]),
}
TEST = ["Dubai", "Singapore", "Paris", "Bangkok"]              # never seen in training
TRAIN = [c for c in CITIES if c not in TEST]
DEMO = ["Dubai", "Singapore"]

#  style: how the supplier writes   px: price level   fail: true booking-failure rate (hidden)
#  hist: past bookings on record    thin: share of listings with facts left out
#  lt: share of wording outside the shipped vocabulary   typo: share of names with a typo
SUPPLIERS = {
    "A": dict(style="tbo", ccy="USD", px=1.00, fail=0.015, hist=2600, thin=0.04, lt=0.03, typo=0.01, w=1.0),
    "B": dict(style="verbose", ccy="AED", px=0.98, fail=0.025, hist=1800, thin=0.06, lt=0.06, typo=0.03, w=0.9),
    "C": dict(style="terse", ccy="EUR", px=0.95, fail=0.070, hist=900, thin=0.30, lt=0.10, typo=0.04, w=0.7),
    "D": dict(style="descr", ccy="USD", px=1.03, fail=0.030, hist=1400, thin=0.08, lt=0.06, typo=0.02, w=0.8),
    "E": dict(style="mixed", ccy="INR", px=0.93, fail=0.110, hist=600, thin=0.20, lt=0.10, typo=0.07, w=0.6),
    "F": dict(style="verbose", ccy="USD", px=1.01, fail=0.040, hist=14, thin=0.08, lt=0.06, typo=0.03, w=0.5),
}
BASE_RATES = {k: (v["thin"], v["lt"], v["typo"]) for k, v in SUPPLIERS.items()}


def set_messiness(m):
    """Scale how messy the feeds are: 1.0 is the default, 2.0 doubles thin listings,
    out-of-vocabulary wording and typos."""
    for k, (thin, lt, ty) in BASE_RATES.items():
        SUPPLIERS[k].update(thin=min(0.9, thin * m), lt=min(0.9, lt * m), typo=min(0.5, ty * m))


CHECK_IN = datetime(2027, 2, 15, 14, 0, 0)

# ---- hotels --------------------------------------------------------------------------------
BRANDS = [("Hilton", 5), ("Hilton Garden Inn", 4), ("DoubleTree by Hilton", 4), ("Marriott", 5), ("JW Marriott", 5),
          ("Courtyard by Marriott", 4), ("Sheraton", 5), ("Four Points by Sheraton", 4), ("Hyatt Regency", 5),
          ("Grand Hyatt", 5), ("Hyatt Place", 4), ("Holiday Inn", 4), ("Holiday Inn Express", 3), ("Crowne Plaza", 5),
          ("InterContinental", 5), ("Novotel", 4), ("Ibis", 3), ("Ibis Styles", 3), ("Mercure", 4), ("Pullman", 5),
          ("Sofitel", 5), ("Radisson Blu", 5), ("Park Inn by Radisson", 3), ("Ramada", 4), ("Wyndham", 4),
          ("Best Western", 3), ("Best Western Plus", 4), ("Mövenpick", 5), ("Premier Inn", 3), ("Golden Tulip", 4),
          ("Millennium", 5), ("Citadines", 4)]
ADJ = ["Grand", "Royal", "Golden", "Imperial", "Crystal", "Emerald", "Sapphire", "Pearl", "Majestic", "Regal", "Park",
       "Palm", "Coral", "Sunset", "Ocean", "City", "Garden", "Central", "Silver", "Blue", "Lotus", "Orchid", "Jasmine",
       "Amber", "Ivory", "Diamond"]
NOUN = ["Palace", "Plaza", "Residency", "Court", "Lodge", "Towers", "Heights", "House", "Gate", "Square", "Vista",
        "Bay", "Star", "Crown", "Oasis", "Terrace"]
KIND = ["Hotel", "Hotel", "Hotel", "Resort", "Hotel Apartments", "Suites", "Inn", "Boutique Hotel"]
QUAL = ["Creek", "Beach", "Airport", "North", "South", "Riverside", "Tower", "Gardens", "Waterfront", "Station",
        "Heights", "Terminal", "Souk", "Corniche", "Lakeside", "Old Town"]   # some are outside the shipped qualifier list
STREET = ["King", "Queen", "Market", "Harbour", "Station", "Park", "Palm", "Lake", "Temple", "Museum", "Garden",
          "Bridge", "Church", "River", "Hill", "Sunrise", "Liberty", "Union", "Spring", "Cedar"]
ABBR = {"Hotel": "Htl", "Apartments": "Apts", "Suites": "Stes", "Residency": "Resid"}
NAMED_ROOMS = ["Skyline", "Lagoon", "Horizon", "Imperial", "Neptune", "Heritage", "Panorama", "Oasis", "Signature"]
CLASSES = ["standard", "superior", "deluxe", "premier", "executive", "club", "family", "junior_suite", "suite"]
CLASS_MULT = dict(standard=1.0, superior=1.15, deluxe=1.3, premier=1.5, executive=1.6, club=1.75, family=1.7,
                  junior_suite=2.0, suite=2.6)
R_CLASS = {"standard": ["Standard", "Classic", "Standard"], "superior": ["Superior"], "deluxe": ["Deluxe"],
           "premier": ["Premier", "Premium"], "executive": ["Executive", "Exec"], "club": ["Club"],
           "family": ["Family"], "junior_suite": ["Junior Suite", "Jr Suite"], "suite": ["Suite"]}
R_CLASS_T = dict(standard="STD", superior="SUP", deluxe="DLX", premier="PREMIER", executive="EXE", club="CLUB",
                 family="FAMILY", junior_suite="JR SUITE", suite="SUITE")
R_BED = {"king": ["King", "King Bed"], "twin": ["Twin", "Twin Beds"], "queen": ["Queen", "Queen Bed"],
         "double": ["Double", "Double Bed"]}
R_BED_LONG = {"king": ["1 King Bed", "King Size Bed"], "twin": ["2 Single Beds", "2 Twin Beds"],
              "queen": ["1 Queen Bed"], "double": ["1 Double Bed"]}
R_BED_LT = {"king": ["Kingsize", "1 Extra-Large Double Bed"], "twin": ["2 Singles", "Hollywood Twin"],
            "queen": ["Queensize"], "double": ["Full Bed"]}
R_BED_T = dict(king="KNG", twin="TWN", queen="QN", double="DBL")
R_VIEW = {"sea": ["Sea View", "Ocean View", "Seaview"], "city": ["City View"], "garden": ["Garden View"],
          "pool": ["Pool View"]}
R_VIEW_LT = {"sea": ["Gulf View", "Beachfront", "Water View"], "city": ["Skyline View", "Urban View"],
             "garden": ["Park View"], "pool": ["Poolside"]}
R_VIEW_T = dict(sea="SV", city="CV", garden="GV", pool="PV")
R_BOARD = {"RO": ["Room Only"], "BB": ["Breakfast Included", "with Breakfast", "Bed and Breakfast"], "HB": ["Half Board"]}
R_BOARD_LT = {"RO": ["European Plan", "EP"], "BB": ["American Breakfast", "Breakfast Buffet", "CP"],
              "HB": ["MAP", "Dinner, Bed & Breakfast"]}
R_PLAN = ["Non Refundable", "Advance Purchase", "Special Offer", "Free Cancellation", "Member Rate"]
R_PLAN_LT = ["Flash Sale", "Summer Saver", "Stay 3 Pay 2", "Early Booker", "Web Exclusive"]
TBO_MEAL = {"RO": "Room_Only", "BB": "BreakFast", "HB": "Half_Board"}

# ---- sightseeing ---------------------------------------------------------------------------
REAL = {
    "Dubai": [("Burj Khalifa At The Top", "tower"), ("Dubai Frame", "ticket"), ("Dubai Aquarium and Underwater Zoo", "ticket"),
              ("Museum of the Future", "ticket"), ("Desert Safari", "daytrip"), ("Marina Dhow Cruise", "cruise"),
              ("Creek Dhow Cruise", "cruise"), ("Aquaventure Waterpark", "park"), ("IMG Worlds of Adventure", "park"),
              ("Dubai Miracle Garden", "ticket"), ("Global Village", "ticket"), ("Ain Dubai", "tower"),
              ("Dubai City Tour", "citytour"), ("Ski Dubai", "park"), ("Dubai Helicopter Tour", "heli"),
              ("La Perle Show", "show"), ("Abu Dhabi Day Trip", "daytrip"), ("Hatta Mountain Tour", "daytrip"),
              ("Dubai Dolphinarium", "show"), ("Wild Wadi Waterpark", "park"), ("The Green Planet", "ticket"),
              ("Sky Views Observatory", "tower"), ("The View at The Palm", "tower"), ("Dubai Canal Cruise", "cruise")],
    "Singapore": [("Gardens by the Bay", "ticket"), ("Universal Studios Singapore", "park"), ("Singapore Zoo", "ticket"),
                  ("Night Safari", "ticket"), ("SEA Aquarium", "ticket"), ("Singapore Flyer", "tower"),
                  ("Marina Bay Sands SkyPark", "tower"), ("Sentosa Cable Car", "ticket"), ("River Wonders", "ticket"),
                  ("Singapore River Cruise", "cruise"), ("Bird Paradise", "ticket"), ("ArtScience Museum", "ticket"),
                  ("Singapore City Tour", "citytour"), ("Adventure Cove Waterpark", "park"), ("Wings of Time Show", "show"),
                  ("Madame Tussauds Singapore", "ticket"), ("Singapore Night Tour", "citytour")],
    "Paris": [("Eiffel Tower", "tower"), ("Louvre Museum", "ticket"), ("Seine River Cruise", "cruise"),
              ("Versailles Palace Day Trip", "daytrip"), ("Disneyland Paris", "park"), ("Orsay Museum", "ticket"),
              ("Arc de Triomphe Rooftop", "tower"), ("Montparnasse Tower", "tower"), ("Moulin Rouge Show", "show"),
              ("Paris City Tour", "citytour"), ("Sainte Chapelle", "ticket"), ("Paris Catacombs", "ticket"),
              ("Giverny Monet Gardens Day Trip", "daytrip"), ("Opera Garnier", "ticket"), ("Paris Helicopter Tour", "heli")],
    "Bangkok": [("Grand Palace", "ticket"), ("Chao Phraya Dinner Cruise", "cruise"), ("Safari World", "park"),
                ("Floating Market Day Trip", "daytrip"), ("Ayutthaya Day Trip", "daytrip"), ("Sea Life Ocean World", "ticket"),
                ("Mahanakhon SkyWalk", "tower"), ("Dream World", "park"), ("Bangkok City Tour", "citytour"),
                ("Calypso Cabaret Show", "show"), ("Madame Tussauds Bangkok", "ticket"), ("Siam Amazing Park", "park"),
                ("Muay Thai Live Show", "show"), ("River Kwai Day Trip", "daytrip"), ("Bangkok Night Tour", "citytour")],
}
GEN = {
    "tower": (["Tower", "Sky Deck", "Eye", "Observatory", "SkyWalk"], None),
    "ticket": (["Museum", "Palace", "Castle", "Gallery", "Aquarium", "Zoo", "Gardens", "Cathedral", "Fortress"], None),
    "cruise": (["River Cruise", "Harbour Cruise", "Canal Cruise", "Bay Cruise"], None),
    "daytrip": (["Day Trip", "Excursion", "Island Trip", "Valley Tour"], ["Old Town", "Mountain", "Lake", "Countryside", "Coast", "Wine Region", "Hot Springs", "National Park", "Island", "Caves"]),
    "park": (["World", "Land", "Waterpark", "Studios", "Kingdom", "Adventure Park"], ["Adventure", "Aqua", "Dream", "Wonder", "Fantasy", "Splash", "Legend", "Wild", "Magic", "Galaxy"]),
    "citytour": (["City Tour", "Night Tour", "Food Tour", "Walking Tour", "Bike Tour"], "CITY"),
    "show": (["Show", "Cabaret", "Theatre Show"], ["Royal", "Legends", "Moonlight", "Carnival", "Phantom", "Lotus", "Crystal", "Samurai", "Flamenco"]),
    "heli": (["Helicopter Tour", "Seaplane Flight"], "CITY"),
}
VENUE = {"tower", "ticket", "park", "show"}
BASE_USD = dict(tower=35, ticket=25, cruise=30, daytrip=55, park=70, citytour=40, show=60, heli=180)
TAILS = {"tower": ["Observation Deck", "Viewing Platform"], "ticket": ["Sightseeing", "Highlights"],
         "cruise": ["Sightseeing", "Panoramic"], "daytrip": ["Full Day", "Scenic"], "park": ["Theme Park", "Fun"],
         "citytour": ["Highlights", "Panoramic"], "show": ["Live Performance", "Spectacular"], "heli": ["Scenic", "Panoramic"]}
CATEGORY = {"tower": ["Attractions", "Tickets & Passes", "Landmarks"], "ticket": ["Attractions", "Tickets & Passes", "Museums"],
            "cruise": ["Cruises", "Boat Tours", "Water Activities"], "daytrip": ["Tours", "Day Trips", "Excursions"],
            "park": ["Theme Parks", "Attractions", "Family Fun"], "citytour": ["Tours", "City Tours", "Sightseeing"],
            "show": ["Shows", "Entertainment", "Nightlife"], "heli": ["Air Tours", "Tours", "Adventure"]}
DEFAULTS = dict(transfers="none", meal="none", guide="none", access="general", time="any")
# (wording inside the shipped vocabulary, wording outside it)
S_PHR = {
    ("transfers", "shared"): (["with Hotel Transfers", "with Shared Transfers", "with Hotel Pickup", "with Sharing Transfers",
                               "with Pickup and Drop Off"], ["Seat in Coach", "with Shuttle from Hotel", "SIC", "incl. Return Coach"]),
    ("transfers", "private"): (["with Private Transfers", "with Private Car Pickup", "Private Transfer"],
                               ["with Private Chauffeur", "PVT", "Chauffeur Driven"]),
    ("transfers", "none"): (["Ticket Only", "Without Transfers", "Entry Only"], []),
    ("meal", "dinner"): (["with Dinner", "with Buffet Dinner", "with BBQ Dinner", "Dinner Included"], ["with Evening Meal", "with Supper"]),
    ("meal", "lunch"): (["with Lunch", "with Buffet Lunch", "Lunch Included"], ["with Midday Meal"]),
    ("guide", "live"): (["Guided Tour", "with Live Guide", "with Guide", "with Local Guide"], ["Escorted", "with English Speaking Host"]),
    ("guide", "audio"): (["with Audio Guide", "Audio Tour"], ["with Headset Commentary"]),
    ("access", "fast_track"): (["Skip the Line", "Fast Track", "Priority Access", "Skip-the-Queue", "Express Pass"],
                               ["No Queue", "Jump the Queue", "Express Entry"]),
    ("access", "vip"): (["VIP Access", "VIP"], ["Premium Lounge"]),
    ("time", "prime"): (["Prime Hours", "Prime Time", "Sunset"], ["Golden Hour", "Evening Slot"]),
    ("time", "any"): (["Non Prime Hours", "Non-Prime"], []),
}
I_PHR = {
    ("transfers", "shared"): (["Shared transfers", "Hotel pickup and drop off", "Round trip transfers", "Hotel transfers"],
                              ["Seat in coach", "Shuttle from hotel", "Return coach from hotel"]),
    ("transfers", "private"): (["Private transfers", "Private car"], ["Chauffeur driven car"]),
    ("meal", "dinner"): (["Dinner", "Buffet dinner", "BBQ dinner"], ["Evening meal", "Supper"]),
    ("meal", "lunch"): (["Lunch", "Buffet lunch"], ["Midday meal"]),
    ("guide", "live"): (["Live guide", "Local guide", "Guided tour"], ["English speaking host", "Escort"]),
    ("guide", "audio"): (["Audio guide"], ["Headset commentary"]),
}
NEUTRAL = ["All taxes", "Bottled water", "Taxes"]
NEUTRAL_LT = ["Souvenir photo", "Welcome drink", "Locker", "Instant confirmation", "24/7 support", "Service charges",
              "Mobile voucher", "Insurance", "Map", "Wi-Fi on board"]
NAMED = {"sky": ["Sky", "SKY"], "gold": ["Gold", "Gold Seating"], "silver": ["Silver", "Silver Seating"],
         "platinum": ["Platinum", "Platinum Seating"], "quad bike": ["with Quad Bike", "Quad Bike", "with Quad Biking"],
         "camel ride": ["with Camel Ride", "Camel Ride"], "upper deck": ["Upper Deck"], "window seat": ["Window Seat"]}
NAMED_ITEM = {"quad bike": "Quad bike ride", "camel ride": "Camel ride"}
CANCEL_LT = ["Flexible", "See supplier terms", "Moderate policy"]


# Showcase entries, carried by every supplier so the demo has rich examples.
HERO_HOTELS = {"Dubai": [{"name": "Atlantis The Palm", "area": "Palm Jumeirah"},
                         {"name": "Atlantis The Royal", "area": "Palm Jumeirah", "km": 1.1}]}
HERO_SIGHTS = {"Burj Khalifa At The Top"}


def offset(rng, lat, lon, km):
    ang = rng.uniform(0, 2 * math.pi)
    return lat + km * math.cos(ang) / 110.57, lon + km * math.sin(ang) / (111.32 * math.cos(math.radians(lat)))


def typo(rng, text):
    words = text.split()
    idx = [i for i, w in enumerate(words) if len(w) >= 5 and w.isalpha()]
    if not idx:
        return text
    i = rng.choice(idx)
    w, k = words[i], rng.randrange(1, len(words[i]) - 1)
    op = rng.choice(["swap", "drop", "double"])
    words[i] = (w[:k] + w[k + 1] + w[k] + w[k + 2:]) if op == "swap" else (w[:k] + w[k + 1:]) if op == "drop" \
        else (w[:k] + w[k] + w[k:])
    return " ".join(words)


def pick(rng, std, tail, p):
    return rng.choice(tail) if tail and rng.random() < p else rng.choice(std)


class Photos:
    """Synthetic photographs. Each supplier copy is resized, re-compressed and re-toned, as
    real copies of one photo are, then hashed with the same dHash the pipeline uses."""

    def __init__(self, seed):
        self.np = np.random.default_rng(seed)
        self.cache = {}

    def base(self, pid):
        if pid not in self.cache:
            r = np.random.default_rng(zlib.crc32(pid.encode()))
            small = Image.fromarray((r.random((6, 8)) * 255).astype(np.uint8)).resize((64, 48), Image.BICUBIC)
            arr = np.asarray(small, dtype=np.float32)
            for _ in range(3):
                x, y, w, h = r.integers(0, 48), r.integers(0, 36), r.integers(6, 20), r.integers(6, 14)
                arr[y:y + h, x:x + w] = r.integers(0, 255)
            self.cache[pid] = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
        return self.cache[pid]

    def copy_hash(self, pid, rng):
        img = self.base(pid)
        s = rng.uniform(0.6, 1.5)
        img = img.resize((max(16, int(64 * s)), max(12, int(48 * s))), Image.BILINEAR)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=rng.randint(40, 90))
        arr = np.asarray(Image.open(io.BytesIO(buf.getvalue())), dtype=np.float32)
        arr = arr * rng.uniform(0.93, 1.07) + rng.uniform(-5, 5)
        return "%016x" % dhash(Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)))


# ---- true catalogue ------------------------------------------------------------------------
def make_hotels(rng, city, n):
    lat0, lon0, areas = CITIES[city]
    centre = {a: offset(rng, lat0, lon0, rng.uniform(0.8, 7.0)) for a in areas}
    out, seen = [], set()

    def add(h, near=None, km=None):
        key = (h["core"], h["area"], h["qual"], h["kind"])
        if key in seen or len(out) >= n:
            return None
        seen.add(key)
        if near:
            h["lat"], h["lon"] = offset(rng, near["lat"], near["lon"], km)
        else:
            h["lat"], h["lon"] = offset(rng, *centre[h["area"]], abs(rng.gauss(0, 0.7)))
        h["address"] = f"{rng.randint(1, 220)} {rng.choice(STREET)} {rng.choice(['Road', 'Street', 'Avenue'])}"
        h["spa"] = rng.random() < 0.12
        h["gid"] = f"H:{city}:{len(out)}"
        h["city"] = city
        h["rooms"] = make_rooms(rng, h)
        out.append(h)
        return h
    for spec in HERO_HOTELS.get(city, []):
        add(dict(core=spec["name"], area=spec["area"], qual="", kind="", chain=True, star=5, fixed=spec["name"], hero=True),
            near=out[0] if out else None, km=spec.get("km"))
    while len(out) < n:
        area = rng.choice(areas)
        if rng.random() < 0.55:
            brand, star = rng.choice(BRANDS)
            h = dict(core=brand, area=area, qual="", kind="", chain=True, star=star)
        else:
            h = dict(core=f"{rng.choice(ADJ)} {rng.choice(NOUN)}", area=area, qual="", kind=rng.choice(KIND),
                     chain=False, star=rng.choice([2, 3, 3, 4, 4, 5]))
        h = add(h)
        if h and rng.random() < 0.25:                    # a confusable sibling property nearby
            s = {k: h[k] for k in ("core", "area", "qual", "kind", "chain", "star")}
            if h["chain"]:
                s["qual"] = rng.choice(QUAL)
                add(s, near=h, km=rng.uniform(0.15, 1.2))
            else:
                s["kind"] = rng.choice([k for k in ("Hotel Apartments", "Suites", "Resort", "Hotel") if k != h["kind"]])
                add(s, near=h, km=rng.uniform(0.04, 0.35))
    return out


def make_rooms(rng, h):
    classes = sorted(rng.sample(CLASSES, rng.choice([2, 3, 3, 4])), key=CLASSES.index)
    views = rng.choice([("none",), ("none",), ("none", "sea"), ("city", "sea"), ("none", "garden"), ("none", "pool"), ("none", "city")])
    boards = ["RO", "BB"] + (["HB"] if rng.random() < 0.3 else [])
    rooms = []
    for c in classes:
        beds = rng.choice([("king",), ("king", "twin"), ("king", "twin"), ("queen",), ("double", "twin"), ("twin",)])
        vs = views if rng.random() < 0.5 else (views[0],)
        for b in beds:
            for v in vs:
                rooms.append(dict(room_class=c, bed=b, view=v, extra=("balcony",) if rng.random() < 0.08 else (), named=None))
    if rng.random() < 0.15:
        r = dict(rng.choice(rooms))
        r["named"] = rng.choice(NAMED_ROOMS)
        rooms.append(r)
    base = {2: 55, 3: 80, 4: 130, 5: 240}[h["star"]] * rng.uniform(0.8, 1.3)
    out = []
    for r in rooms:
        for bd in boards:
            usd = (base * CLASS_MULT[r["room_class"]] * dict(none=1, city=1.05, garden=1.05, pool=1.1, sea=1.25)[r["view"]]
                   * (1.12 if r["named"] else 1) * (1.06 if r["extra"] else 1) + dict(RO=0, BB=14, HB=38)[bd])
            out.append({**r, "board": bd, "usd": round(usd, 2)})
    return out


def slots(**kw):
    d = dict(DEFAULTS, level=(), day=1, duration=None, named=None, mult=1.0, add=0.0)
    d.update(kw)
    return d


def make_variants(rng, typ):
    if typ == "tower":
        lo = rng.randint(40, 125)
        lv = rng.choice([None, ((lo,), (lo + rng.randint(15, 40),)), ((lo, lo + 1), (lo + rng.randint(15, 40),))])
        base = slots(level=lv[0]) if lv else slots()
        menu = [dict(base, time="prime", mult=1.3), dict(base, access="fast_track", mult=1.6),
                dict(base, transfers="shared", add=12)]
        if lv:
            menu.insert(0, dict(base, level=lv[1], named=rng.choice(["sky", None]), mult=2.2))
    elif typ == "ticket":
        base = slots()
        menu = [dict(base, access="fast_track", mult=1.5), dict(base, guide="audio", add=7), dict(base, guide="live", add=18),
                dict(base, transfers="shared", add=12), dict(base, access="vip", mult=2.4)]
    elif typ == "cruise":
        base = slots()
        menu = [dict(base, meal="dinner", add=25), dict(base, meal="dinner", transfers="shared", add=37),
                dict(base, meal="dinner", transfers="private", add=85), dict(base, meal="dinner", named="upper deck", add=40),
                dict(base, duration=2.0, mult=1.5)]
        if rng.random() < 0.5:
            base["duration"] = 1.0
        else:
            menu.pop()
    elif typ == "daytrip":
        base = slots(transfers="shared", guide=rng.choice(["live", "none"]))
        menu = [dict(base, transfers="private", add=70), dict(base, meal=rng.choice(["lunch", "dinner"]), add=20),
                dict(base, named=rng.choice(["quad bike", "camel ride"]), add=30)]
    elif typ == "park":
        base = slots()
        menu = [dict(base, day=2, mult=1.7), dict(base, access="fast_track", mult=1.8), dict(base, transfers="shared", add=14),
                dict(base, meal="lunch", add=15)]
    elif typ == "citytour":
        base = slots(transfers="shared", guide="live", duration=4.0)
        menu = [dict(base, duration=8.0, mult=1.6), dict(base, transfers="private", add=80),
                dict(base, duration=8.0, meal="lunch", mult=1.6, add=18)]
    elif typ == "show":
        base = slots(named="silver")
        menu = [dict(base, named="gold", mult=1.4), dict(base, named="platinum", mult=1.9),
                dict(base, named="gold", meal="dinner", mult=1.4, add=35), dict(base, transfers="shared", add=14)]
    else:                                                # helicopter / seaplane
        base = slots(duration=0.2)
        menu = [dict(base, duration=0.28, mult=1.35), dict(base, duration=0.42, mult=1.9), dict(base, transfers="private", add=60)]
    rng.shuffle(menu)
    return [base] + menu[:rng.choice([1, 2, 2, 3, 4])]


def make_sights(rng, city, n):
    lat0, lon0, areas = CITIES[city]
    out, names = [], set()
    todo = list(REAL.get(city, []))
    while len(out) < n:
        if todo:
            name, typ = todo.pop(0)
        else:
            typ = rng.choice(["tower", "ticket", "ticket", "ticket", "cruise", "daytrip", "daytrip", "park", "citytour", "show", "heli"])
            kinds, words = GEN[typ]
            head = city if words == "CITY" else rng.choice(words or areas)
            name = f"{head} {rng.choice(kinds)}"
        if name in names:
            continue
        names.add(name)
        lat, lon = offset(rng, lat0, lon0, rng.uniform(0.3, 9.0))
        p = dict(gid=f"S:{city}:{len(out)}", name=name, type=typ, city=city, lat=lat, lon=lon,
                 usd=BASE_USD[typ] * rng.uniform(0.7, 1.5), variants=make_variants(rng, typ))
        if name == "Burj Khalifa At The Top":
            deck = slots(level=(124, 125))
            p.update(hero=True, usd=41.0, variants=[
                deck, dict(deck, time="prime", mult=1.35), dict(deck, transfers="shared", add=11.0),
                dict(slots(level=(148,)), named="sky", mult=2.3), dict(deck, access="fast_track", mult=1.7)])
        out.append(p)
        if rng.random() < 0.05 and len(out) > 3 and len(out) < n:        # a combo of two attractions
            other = rng.choice(out[:-1])
            if other["type"] in VENUE and typ in VENUE:
                out.append(dict(gid=f"S:{city}:{len(out)}", name=f"{name} + {other['name']} Combo", type=typ, city=city,
                                lat=lat, lon=lon, usd=(p["usd"] + other["usd"]) * 0.9, variants=[slots()]))
    return out


# ---- supplier renderings -------------------------------------------------------------------
def hotel_title(rng, h, sup):
    st = SUPPLIERS[sup]
    core = h["core"]
    if h.get("fixed"):
        f = h["fixed"]
        parts = [rng.choice([f, f, f"{f} {h['city']}", f"{f}, {h['city']}", f"Hotel {f}", f"{f} {h['area']}"])]
    elif h["chain"]:
        if " by " in core and rng.random() < 0.3:
            core = core.split(" by ")[0]
        parts = rng.choice([[core, h["city"], h["area"], h["qual"]], [core, h["city"], h["area"], h["qual"]],
                            [core, h["area"], h["qual"], h["city"]], [core, h["area"], h["qual"]]])
        if rng.random() < 0.07:
            parts = [core, h["city"], h["qual"]]                      # area dropped: only geography can tell
        if rng.random() < 0.15:
            parts.append("Hotel")
    else:
        parts = rng.choice([[core, h["kind"], h["area"]], [core, h["kind"], h["area"]], [core, h["area"], h["kind"]],
                            [core, h["kind"], h["area"], h["city"]], [core, h["kind"]]])
        if h["kind"] == "Hotel" and rng.random() < 0.25:
            parts = ["Hotel", core, h["area"]]
    name = " ".join(p for p in parts if p)
    if h["spa"] and rng.random() < 0.6:
        name += " & Spa"
    if st["style"] in ("terse", "mixed") and rng.random() < 0.4:
        for k, v in ABBR.items():
            name = name.replace(k, v)
    if rng.random() < 0.15:
        name = name.replace(f" {h['city']}", f", {h['city']}")
    if rng.random() < 0.6:
        name = name.replace("ö", "o")
    if rng.random() < st["typo"]:
        name = typo(rng, name)
    return name.upper() if st["style"] == "terse" else name


def room_name(rng, v, sup):
    """Returns (room name, structured meal field or None, distinguishing word omitted?)."""
    st = SUPPLIERS[sup]
    style, lt = st["style"], st["lt"]
    cls, suite = v["room_class"], v["room_class"] in ("junior_suite", "suite")
    named = (v["named"] + " ") if v["named"] and rng.random() < 0.9 else ""
    omitted = bool(v["named"]) and not named         # the one word that told this room apart is gone
    no_bed = rng.random() < st["thin"] * 0.5
    c = rng.choice(R_CLASS[cls])
    noun = "" if suite else " Room"
    bed_s = pick(rng, R_BED[v["bed"]], R_BED_LT[v["bed"]], lt)
    bed_l = pick(rng, R_BED_LONG[v["bed"]], R_BED_LT[v["bed"]], lt)
    view = pick(rng, R_VIEW[v["view"]], R_VIEW_LT[v["view"]], lt) if v["view"] != "none" else ""
    board = pick(rng, R_BOARD[v["board"]], R_BOARD_LT[v["board"]], lt)
    bal = "Balcony" if v["extra"] else ""
    meal = None
    if style == "tbo":
        name = ", ".join(p for p in [f"{named}{c}{noun}", "" if no_bed else bed_l, view, bal] if p).upper()
        meal = TBO_MEAL[v["board"]]
    elif style == "terse":
        name = " ".join(p for p in [named.strip().upper(), R_CLASS_T[cls], "" if no_bed else R_BED_T[v["bed"]],
                                    R_VIEW_T.get(v["view"], ""), "BALC" if bal else "", v["board"]] if p)
    elif style == "descr":
        inner = ", ".join(p for p in ["" if no_bed else bed_l, view, bal] if p)
        name = f"{named}{c}{noun}" + (f" ({inner})" if inner else "")
        meal = {"RO": "Room Only", "BB": "Bed and Breakfast", "HB": "Half Board"}[v["board"]]
    elif style == "mixed":
        bed = "" if no_bed else bed_s
        name = rng.choice([f"{bed} {named}{c}{noun}", f"{named}{c}{noun} {bed}",
                           f"{named}{c} Double Room - {bed_l}" if not no_bed and v["bed"] != "double" else f"{named}{c}{noun} {bed}"])
        name = " ".join(p for p in [name, view, bal] if p)
        if v["board"] != "RO" or rng.random() < 0.4:
            name += " " + board
        if rng.random() < 0.25:
            name += " - " + pick(rng, R_PLAN, R_PLAN_LT, 0.4)
    else:                                                # verbose (B, F)
        name = f"{named}{c} {'' if no_bed else bed_s}{noun}".replace("  ", " ")
        if view:
            name += f" with {view}"
        if bal:
            name += ", Balcony"
        if sup == "B":
            if v["board"] != "RO" or rng.random() < 0.5:
                name += " - " + board
            if rng.random() < 0.2:
                name += f" ({pick(rng, R_PLAN, R_PLAN_LT, 0.4)})"
        meal = v["board"] if sup == "B" else board
    if rng.random() < st["typo"]:
        name = typo(rng, name)
    return " ".join(name.split()), meal, omitted


def level_phrase(rng, lv):
    if len(lv) == 2:
        a, b = lv
        return rng.choice([f"Level {a} & {b}", f"Levels {a} and {b}", f"L{a}/{b}", f"{a}th & {b}th Floor", f"Level {a}+{b}"])
    return rng.choice([f"Level {lv[0]}", f"L{lv[0]}", f"{lv[0]}th Floor", f"Lvl {lv[0]}"])


def duration_phrase(rng, h):
    if h < 1:
        m = int(round(h * 60))
        return rng.choice([f"{m} Minutes", f"{m} min", f"{m}-Minute"])
    return rng.choice([f"{h:g} Hours", f"{h:g} hrs", f"{h:g}h", f"{h:g}-Hour"])


def sight_name(rng, p, sup):
    """How one supplier names one attraction. It names it the same way on all its records."""
    name = p["name"]
    r = rng.random()
    if r < 0.22:
        name += " " + rng.choice(TAILS[p["type"]])                   # naming noise outside any vocabulary
    elif r < 0.55 and p["type"] in VENUE:
        name = rng.choice([f"{name} Tickets", f"{name} Admission Ticket", f"Tickets to {name}", f"{name} Entry Ticket", f"{name} Experience"])
    return name


def sight_text(rng, p, v, sup, name):
    """Returns title, option, inclusions (list or None), description, omitted? for one variant."""
    st = SUPPLIERS[sup]
    style = st["style"] if st["style"] != "mixed" else rng.choice(["verbose", "terse", "descr"])
    lt, thin = st["lt"], rng.random() < st["thin"]
    ph, omitted = [], False
    if v["level"]:
        ph.append(level_phrase(rng, v["level"]))
    if v["named"]:
        if v["named"] not in NAMED_ITEM or thin or rng.random() < 0.85:
            ph.append(rng.choice(NAMED[v["named"]]))
    if v["day"] > 1:
        ph.append(rng.choice([f"{v['day']} Day Pass", f"{v['day']}-Day Ticket", f"{v['day']} Days"]))
    if v["duration"]:
        ph.append(duration_phrase(rng, v["duration"]))
    for slot in ("access", "time", "transfers", "meal", "guide"):
        val = v[slot]
        std, tail = S_PHR.get((slot, val), ([], []))
        if val == DEFAULTS[slot]:
            if std and rng.random() < 0.12:
                ph.append(rng.choice(std))                           # states the obvious: "Ticket Only"
        elif slot in ("access", "time") or thin:
            if rng.random() < (0.9 if thin else 1.0):
                ph.append(pick(rng, std, tail, lt))
            else:
                omitted = True                                       # a thin listing forgot to say it
        elif rng.random() < 0.75:                                    # else it is left to the inclusion list
            ph.append(pick(rng, std, tail, lt))
    incl = None
    if not thin:
        incl = [rng.choice(["Entry ticket", "Admission", "Entry tickets"])] if p["type"] in VENUE else []
        for slot in ("transfers", "meal", "guide"):
            if v[slot] != "none":
                incl.append(pick(rng, *I_PHR[(slot, v[slot])], lt))
        if v["named"] in NAMED_ITEM:
            incl.append(NAMED_ITEM[v["named"]])
        incl += rng.sample(NEUTRAL, rng.choice([0, 1, 1, 2]))
        if rng.random() < lt:
            incl.append(rng.choice(NEUTRAL_LT))
        rng.shuffle(incl)
    if rng.random() < st["typo"]:
        name = typo(rng, name)
    blurb = rng.choice([f"Enjoy {p['name']} in {p['city']}.", f"One of the top things to do in {p['city']}.", ""])
    desc = blurb
    if style in ("tbo", "descr"):
        title = name
        option = " - ".join(ph) if ph else rng.choice(["Standard Ticket", "General Admission", "Standard", "Regular Ticket"])
        if style == "descr" and incl is not None:
            desc = (blurb + " Includes: " + "; ".join(incl) + ".").strip()
            incl = None                                              # only stated in prose
    elif style == "terse":
        title = (name + " " + " ".join(x.replace("with ", "") for x in ph)).upper().strip()
        option = ""
    else:
        title = (name + rng.choice([": ", " - ", " "]) + " ".join(ph)).strip(" :-")
        option = ""
    return title, option, incl, desc, omitted


def cancel_fields(rng, sup, hours):
    """How this supplier writes the cancellation rule (hours=None means non-refundable)."""
    if SUPPLIERS[sup]["style"] == "tbo":
        return {"free_cancel_hours": hours, "refundable": hours is not None}
    if hours is None:
        return {"cancel_text": rng.choice(["Non-refundable", "NRF", "No refund after booking", "Non Refundable rate",
                                           "This booking is not refundable"])}
    if rng.random() < 0.03:
        return {"cancel_text": rng.choice(CANCEL_LT)}
    opts = [f"Free cancellation up to {hours} hours before", f"Fully refundable until {hours} hrs before start",
            f"100% charge if cancelled within {hours} hours"]
    if hours % 24 == 0:
        opts.append(f"Cancel {hours // 24} days prior for a full refund")
    return {"cancel_text": rng.choice(opts)}


def noisy_geo(rng, lat, lon, city, miss=0.06, jitter=0.08):
    r = rng.random()
    if r < miss:
        return None, None
    if r < miss + 0.03:
        return CITIES[city][0], CITIES[city][1]                      # geocoded to the city centre
    la, lo = offset(rng, lat, lon, abs(rng.gauss(0, jitter)))
    if r < miss + 0.05:
        return round(lo, 5), round(la, 5)                            # latitude and longitude swapped
    return round(la, 5), round(lo, 5)


# ---- one city ------------------------------------------------------------------------------
def gen_city(seed, city, n_hotels, n_sights, photos, counter):
    rng = random.Random(f"{seed}:{city}")
    rows, sup_ids = [], list(SUPPLIERS)
    weights = [SUPPLIERS[s]["w"] for s in sup_ids]

    def carriers():
        k = rng.choices([1, 2, 3, 4, 5, 6], weights=[10, 20, 25, 25, 15, 5])[0]
        chosen = set()
        while len(chosen) < k:
            chosen.add(rng.choices(sup_ids, weights=weights)[0])
        return sorted(chosen)

    def offer(sup, usd, nrf):
        st = SUPPLIERS[sup]
        hours = None if nrf else rng.choice([24, 48, 48, 72, 168])
        price = usd * st["px"] * rng.gauss(1.0, 0.025) * (0.93 if nrf else 1.0)
        f = {"price": round(price / FX_TO_USD[st["ccy"]], 2), "currency": st["ccy"],
             "pay_later": hours is not None and rng.random() < 0.5, "available": rng.random() < 0.95}
        f.update(cancel_fields(rng, sup, hours))
        return f, hours

    def images(gid, n_true):
        k = rng.randint(1, min(4, n_true)) if rng.random() < 0.85 else 0
        ids = rng.sample([f"{gid}:{i}" for i in range(n_true)], k)
        return [photos.copy_hash(i, rng) for i in ids], ids

    for h in make_hotels(rng, city, n_hotels):
        n_photos = rng.randint(3, 6)
        for sup in (sup_ids if h.get("hero") else carriers()):
            st = SUPPLIERS[sup]
            for dup in range(2 if rng.random() < 0.02 else 1):          # a supplier's own duplicate
                counter[sup] += 1
                code = f"{sup}-H{counter[sup]:06d}"
                lat, lon = noisy_geo(rng, h["lat"], h["lon"], city)
                hashes, ids = images(h["gid"], n_photos)
                star = None if rng.random() < 0.1 else h["star"] + (rng.choice([-1, 1]) if rng.random() < 0.08 else 0)
                addr = None if rng.random() < 0.2 else rng.choice([h["address"] + ", " + h["area"], h["address"],
                                                                 h["address"].replace("Road", "Rd").replace("Street", "St")])
                desc = "" if rng.random() < 0.35 else " ".join(
                    [f"{h['core']} is located in {h['area']}, {city}."] + rng.sample(
                        ["Free Wi-Fi in all rooms.", "Outdoor pool and fitness centre.", "Airport shuttle on request.",
                         "Two restaurants and a rooftop bar.", "Close to public transport.", "Family rooms available."],
                        rng.randint(0, 4)))
                head = dict(supplier=sup, vertical="hotel", city=city, product_code=code, title=hotel_title(rng, h, sup),
                            description=desc, lat=lat, lon=lon, address=addr, category="hotel", star=star, images=hashes,
                            _photos=ids)
                j = 0
                for vi, v in enumerate(h["rooms"]):
                    if rng.random() > 0.62:
                        continue
                    for nrf in ([False, True] if rng.random() < 0.35 else [rng.random() < 0.3]):
                        j += 1
                        name, meal, omitted = room_name(rng, v, sup)
                        f, hours = offer(sup, v["usd"], nrf)
                        rows.append({**head, "option_code": f"{code}-{j}", "option": name, "attrs": {"meal": meal}, **f,
                                     "_truth": (h["gid"], f"{h['gid']}#{vi}"), "_cancel_h": hours, "_omit": omitted})
    for p in make_sights(rng, city, n_sights):
        n_photos = rng.randint(3, 6)
        venue = p["type"] in VENUE
        for sup in (sup_ids if p.get("hero") else carriers()):
            st = SUPPLIERS[sup]
            per_variant = st["style"] in ("verbose", "terse", "mixed")       # one product code per variant
            listed = [i for i in range(len(p["variants"])) if rng.random() < (0.85 if p.get("hero") else 0.7)] or [0]
            hashes, ids = images(p["gid"], n_photos)
            cat = rng.choice(CATEGORY[p["type"]])
            lat, lon = noisy_geo(rng, p["lat"], p["lon"], city, miss=0.1 if venue else 0.5, jitter=0.08 if venue else 2.0)
            counter[sup] += 1
            code, j = f"{sup}-S{counter[sup]:06d}", 0
            name = sight_name(rng, p, sup)
            for vi in listed:
                v = p["variants"][vi]
                title, option, incl, desc, omitted = sight_text(rng, p, v, sup, name)
                if per_variant and j:
                    counter[sup] += 1
                    code = f"{sup}-S{counter[sup]:06d}"
                for nrf in ([False, True] if rng.random() < 0.2 else [rng.random() < 0.3]):
                    j += 1
                    f, hours = offer(sup, p["usd"] * v["mult"] + v["add"], nrf)
                    rows.append(dict(supplier=sup, vertical="sightseeing", city=city, product_code=code,
                                     option_code=f"{code}-{j}", title=title, option=option, description=desc,
                                     attrs={} if incl is None else {"inclusions": incl}, lat=lat, lon=lon, address=None,
                                     category=cat, star=None, images=hashes, _photos=ids, **f,
                                     _truth=(p["gid"], f"{p['gid']}#{vi}"), _cancel_h=hours, _omit=omitted))
    return rows


# ---- each supplier's own shape -------------------------------------------------------------
def _cx(r):
    return r.get("cancel_text")


def shape(sup, vertical, rows):
    """Turn neutral rows into this supplier's raw records."""
    by_product = defaultdict(list)
    for r in rows:
        by_product[r["product_code"]].append(r)
    out = []
    if sup == "A" and vertical == "hotel":                               # TBO public hotel API shape
        for code, rs in by_product.items():
            h = rs[0]
            rooms = []
            for r in rs:
                room = {"Name": [r["option"]], "BookingCode": r["option_code"],
                        "Inclusion": {"Room_Only": "Room Only", "BreakFast": "Bed and Breakfast", "Half_Board": "Half Board"}[r["attrs"]["meal"]],
                        "MealType": r["attrs"]["meal"], "TotalFare": r["price"], "TotalTax": round(r["price"] * 0.07, 2),
                        "IsRefundable": bool(r["refundable"]), "WithTransfers": False, "IsHoldAllowed": r["pay_later"]}
                if r["refundable"]:
                    start = CHECK_IN - timedelta(hours=r["free_cancel_hours"])
                    room["CancelPolicies"] = [{"FromDate": start.strftime("%d-%m-%Y %H:%M:%S"), "ChargeType": "Percentage",
                                               "CancellationCharge": 100}]
                else:
                    room["CancelPolicies"] = [{"FromDate": "01-01-2027 00:00:00", "ChargeType": "Percentage", "CancellationCharge": 100}]
                rooms.append(room)
            out.append({"HotelCode": code, "HotelName": h["title"], "HotelRating": h["star"], "Address": h["address"],
                        "CityName": h["city"], "Map": f"{h['lat']}|{h['lon']}" if h["lat"] is not None else "",
                        "Description": h["description"], "Images": h["images"], "Currency": h["currency"],
                        "CheckIn": CHECK_IN.strftime("%Y-%m-%d %H:%M:%S"), "Rooms": rooms})
    elif sup == "A":
        for code, rs in by_product.items():
            h = rs[0]
            out.append({"code": code, "name": h["title"], "city": h["city"], "category": h["category"],
                        "geo": {"lat": h["lat"], "lng": h["lon"]}, "description": h["description"], "images": h["images"],
                        "options": [{"id": r["option_code"], "name": r["option"], "inclusions": r["attrs"].get("inclusions"),
                                     "price": {"amount": r["price"], "currency": r["currency"]},
                                     "cancellation": {"free_until_hours": r["free_cancel_hours"]} if r["refundable"] else {"refundable": False},
                                     "pay_later": r["pay_later"], "available": r["available"]} for r in rs]})
    elif sup == "D":
        for code, rs in by_product.items():
            h = rs[0]
            out.append({"item_id": code, "title": h["title"], "type": h["category"], "stars": h["star"],
                        "details": h["description"] if vertical == "hotel" else "",
                        "gallery": h["images"], "location": {"city": h["city"], "lat": h["lat"], "lng": h["lon"], "address": h["address"]},
                        "variants": [{"variant_id": r["option_code"], "label": r["option"], "meal_plan": r["attrs"].get("meal"),
                                      "notes": r["description"] if vertical == "sightseeing" else "",
                                      "rate": r["price"], "currency": r["currency"], "refund_policy": _cx(r),
                                      "pay_later": r["pay_later"], "on_request": not r["available"]} for r in rs]})
    elif sup in ("B", "F"):
        k = dict(p="productId", o="rateId", t="productName", n="rateName") if sup == "B" else \
            dict(p="pid", o="oid", t="productTitle", n="optionTitle")
        for r in rows:
            out.append({k["p"]: r["product_code"], k["o"]: r["option_code"], k["t"]: r["title"], k["n"]: r["option"],
                        "destination": r["city"], "lat": r["lat"], "lon": r["lon"], "stars": r["star"], "addr": r["address"],
                        "category": r["category"], "about": r["description"], "photos": r["images"],
                        "includes": r["attrs"].get("inclusions"), "boardBasis": r["attrs"].get("meal"), "amount": r["price"],
                        "curr": r["currency"], "cancelPolicy": _cx(r), "payLater": r["pay_later"],
                        "status": "AVAILABLE" if r["available"] else "ON_REQUEST"})
    elif sup == "C":
        for r in rows:
            out.append({"ID": r["product_code"], "OPTID": r["option_code"], "TITLE": r["title"], "OPT": r["option"],
                        "CITY": r["city"].upper(), "LATLONG": f"{r['lat']},{r['lon']}" if r["lat"] is not None else "",
                        "RATING": r["star"], "ADDR": r["address"], "CAT": r["category"], "DESC": r["description"],
                        "IMG": r["images"], "INCL": r["attrs"].get("inclusions"), "BOARD": r["attrs"].get("meal"),
                        "PRICE": r["price"], "CCY": r["currency"], "CXL": _cx(r), "PAYLATER": "Y" if r["pay_later"] else "N",
                        "AVL": "Y" if r["available"] else "N"})
    else:                                                                # E
        for r in rows:
            out.append({"sku": r["product_code"], "option_sku": r["option_code"], "name": r["title"], "option": r["option"],
                        "city": r["city"], "coords": [r["lat"], r["lon"]] if r["lat"] is not None else None, "star": r["star"],
                        "address": r["address"], "cat": r["category"], "desc": r["description"], "pics": r["images"],
                        "incl": r["attrs"].get("inclusions"), "meal": r["attrs"].get("meal"), "price_inr": r["price"],
                        "cancel": _cx(r), "pay_later": r["pay_later"], "available": r["available"]})
    return out



def write_feed(path, records):
    """One JSON object per line, gzipped. The file carries no timestamp, so the same records give
    the same bytes on every machine, and a feed whose records did not change is left untouched."""
    data = "".join(json.dumps(rec, ensure_ascii=False) + "\n" for rec in records).encode("utf-8")
    if path.exists():
        try:
            if gzip.decompress(path.read_bytes()) == data:
                return
        except OSError:
            pass
    with open(path, "wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as fh:
        fh.write(data)


def write_split(out_dir, cities, seed, n_hotels, n_sights):
    out_dir = Path(out_dir)
    (out_dir / "feeds").mkdir(parents=True, exist_ok=True)
    photos, counter = Photos(seed), defaultdict(int)
    rows = []
    for city in cities:
        rows += gen_city(seed, city, n_hotels, n_sights, photos, counter)
    truth = {"options": {}, "photos": {}, "cancel_h": {}, "suppliers": {}, "omitted": []}
    for r in rows:
        key = f"{r['supplier']}|{r['option_code']}"
        truth["options"][key] = r["_truth"]
        truth["cancel_h"][key] = r["_cancel_h"]
        if r["_omit"]:
            truth["omitted"].append(key)
        truth["photos"][f"{r['supplier']}|{r['product_code']}"] = r["_photos"]
    manifest, rng = [], random.Random(f"{seed}:history")
    suppliers = {}
    for sup, st in SUPPLIERS.items():
        failed = sum(rng.random() < st["fail"] for _ in range(st["hist"]))
        suppliers[sup] = {"name": f"Supplier {sup}", "confirmed": st["hist"] - failed, "failed": failed}
        truth["suppliers"][sup] = {"fail": st["fail"]}
        for vertical in ("hotel", "sightseeing"):
            mine = [r for r in rows if r["supplier"] == sup and r["vertical"] == vertical]
            name = f"{sup}_{vertical}.jsonl.gz"
            write_feed(out_dir / "feeds" / name, shape(sup, vertical, mine))
            adapter = "tbo_hotel" if (sup == "A" and vertical == "hotel") else "fieldmap"
            entry = {"file": name, "supplier": sup, "vertical": vertical, "adapter": adapter}
            if adapter == "fieldmap":                # the TBO-shaped feed has its own adapter, no config
                entry["config"] = "A_sightseeing" if sup == "A" else sup
            manifest.append(entry)
    (out_dir / "feeds" / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8", newline="\n")
    (out_dir / "suppliers.json").write_text(json.dumps(suppliers, indent=1), encoding="utf-8", newline="\n")
    (out_dir / "truth.json").write_text(json.dumps(truth), encoding="utf-8", newline="\n")
    meta = {"seed": seed, "cities": cities, "hotels_per_city": n_hotels, "experiences_per_city": n_sights,
            "listings": len(rows), "note": "Synthetic supplier feeds. Not TBO data.",
            "rates": {k: {"thin": v["thin"], "out_of_vocabulary": v["lt"], "typo": v["typo"]} for k, v in SUPPLIERS.items()}}
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=1), encoding="utf-8", newline="\n")
    return meta


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--split", choices=["train", "test", "demo", "all"], default="all")
    ap.add_argument("--out", default=str(ROOT / "data"))
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--scale", type=float, default=1.0, help="multiply catalogue size per city")
    ap.add_argument("--messy", type=float, default=1.0, help="multiply thin / out-of-vocabulary / typo rates")
    a = ap.parse_args()
    set_messiness(a.messy)
    plan = {"train": (TRAIN, 100, 60), "test": (TEST, 150, 70), "demo": (DEMO, 90, 45)}
    for split in (plan if a.split == "all" else [a.split]):
        cities, nh, ns = plan[split]
        print(split, write_split(Path(a.out) / split, cities, a.seed, int(nh * a.scale), int(ns * a.scale)))
