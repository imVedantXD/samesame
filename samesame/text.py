"""Text and value normalisation shared by every stage.

Everything downstream works on one canonical form: lower-case ASCII, punctuation removed,
'&' spelt out, decimals kept. Keeping this in one place means a supplier quirk is fixed once.
"""
import math
import re
import unicodedata

_KEEP = re.compile(r"[^a-z0-9+. ]+")
_LONE_DOT = re.compile(r"(?<!\d)\.|\.(?!\d)")
_WS = re.compile(r"\s+")

# Illustrative fixed rates. In production these come from a rates service.
FX_TO_USD = {"USD": 1.0, "AED": 0.2723, "EUR": 1.08, "INR": 0.012, "SGD": 0.74, "THB": 0.028,
             "GBP": 1.27}


_APOSTROPHES = str.maketrans("\u2019\u2018\u02bc\u00b4", "''''")       # typographic apostrophes -> the plain one


def clean(s):
    """'L124/125 — Sky & Dinner' -> 'l124 125 sky and dinner'."""
    s = unicodedata.normalize("NFKD", (s or "").translate(_APOSTROPHES))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = s.replace("&", " and ").replace("'", "")
    s = _KEEP.sub(" ", s)
    s = _LONE_DOT.sub(" ", s)
    return _WS.sub(" ", s).strip()


def to_usd(amount, currency):
    return round(float(amount) * FX_TO_USD.get((currency or "USD").upper(), 1.0), 2)


_NONREF = re.compile(r"non ?refundable|no refund|\bnrf\b|not refundable")
_HOURS = re.compile(r"(\d+)\s*(?:h|hr|hrs|hour|hours)\b")
_DAYS = re.compile(r"(\d+)\s*(?:d|day|days)\b")


def parse_cancel(text):
    """Free-cancellation window in hours before the service, or None when non-refundable.

    Returns (hours_or_None, understood). Text that cannot be read is treated as
    non-refundable (the cautious reading) and flagged so it can be reviewed.
    """
    t = clean(text)
    if not t:
        return None, False
    if _NONREF.search(t):
        return None, True
    m = _HOURS.search(t)
    if m:
        return int(m.group(1)), True
    m = _DAYS.search(t)
    if m:
        return int(m.group(1)) * 24, True
    return None, False


def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (math.sin((p2 - p1) / 2) ** 2
         + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2)
    return 6371.0 * 2 * math.asin(math.sqrt(a))
