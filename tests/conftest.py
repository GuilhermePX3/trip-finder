from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from trip_finder.cache import OfferCache
from trip_finder.models import Offer, SearchQuery
from trip_finder.providers.mock import MockProvider
from trip_finder.service import FlightService

FIXTURES = Path(__file__).parent / "fixtures"
TODAY = date(2026, 12, 13)


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    """Os testes não leem o .env nem o cache do usuário."""
    for name in (
        "TRIP_FINDER_PROVIDER",
        "DUFFEL_ACCESS_TOKEN",
        "TRIP_FINDER_FX_RATES",
        "TRIP_FINDER_CURRENCY",
        "TRIP_FINDER_CACHE_TTL",
        "TRIP_FINDER_MAX_WORKERS",
        "SERPAPI_API_KEY",
        "TRIP_FINDER_SERPAPI_GL",
        "TRIP_FINDER_SERPAPI_HL",
        "TRIP_FINDER_AWARD_PROVIDER",
        "SEATS_AERO_API_KEY",
        "TRIP_FINDER_MILHEIRO",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TRIP_FINDER_CACHE_PATH", str(tmp_path / "cache.sqlite3"))
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def duffel_payload() -> dict:
    return json.loads((FIXTURES / "duffel_offer_request_gru_lis.json").read_text())


@pytest.fixture
def serpapi_payload() -> dict:
    return json.loads((FIXTURES / "serpapi_google_flights_gru_rec.json").read_text())


@pytest.fixture
def serpapi_calendar_payload() -> dict:
    return json.loads((FIXTURES / "serpapi_calendar_gru_rec.json").read_text())


@pytest.fixture
def seats_aero_pages() -> list[dict]:
    return json.loads((FIXTURES / "seats_aero_search_gru_rec.json").read_text())["pages"]


class CountingProvider:
    """Envolve outro provedor e conta as chamadas."""

    def __init__(self, inner) -> None:
        self.inner = inner
        self.name = inner.name
        self.calls: list[SearchQuery] = []

    def search(self, query: SearchQuery) -> list[Offer]:
        self.calls.append(query)
        return self.inner.search(query)

    def close(self) -> None:
        pass


@pytest.fixture
def mock_provider() -> CountingProvider:
    return CountingProvider(MockProvider(today=TODAY))


@pytest.fixture
def service(mock_provider) -> FlightService:
    return FlightService(mock_provider, cache=OfferCache(":memory:", ttl_seconds=3600))
