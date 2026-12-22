"""Normalisation and the PVO signature: what is read from one listing."""
import pytest

from conftest import listing
from samesame.adapters import normalise_city
from samesame.signature import extract
from samesame.text import clean, haversine_km, parse_cancel, to_usd


def test_clean_keeps_what_matters():
    assert clean("L124/125 — Sky & Dinner") == "l124 125 sky and dinner"
    assert clean("Mövenpick  Hôtel") == "movenpick hotel"
    assert clean("2.5 hrs.") == "2.5 hrs"
    # an apostrophe joins its word whichever way it was typed (found on real names, RESULTS section 11)
    assert clean("L'Antoine") == clean("L\u2019Antoine") == clean("L\u2018Antoine") == clean("L\u00b4Antoine") == "lantoine"
    assert clean("Queen\u2019s Park") == clean("Queen's Park") == "queens park"


@pytest.mark.parametrize("text,hours,understood", [
    ("Free cancellation up to 48 hours before", 48, True),
    ("Cancel 3 days prior for a full refund", 72, True),
    ("100% charge if cancelled within 24 hours", 24, True),
    ("NRF", None, True), ("This booking is not refundable", None, True),
    ("See supplier terms", None, False), ("", None, False),
])
def test_cancellation_prose(text, hours, understood):
    assert parse_cancel(text) == (hours, understood)


def test_unreadable_terms_are_treated_as_non_refundable(lex):
    sig = extract(listing("sightseeing", "X Tower", cancel_text="Moderate policy"), lex)
    assert sig["o"]["cancel_h"] is None and sig["o"]["terms_understood"] is False


def test_money_and_distance():
    assert to_usd(100, "AED") == pytest.approx(27.23)
    assert haversine_km(25.2, 55.27, 25.2, 55.27) == 0
    assert 110 < haversine_km(0, 0, 1, 0) < 112


def test_city_spelling_is_unified():
    assert normalise_city("DUBAI") == normalise_city(" dubai ") == "Dubai"
    assert normalise_city("new york city") == "New York"


@pytest.mark.parametrize("title,option,incl,expect", [
    ("Burj Khalifa At The Top", "Level 124 & 125 - Non Prime Hours", ["Entry ticket"], {"level": (124, 125), "time": "any"}),
    ("BURJ KHALIFA L124/125 SIC TRANSFERS", "", None, {"level": (124, 125), "transfers": "shared"}),
    ("Marina Dhow Cruise with Buffet Dinner", "Private Transfers - 2 Hours", ["Dinner"], {"meal": "dinner", "transfers": "private", "duration": 2.0}),
    ("Louvre Museum Skip-the-Line Ticket", "with Audio Guide", ["Admission"], {"access": "fast_track", "guide": "audio"}),
    ("Aquaventure Waterpark", "2 Day Pass", ["Entry ticket"], {"day": 2}),
    ("Dubai Helicopter Tour 17-Minute", "", None, {"duration": pytest.approx(0.28)}),
])
def test_sightseeing_slots(lex, title, option, incl, expect):
    v = extract(listing("sightseeing", title, option, incl), lex)["v"]
    for slot, value in expect.items():
        assert v[slot] == value


def test_absence_needs_a_complete_inclusion_list(lex):
    thin = extract(listing("sightseeing", "X Tower", "Standard Ticket"), lex)
    assert thin["v"]["transfers"] is None and "transfers" in thin["unknown"]        # says nothing
    stated = extract(listing("sightseeing", "X Tower", "Ticket Only"), lex)
    assert stated["v"]["transfers"] == "none"                                       # says it


def test_inclusions_are_read_from_prose(lex):
    sig = extract(listing("sightseeing", "X Cruise", "Standard", description="A lovely trip. Includes: Shared transfers; Dinner."), lex)
    assert sig["has_list"] and sig["v"]["transfers"] == "shared" and sig["v"]["meal"] == "dinner"
    assert sig["ev"]["transfers"] == ("shared transfers", "inclusions")             # evidence is kept


def test_a_listing_that_contradicts_itself_is_not_guessed(lex):
    sig = extract(listing("sightseeing", "X Tower Ticket Only", "with Shared Transfers", ["Entry ticket"]), lex)
    assert sig["v"]["transfers"] is None and "transfers" in sig["conflict"]
    generic = extract(listing("sightseeing", "X Tour with Hotel Pickup", "", ["Private transfers"]), lex)
    assert generic["v"]["transfers"] == "private"            # "hotel pickup" does not say shared or private


@pytest.mark.parametrize("room,meal,expect", [
    ("DELUXE ROOM, 1 KING BED, OCEAN VIEW", "Room_Only", ("deluxe", "king", "sea", "RO")),
    ("Dlx Kng SV BB - Non Refundable", None, ("deluxe", "king", "sea", "BB")),
    ("Deluxe Double Room - King Bed", "Bed and Breakfast", ("deluxe", "king", "none", "BB")),
    ("Jr Suite (2 Single Beds, City View)", "Half Board", ("junior_suite", "twin", "city", "HB")),
    ("Room, King or Twin", "with Breakfast", ("standard", "king+twin", "none", "BB")),
])
def test_room_names(lex, room, meal, expect):
    v = extract(listing("hotel", "Hotel X", room, attrs={"meal": meal}), lex)["v"]
    assert (v["room_class"], v["bed"], v["view"], v["board"]) == expect


def test_rate_plan_words_do_not_reach_the_variant(lex):
    a = extract(listing("hotel", "H", "Deluxe King Room - Advance Purchase", attrs={"meal": "RO"}), lex)
    b = extract(listing("hotel", "H", "Deluxe King Room", attrs={"meal": "RO"}), lex)
    assert a["v"] == b["v"] and a["o_rest"].replace("|", "").split() == b["o_rest"].replace("|", "").split()


def test_one_edit_typos_of_vocabulary_words_are_repaired(lex):
    sig = extract(listing("hotel", "H", "Deluxe King Room with Brekfast"), lex)
    assert sig["v"]["board"] == "BB" and ("brekfast", "breakfast") in sig["fixes"]


def test_unknown_view_is_unknown_not_none(lex):
    sig = extract(listing("hotel", "H", "Deluxe King Room, Lagoon View", attrs={"meal": "RO"}), lex)
    assert sig["v"]["view"] is None and "view" in sig["unknown"]


def test_supplier_convention_speaks_only_for_silence(lex):
    quiet = listing("hotel", "H", "Deluxe King Room", supplier="E")
    odd = listing("hotel", "H", "Deluxe King Room CP", supplier="E")
    assert extract(quiet, lex)["v"]["board"] is None
    lex.teach("hotel", "E", "convention", "board", "RO")
    assert extract(quiet, lex)["v"]["board"] == "RO"
    assert extract(odd, lex)["v"]["board"] is None            # an unexplained word may be about the board
    assert extract(listing("hotel", "H", "Deluxe King Room", supplier="C"), lex)["v"]["board"] is None
