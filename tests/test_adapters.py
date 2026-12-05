"""Ingest: every supplier shape becomes the same canonical listing; bad rows are quarantined."""
import gzip
import json

import pytest

from samesame.adapters import fieldmap, load_feeds, tbo_hotel, validate
from samesame.signature import extract

# Shaped after the samples in TBO's public hotel API documentation (search + details).
TBO_SAMPLE = {
    "HotelCode": "1402689", "HotelName": "Atlantis The Palm", "HotelRating": 5, "Address": "Crescent Road, The Palm",
    "CityName": "DUBAI", "Map": "25.1304|55.1171", "Description": "Resort on the Palm.", "Currency": "USD",
    "CheckIn": "2027-02-15 14:00:00", "Images": ["https://example.invalid/1.jpg"],
    "Rooms": [
        {"Name": ["Deluxe Room, 1 King Bed, Ocean View"], "BookingCode": "1402689!TB!1!TB!abc", "Inclusion": "Free WiFi",
         "MealType": "Room_Only", "TotalFare": 412.5, "TotalTax": 28.9, "IsRefundable": True, "WithTransfers": False,
         "CancelPolicies": [{"FromDate": "12-02-2027 00:00:00", "ChargeType": "Percentage", "CancellationCharge": 100}]},
        {"Name": ["Deluxe Room, 1 King Bed, Ocean View"], "BookingCode": "1402689!TB!2!TB!def", "Inclusion": "Breakfast",
         "MealType": "BreakFast", "TotalFare": 455.0, "IsRefundable": False,
         "CancelPolicies": [{"FromDate": "01-01-2027 00:00:00", "ChargeType": "Percentage", "CancellationCharge": 100}]},
    ]}


def test_tbo_hotel_shape_becomes_one_row_per_room(lex):
    rows = list(tbo_hotel.parse(TBO_SAMPLE, "TBO"))
    assert len(rows) == 2 and all(validate(r) is None for r in rows)
    a, b = rows
    assert (a["supplier"], a["vertical"], a["city"], a["product_code"]) == ("TBO", "hotel", "Dubai", "1402689")
    assert a["option_code"] == "1402689!TB!1!TB!abc" and a["option"] == "Deluxe Room, 1 King Bed, Ocean View"
    assert (a["lat"], a["lon"], a["star"]) == (25.1304, 55.1171, 5.0)
    assert a["free_cancel_hours"] == 86.0 and a["refundable"] is True          # 12 Feb 00:00 -> 15 Feb 14:00
    assert b["free_cancel_hours"] is None and b["refundable"] is False
    sig_a, sig_b = extract(a, lex), extract(b, lex)
    assert (sig_a["v"]["room_class"], sig_a["v"]["bed"], sig_a["v"]["view"], sig_a["v"]["board"]) == ("deluxe", "king", "sea", "RO")
    assert sig_b["v"]["board"] == "BB"                                         # same room, different board: two variants
    assert sig_a["o"]["cancel_h"] == 86.0 and sig_b["o"]["cancel_h"] is None and sig_b["o"]["terms_understood"]


def test_tbo_cancel_policy_reading():
    free = [{"FromDate": "10-02-2027 00:00:00", "ChargeType": "Fixed", "CancellationCharge": 0},
            {"FromDate": "13-02-2027 14:00:00", "ChargeType": "Percentage", "CancellationCharge": 50}]
    assert tbo_hotel.free_cancel_hours(free, "2027-02-15 14:00:00") == 48.0     # the first line that costs money
    assert tbo_hotel.free_cancel_hours([], "2027-02-15") is None
    assert tbo_hotel.free_cancel_hours([{"FromDate": "2027-02-01", "CancellationCharge": 0}], "2027-02-15") == 0.0
    with pytest.raises(ValueError):
        tbo_hotel.free_cancel_hours([{"FromDate": "soon", "CancellationCharge": 10}], "2027-02-15")


