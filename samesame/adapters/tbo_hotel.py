"""Adapter for hotel results shaped like TBO's public hotel API documentation.

Field names follow the published samples (apidoc.tektravels.com/hotelnew, HotelSearch and
HotelDetails): HotelCode, HotelName, HotelRating, Address, Map ("lat|lon"), Rooms[] with
Name[], BookingCode, Inclusion, MealType, TotalFare, IsRefundable, CancelPolicies[] with
FromDate / ChargeType / CancellationCharge.

Written from the public documentation only. It has not been run against live TBO responses;
`tests/test_adapters.py` pins the documented shape, and the mapping is short enough to
correct in minutes once sandbox credentials are available.
"""
from datetime import datetime

_FORMATS = ("%d-%m-%Y %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d-%m-%Y")


def _date(text):
    for fmt in _FORMATS:
        try:
            return datetime.strptime(str(text)[:19], fmt)
        except ValueError:
            continue
    raise ValueError(f"unrecognised date {text!r}")


def free_cancel_hours(policies, check_in):
    """Hours before check-in until which cancelling costs nothing, or None if never free.
    The window ends at the first policy line that carries a charge."""
    if not policies or not check_in:
        return None
    start = _date(check_in)
    charged = [_date(p["FromDate"]) for p in policies if float(p.get("CancellationCharge") or 0) > 0]
    if not charged:
        return 0.0                                   # free right up to check-in
    hours = (start - min(charged)).total_seconds() / 3600.0
    return round(hours, 1) if hours > 0 else 0.0


def parse(record, supplier="TBO"):
    lat = lon = None
    if record.get("Map"):
        parts = str(record["Map"]).replace(",", "|").split("|")
        if len(parts) == 2 and parts[0].strip() and parts[1].strip():
            lat, lon = float(parts[0]), float(parts[1])
    elif record.get("Latitude") not in (None, "") and record.get("Longitude") not in (None, ""):
        lat, lon = float(record["Latitude"]), float(record["Longitude"])
    currency = record.get("Currency", "USD")
    for room in record.get("Rooms") or []:
        name = room.get("Name")
        name = name[0] if isinstance(name, list) and name else (name or "")
        refundable = bool(room.get("IsRefundable", False))
        hours = free_cancel_hours(room.get("CancelPolicies"), record.get("CheckIn")) if refundable else None
        yield {
            "supplier": supplier, "vertical": "hotel", "city": record.get("CityName"),
            "product_code": str(record["HotelCode"]), "option_code": str(room["BookingCode"]),
            "title": record["HotelName"], "option": name,
            "description": record.get("Description") or "",
            "attrs": {"meal": room.get("MealType") or room.get("Inclusion")},
            "lat": lat, "lon": lon, "address": record.get("Address"),
            "category": "hotel", "star": float(record["HotelRating"]) if record.get("HotelRating") else None,
            "images": record.get("Images") or [],
            "price": float(room["TotalFare"]), "currency": room.get("Currency", currency),
            "cancel_text": None, "free_cancel_hours": hours,
            "refundable": refundable and hours is not None,
            "pay_later": bool(room.get("IsHoldAllowed", False)), "available": True,
        }
