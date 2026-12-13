from datetime import date, datetime

import httpx
import pytest

from trip_finder.cache import OfferCache
from trip_finder.models import Cabin, Passengers, SearchError, SearchQuery
from trip_finder.providers.serpapi import (
    ROUND_TRIP_NOTE,
    SerpApiProvider,
    build_calendar_params,
    build_params,
    parse_calendar,
    parse_insights,
    parse_offers,
    stops_param,
)
from trip_finder.service import FlightService

RT = SearchQuery("GRU", "REC", date(2027, 3, 10), date(2027, 3, 17))


def _provider(handler, calls=None):
    def wrapped(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request)
        return handler(request)

    return SerpApiProvider(
        "chave-teste", transport=httpx.MockTransport(wrapped), sleep=lambda s: None
    )


def test_stops_param():
    assert stops_param(None) is None
    assert stops_param(0) == "1"
    assert stops_param(1) == "2"
    assert stops_param(2) == "3"
    assert stops_param(5) == "3"


def test_build_params_round_trip():
    query = SearchQuery(
        "gru", "rec", date(2027, 3, 10), date(2027, 3, 17), Passengers(2, 1, 1), Cabin.BUSINESS, 0
    )
    params = build_params(query, currency="BRL", gl="br", hl=None)
    assert params["engine"] == "google_flights"
    assert params["type"] == "1"
    assert params["return_date"] == "2027-03-17"
    assert params["travel_class"] == "3"
    assert params["adults"] == "2"
    assert params["children"] == "1"
    assert params["infants_on_lap"] == "1"
    assert params["stops"] == "1"
    assert "hl" not in params


def test_build_params_one_way():
    params = build_params(
        SearchQuery("GRU", "REC", date(2027, 3, 10)), currency="BRL", gl="br", hl="pt-BR"
    )
    assert params["type"] == "2"
    assert "return_date" not in params
    assert "stops" not in params
    assert params["hl"] == "pt-BR"


def test_build_calendar_params():
    params = build_calendar_params(
        "GRU",
        "REC",
        date(2027, 3, 1),
        date(2027, 3, 31),
        trip_days=7,
        passengers=Passengers(),
        cabin=Cabin.ECONOMY,
        max_stops=None,
        currency="BRL",
        gl="br",
        hl=None,
    )
    assert params["engine"] == "google_flights_calendar"
    assert params["date_range_start"] == "2027-03-01"
    assert params["date_range_end"] == "2027-03-31"
    assert params["type"] == "1"
    assert params["round_trip_days"] == "7"


def test_parse_offers(serpapi_payload):
    offers = parse_offers(serpapi_payload, RT, "BRL")
    assert len(offers) == 3  # O itinerário sem preço fica de fora.
    gol = next(o for o in offers if o.airline == "GOL")
    assert gol.price == 998
    assert gol.currency == "BRL"
    assert gol.legs[0].stops == 1
    assert gol.legs[0].duration_minutes == 325
    assert gol.legs[0].segments[0].carrier == "G3"
    assert gol.legs[0].segments[0].flight_number == "1410"
    assert gol.legs[0].departing_at == datetime(2027, 3, 10, 10, 5)
    assert gol.note == ROUND_TRIP_NOTE
    assert gol.link.startswith("https://www.google.com/travel/flights")
    azul = next(o for o in offers if o.airline == "Azul")
    # Sem total_duration: soma dos voos e das conexões.
    assert azul.legs[0].duration_minutes == 70 + 155 + 440


def test_parse_offers_one_way_has_no_note(serpapi_payload):
    offers = parse_offers(serpapi_payload, SearchQuery("GRU", "REC", date(2027, 3, 10)), "BRL")
    assert all(o.note is None for o in offers)


def test_parse_insights(serpapi_payload):
    insights = parse_insights(serpapi_payload, "BRL")
    assert insights.lowest_price == 998
    assert insights.price_level == "low"
    assert (insights.typical_low, insights.typical_high) == (1150, 1700)
    assert parse_insights({}, "BRL") is None