def test_a_new_supplier_is_a_config_file_not_code():
    config = {"explode": "variants", "fields": {
        "product_code": "item_id", "option_code": "@variant_id", "title": "title", "option": "@label",
        "city": "location.city", "lat": {"path": "location.lat", "as": "float"}, "lon": {"path": "location.lng", "as": "float"},
        "price": {"path": "@rate", "as": "float"}, "currency": {"path": "@currency", "default": "USD"},
        "cancel_text": "@refund_policy", "pay_later": {"path": "@pay_later", "as": "bool"},
        "available": {"path": "@on_request", "equals": "false"}, "attrs.meal": "@meal_plan", "option_notes": "@notes",
        "category": {"const": "Tickets"}}}
    record = {"item_id": "X1", "title": "Sky Tower", "location": {"city": " dubai ", "lat": "25.1", "lng": 55.2},
              "variants": [{"variant_id": "X1-1", "label": "Fast Track", "rate": "40.5", "refund_policy": "NRF", "pay_later": "Y",
                            "on_request": False, "notes": "Includes: Entry ticket; Shared transfers."},
                           {"variant_id": "X1-2", "label": None, "rate": 30, "currency": "AED", "on_request": True}]}
    rows = list(fieldmap.parse(record, config, "X", "sightseeing"))
    assert [r["option_code"] for r in rows] == ["X1-1", "X1-2"] and all(validate(r) is None for r in rows)
    one, two = rows
    assert (one["city"], one["lat"], one["price"], one["currency"], one["pay_later"], one["available"]) == ("Dubai", 25.1, 40.5, "USD", True, True)
    assert one["description"].startswith("Includes:") and one["category"] == "Tickets"
    assert (two["option"], two["currency"], two["available"], two["attrs"]) == ("", "AED", False, {})


@pytest.mark.parametrize("change,problem", [
    ({"title": ""}, "missing title"), ({"price": 0}, "no price"), ({"price": "abc"}, "bad price"),
    ({"vertical": "flight"}, "unknown vertical"), ({"city": None}, "missing city"),
    ({"currency": None}, "missing currency"), ({"currency": "XXX"}, "unknown currency")])
def test_rows_that_cannot_be_sold_are_rejected_with_a_reason(change, problem):
    row = {"supplier": "A", "vertical": "hotel", "city": "Dubai", "product_code": "1", "option_code": "1-1", "title": "H", "price": 10,
           "currency": "USD"}
    assert validate(dict(row)) is None
    assert validate({**row, **change}) == problem


def test_one_bad_record_does_not_stop_a_feed(tmp_path):
    good = dict(TBO_SAMPLE)
    broken = {"HotelName": "No code, no rooms"}
    unpriced = {**TBO_SAMPLE, "HotelCode": "2", "Rooms": [{"Name": ["Room"], "BookingCode": "2-1", "TotalFare": 0}]}
    with gzip.open(tmp_path / "t.jsonl.gz", "wt", encoding="utf-8") as fh:
        fh.write("\n".join(json.dumps(r) for r in (good, broken, unpriced)) + "\n")
    (tmp_path / "manifest.json").write_text(json.dumps([{"file": "t.jsonl.gz", "supplier": "TBO", "vertical": "hotel", "adapter": "tbo_hotel"}]), encoding="utf-8")
    listings, problems = load_feeds(tmp_path)
    assert len(listings) == 2
    assert [p[2] for p in problems] == ["no price"] or len(problems) == 1


def test_the_demo_feeds_load_clean(demo):
    assert len(demo["listings"]) > 5000 and demo["problems"] == []
    assert {l["supplier"] for l in demo["listings"]} == set("ABCDEF")
    assert {l["city"] for l in demo["listings"]} == {"Dubai", "Singapore"}            # 'DUBAI' and 'dubai' were unified
    assert {l["vertical"] for l in demo["listings"]} == {"hotel", "sightseeing"}
    assert len({(l["supplier"], l["option_code"]) for l in demo["listings"]}) == len(demo["listings"])
