from datetime import date, datetime, timedelta

import pytest

from trip_finder.cache import OfferCache
from trip_finder.fx import CurrencyConverter
from trip_finder.models import Leg, Offer, SearchError, SearchQuery, Segment
from trip_finder.service import MAX_QUERIES_PER_CALL, FlightService, date_pairs

D = date(2027, 3, 10)


def test_search_sorts_by_price(service):
    result = service.search(SearchQuery("GRU", "LIS", D))
    prices = [o.price for o in result.offers]
    assert prices == sorted(prices)
    assert result.currency == "BRL"


def test_max_price_filter(service):
    all_offers = service.search(SearchQuery("GRU", "LIS", D)).offers
    limit = all_offers[len(all_offers) // 2].price
    filtered = service.search(SearchQuery("GRU", "LIS", D), max_price=limit).offers
    assert filtered
    assert all(o.price <= limit for o in filtered)


def test_repeated_query_uses_cache(service, mock_provider):
    first = service.search(SearchQuery("GRU", "LIS", D))
    second = service.search(SearchQuery("GRU", "LIS", D), max_price=999999)
    assert not first.from_cache
    assert second.from_cache
    assert len(mock_provider.calls) == 1
    assert [o.to_dict() for o in first.offers] == [o.to_dict() for o in second.offers]


def test_cache_ttl_zero_disables_cache(mock_provider):
    svc = FlightService(mock_provider, cache=OfferCache(":memory:", ttl_seconds=0))
    svc.search(SearchQuery("GRU", "LIS", D))
    svc.search(SearchQuery("GRU", "LIS", D))
    assert len(mock_provider.calls) == 2


def test_cache_persists_in_sqlite_file(tmp_path, mock_provider):
    path = tmp_path / "c.sqlite3"
    FlightService(mock_provider, cache=OfferCache(path)).search(SearchQuery("GRU", "LIS", D))
    again = FlightService(mock_provider, cache=OfferCache(path)).search(
        SearchQuery("GRU", "LIS", D)
    )
    assert again.from_cache
    assert len(mock_provider.calls) == 1


class UsdProvider:
    name = "usd"

    def search(self, query):
        seg = Segment(query.origin, query.destination, _dt(8), _dt(18), "XX", "1")
        leg = Leg((seg,), 600)
        return [
            Offer("usd", "a", 200.0, "USD", "X", (leg,)),
            Offer("usd", "b", 100.0, "USD", "X", (leg,)),
        ]

    def close(self):
        pass


def _dt(hour):
    return datetime(2027, 3, 10, hour)


def test_prices_are_converted_to_brl():
    svc = FlightService(UsdProvider(), converter=CurrencyConverter({"BRL": 1.0, "USD": 5.0}))
    result = svc.search(SearchQuery("GRU", "LIS", D))
    assert [o.price for o in result.offers] == [500.0, 1000.0]
    data = result.offers[0].to_dict()
    assert data["original_price"] == 100.0
    assert data["original_currency"] == "USD"


def test_date_pairs_one_way_and_round_trip():
    assert date_pairs(D, date(2027, 3, 12)) == [
        (date(2027, 3, 10), None),
        (date(2027, 3, 11), None),
        (date(2027, 3, 12), None),
    ]
    pairs = date_pairs(D, date(2027, 3, 11), trip_days=7, trip_days_max=8)
    assert pairs == [
        (date(2027, 3, 10), date(2027, 3, 17)),
        (date(2027, 3, 10), date(2027, 3, 18)),
        (date(2027, 3, 11), date(2027, 3, 18)),
        (date(2027, 3, 11), date(2027, 3, 19)),
    ]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"depart_to": date(2027, 3, 1)},
        {"depart_to": date(2027, 6, 1)},
        {"trip_days_max": 5},
        {"trip_days": 7, "trip_days_max": 5},
        {"depart_to": date(2027, 4, 30), "trip_days": 1, "trip_days_max": 10},
    ],
)
def test_date_pairs_rejects_bad_windows(kwargs):
    with pytest.raises(SearchError):
        date_pairs(D, **kwargs)


def test_cheapest_dates_sorted_and_complete(service):
    options = service.cheapest_dates("GRU", "REC", D, date(2027, 3, 16), trip_days=4)
    assert len(options) == 7
    prices = [o.cheapest.price for o in options]
    assert prices == sorted(prices)
    assert all(o.return_date == o.departure_date + timedelta(days=4) for o in options)


def test_cheapest_dates_reports_no_offer_under_max_price(service):
    options = service.cheapest_dates("GRU", "LIS", D, date(2027, 3, 12), max_price=1)
    assert all(o.cheapest is None and o.error is None for o in options)


def test_compare_destinations(service):
    results = service.compare_destinations(
        "GRU", ["lis", "EZE", "LIS", "GRU"], D, date(2027, 3, 12), trip_days=7
    )
    assert [r.destination for r in results][:2] == ["EZE", "LIS"]
    gru = next(r for r in results if r.destination == "GRU")
    assert gru.best is None and gru.errors
    assert results[-1].destination == "GRU"


def test_compare_destinations_limit(service):
    many = [f"A{c}{c}" for c in "BCDEFGHIJKLMNOPQRSTUVWXY"]
    with pytest.raises(SearchError, match=str(MAX_QUERIES_PER_CALL)):
        service.compare_destinations("GRU", many, D, date(2027, 3, 16))
