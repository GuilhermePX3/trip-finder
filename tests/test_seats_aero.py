from datetime import date

import httpx
import pytest

from trip_finder.awards import create_award_provider
from trip_finder.awards.seats_aero import SeatsAeroProvider, build_params, parse_availability
from trip_finder.models import Cabin, SearchError


def _provider(handler, calls=None):
    def wrapped(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request)
        return handler(request)

    return SeatsAeroProvider(
        "chave-teste", transport=httpx.MockTransport(wrapped), sleep=lambda s: None
    )


def test_build_params():
    params = build_params(
        "gru", "rec", date(2027, 3, 1), date(2027, 3, 31), Cabin.PREMIUM_ECONOMY, ["Smiles"]
    )
    assert params["origin_airport"] == "GRU"
    assert params["cabins"] == "premium"
    assert params["sources"] == "smiles"
    assert params["include_trips"] == "true"


def test_parse_economy(seats_aero_pages):
    awards = parse_availability(seats_aero_pages[0], Cabin.ECONOMY)
    assert [a.program for a in awards] == ["smiles", "azul"]  # O 3º não tem assento.
    smiles = awards[0]
    assert smiles.miles == 12500
    assert smiles.taxes == 45.90  # 4590 centavos.
    assert smiles.taxes_currency == "BRL"
    assert smiles.direct is True
    assert smiles.seats == 4
    assert smiles.origin == "GRU"
    assert smiles.departure_date == date(2027, 3, 10)
    assert smiles.updated_at == "2026-12-12T18:30:00Z"


def test_parse_business(seats_aero_pages):
    awards = parse_availability(seats_aero_pages[0], Cabin.BUSINESS)
    assert len(awards) == 1
    assert awards[0].miles == 60000
    assert awards[0].cabin == "business"


def test_parse_without_trips_has_no_taxes(seats_aero_pages):
    awards = parse_availability(seats_aero_pages[1], Cabin.ECONOMY)
    assert awards[1].taxes is None


def test_pagination_and_dedup(seats_aero_pages):
    calls = []
    pages = iter(seats_aero_pages)
    provider = _provider(lambda r: httpx.Response(200, json=next(pages)), calls)
    awards = provider.search_awards("GRU", "REC", date(2027, 3, 1), date(2027, 3, 31))
    assert len(calls) == 2
    assert calls[0].headers["Partner-Authorization"] == "chave-teste"
    assert calls[0].url.path == "/partnerapi/search"
    assert calls[1].url.params["skip"] == "3"
    assert calls[1].url.params["cursor"] == "1797000000"
    assert [a.miles for a in awards] == [12500, 22000, 9500]  # av2 repetido fica de fora.


def test_latam_is_not_covered():
    calls = []
    provider = _provider(lambda r: httpx.Response(200, json={"data": []}), calls)
    assert (
        provider.search_awards("GRU", "REC", date(2027, 3, 1), date(2027, 3, 2), programs=["latam"])
        == []
    )
    assert calls == []


def test_unauthorized():
    provider = _provider(lambda r: httpx.Response(401, text="unauthorized"))
    with pytest.raises(SearchError, match="SEATS_AERO_API_KEY"):
        provider.search_awards("GRU", "REC", date(2027, 3, 1), date(2027, 3, 2))


def test_registry(monkeypatch):
    assert create_award_provider().name == "mock"
    with pytest.raises(SearchError, match="SEATS_AERO_API_KEY"):
        create_award_provider("seats_aero")
    monkeypatch.setenv("SEATS_AERO_API_KEY", "x")
    assert create_award_provider("seats-aero").name == "seats_aero"
    with pytest.raises(SearchError, match="desconhecido"):
        create_award_provider("outro")