def test_parse_calendar(serpapi_calendar_payload):
    prices = parse_calendar(serpapi_calendar_payload, "BRL")
    assert len(prices) == 15
    assert prices[0].departure_date == date(2027, 3, 1)
    assert prices[0].return_date == date(2027, 3, 8)
    assert prices[0].price == 1200


def test_provider_sends_key_and_parses(serpapi_payload):
    calls = []
    provider = _provider(lambda r: httpx.Response(200, json=serpapi_payload), calls)
    offers, insights = provider.search_with_insights(RT)
    assert len(offers) == 3
    assert insights.price_level == "low"
    assert calls[0].url.path == "/search"
    assert calls[0].url.params["api_key"] == "chave-teste"
    assert calls[0].url.params["departure_id"] == "GRU"


def test_date_prices_filters_range(serpapi_calendar_payload):
    provider = _provider(lambda r: httpx.Response(200, json=serpapi_calendar_payload))
    prices = provider.date_prices("GRU", "REC", date(2027, 3, 1), date(2027, 3, 14), trip_days=7)
    assert len(prices) == 14
    assert all(p.departure_date <= date(2027, 3, 14) for p in prices)


def test_empty_result_is_not_an_error():
    body = {"error": "Google Flights hasn't returned any results for this query."}
    provider = _provider(lambda r: httpx.Response(200, json=body))
    assert provider.search(RT) == []


def test_invalid_key():
    provider = _provider(lambda r: httpx.Response(401, json={"error": "Invalid API key."}))
    with pytest.raises(SearchError, match="SERPAPI_API_KEY"):
        provider.search(RT)


def test_quota_exceeded():
    provider = _provider(lambda r: httpx.Response(429, json={"error": "run out of searches"}))
    with pytest.raises(SearchError, match="limite"):
        provider.search(RT)


def test_other_error_message():
    provider = _provider(
        lambda r: httpx.Response(400, json={"error": "Unsupported `XXX` arrival_id."})
    )
    with pytest.raises(SearchError, match="Unsupported"):
        provider.search(RT)


def test_retries_on_503(serpapi_payload):
    responses = iter([httpx.Response(503), httpx.Response(200, json=serpapi_payload)])
    provider = _provider(lambda r: next(responses))
    assert len(provider.search(RT)) == 3


def test_service_caches_insights(serpapi_payload):
    calls = []
    provider = _provider(lambda r: httpx.Response(200, json=serpapi_payload), calls)
    service = FlightService(provider, cache=OfferCache(":memory:"))
    result = service.search(RT)
    assert result.offers[0].price == 998
    insights = service.price_insights(RT)
    assert insights.typical_low == 1150
    assert len(calls) == 1  # A leitura de preço veio da mesma chamada.

    fresh = FlightService(provider, cache=service.cache)
    assert fresh.price_insights(RT).price_level == "low"
    assert len(calls) == 1  # E depois veio do cache.


def test_service_price_curve_uses_one_call(serpapi_calendar_payload):
    calls = []
    provider = _provider(lambda r: httpx.Response(200, json=serpapi_calendar_payload), calls)
    service = FlightService(provider, cache=OfferCache(":memory:"))
    curve = service.price_curve("GRU", "REC", date(2027, 3, 1), date(2027, 3, 14), trip_days=7)
    assert len(curve) == 14
    assert len(calls) == 1
    service.price_curve("GRU", "REC", date(2027, 3, 1), date(2027, 3, 14), trip_days=7)
    assert len(calls) == 1  # Do cache.


def test_registry_needs_key(monkeypatch):
    from trip_finder.providers import create_provider

    with pytest.raises(SearchError, match="SERPAPI_API_KEY"):
        create_provider("serpapi")
    monkeypatch.setenv("SERPAPI_API_KEY", "x")
    provider = create_provider("serpapi")
    assert provider.name == "serpapi"
    provider.close()
