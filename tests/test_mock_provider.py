from datetime import date
from itertools import pairwise

from trip_finder.models import Cabin, Passengers, SearchQuery
from trip_finder.providers.mock import MockProvider

from .conftest import TODAY


def _query(**kwargs):
    base = {"origin": "GRU", "destination": "LIS", "departure_date": date(2027, 3, 10)}
    base.update(kwargs)
    return SearchQuery(**base)


def test_mock_is_deterministic():
    a = MockProvider(today=TODAY).search(_query())
    b = MockProvider(today=TODAY).search(_query())
    assert [o.to_dict() for o in a] == [o.to_dict() for o in b]
    assert a


def test_mock_offers_are_in_brl_and_well_formed():
    for offer in MockProvider(today=TODAY).search(_query(return_date=date(2027, 3, 24))):
        assert offer.currency == "BRL"
        assert offer.price > 0
        assert len(offer.legs) == 2
        out, back = offer.legs
        assert (out.origin, out.destination) == ("GRU", "LIS")
        assert (back.origin, back.destination) == ("LIS", "GRU")
        for leg in offer.legs:
            for first, second in pairwise(leg.segments):
                assert first.destination == second.origin
                assert second.departing_at > first.arriving_at


def test_mock_respects_max_stops():
    offers = MockProvider(today=TODAY).search(_query(max_stops=0))
    assert all(o.max_stops == 0 for o in offers)


def test_more_passengers_and_better_cabin_cost_more():
    provider = MockProvider(today=TODAY)
    one = min(o.price for o in provider.search(_query()))
    family = min(o.price for o in provider.search(_query(passengers=Passengers(2, 1))))
    business = min(o.price for o in provider.search(_query(cabin=Cabin.BUSINESS)))
    assert family > one * 1.5
    assert business > one * 2


def test_domestic_route_uses_brazilian_airlines():
    offers = MockProvider(today=TODAY).search(_query(destination="REC"))
    assert {o.airline for o in offers} <= {"LATAM", "GOL", "Azul"}


def test_last_minute_is_more_expensive():
    provider = MockProvider(today=TODAY)
    soon = min(o.price for o in provider.search(_query(departure_date=date(2026, 12, 15))))
    later = min(o.price for o in provider.search(_query(departure_date=date(2027, 3, 16))))
    assert soon > later


def test_unknown_airport_still_returns_offers():
    assert MockProvider(today=TODAY).search(_query(destination="XYZ"))
