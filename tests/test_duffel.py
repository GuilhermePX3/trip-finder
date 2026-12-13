import json
from datetime import date

import httpx
import pytest

from trip_finder.models import Passengers, SearchError, SearchQuery
from trip_finder.providers.duffel import (
    DuffelProvider,
    build_request_body,
    parse_duration,
    parse_offers,
)
from trip_finder.service import FlightService

QUERY = SearchQuery(
    "GRU", "LIS", date(2027, 3, 10), date(2027, 3, 24), Passengers(adults=1, children=1)
)


@pytest.mark.parametrize(
    ("value", "minutes"),
    [
        ("PT10H15M", 615),
        ("P1DT1H5M", 1505),
        ("PT45M", 45),
        ("PT2H", 120),
        (None, None),
        ("bad", None),
    ],
)
def test_parse_duration(value, minutes):
    assert parse_duration(value) == minutes


def test_request_body():
    body = build_request_body(QUERY)["data"]
    assert body["slices"] == [
        {"origin": "GRU", "destination": "LIS", "departure_date": "2027-03-10"},
        {"origin": "LIS", "destination": "GRU", "departure_date": "2027-03-24"},
    ]
    assert body["passengers"] == [{"type": "adult"}, {"age": 10}]
    assert body["cabin_class"] == "economy"
    assert body["max_connections"] == 2


def test_request_body_with_infant_and_direct_only():
    query = SearchQuery(
        "GRU", "LIS", date(2027, 3, 10), passengers=Passengers(1, 0, 1), max_stops=0
    )
    body = build_request_body(query)["data"]
    assert body["passengers"] == [{"type": "adult"}, {"type": "infant_without_seat"}]
    assert body["max_connections"] == 0
    assert len(body["slices"]) == 1


def test_parse_recorded_response(duffel_payload):
    offers = parse_offers(duffel_payload)
    assert [o.offer_id for o in offers] == ["off_0000AxOfferExpensive", "off_0000AxOfferCheap"]
    tap, iberia = offers
    assert tap.price == 1480.30 and tap.currency == "USD"
    assert tap.airline == "TAP Air Portugal"
    assert tap.max_stops == 0
    assert tap.legs[0].duration_minutes == 615
    assert iberia.legs[0].stops == 1
    assert iberia.legs[0].duration_minutes == 1505
    # Sem "duration", a duração vem das datas dos segmentos.
    assert iberia.legs[1].duration_minutes == 12 * 60 + 50
    assert iberia.legs[0].segments[1].flight_number == "3110"


def _provider(handler, **kwargs):
    return DuffelProvider(
        "duffel_test_abc", transport=httpx.MockTransport(handler), sleep=lambda _s: None, **kwargs
    )


def test_search_sends_expected_request(duffel_payload):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["request"] = request
        return httpx.Response(201, json=duffel_payload)

    offers = _provider(handler).search(QUERY)
    req = seen["request"]
    assert req.method == "POST"
    assert req.url.path == "/air/offer_requests"
    assert req.url.params["return_offers"] == "true"
    assert req.headers["Authorization"] == "Bearer duffel_test_abc"
    assert req.headers["Duffel-Version"] == "v2"
    assert json.loads(req.content) == build_request_body(QUERY)
    assert len(offers) == 2


def test_service_converts_and_sorts_duffel_offers(duffel_payload):
    provider = _provider(lambda r: httpx.Response(201, json=duffel_payload))
    result = FlightService(provider).search(QUERY)
    assert [o.airline for o in result.offers] == ["Iberia", "TAP Air Portugal"]
    assert result.offers[0].currency == "BRL"
    assert result.offers[0].original_price == 1150.0


def test_retries_on_rate_limit(duffel_payload):
    responses = [
        httpx.Response(429, headers={"retry-after": "1"}),
        httpx.Response(201, json=duffel_payload),
    ]
    sleeps = []
    provider = DuffelProvider(
        "t", transport=httpx.MockTransport(lambda r: responses.pop(0)), sleep=sleeps.append
    )
    assert len(provider.search(QUERY)) == 2
    assert sleeps == [1.0]


def test_unauthorized_has_clear_message():
    provider = _provider(lambda r: httpx.Response(401, json={"errors": []}))
    with pytest.raises(SearchError, match="DUFFEL_ACCESS_TOKEN"):
        provider.search(QUERY)


def test_validation_error_message_is_forwarded():
    body = {"errors": [{"title": "Invalid", "message": "departure_date must be in the future"}]}
    provider = _provider(lambda r: httpx.Response(422, json=body))
    with pytest.raises(SearchError, match="must be in the future"):
        provider.search(QUERY)


def test_network_error_after_retries():
    def handler(request):
        raise httpx.ConnectError("boom")

    with pytest.raises(SearchError, match="rede"):
        _provider(handler, max_retries=1).search(QUERY)


def test_registry_requires_token(monkeypatch):
    from trip_finder.providers import create_provider

    with pytest.raises(SearchError, match="DUFFEL_ACCESS_TOKEN"):
        create_provider("duffel")
    monkeypatch.setenv("DUFFEL_ACCESS_TOKEN", "duffel_test_x")
    assert create_provider("duffel").name == "duffel"
    with pytest.raises(SearchError, match="desconhecido"):
        create_provider("nope")
