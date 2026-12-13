from datetime import date, timedelta

import pytest

from trip_finder.cache import OfferCache
from trip_finder.deals import DealFinder
from trip_finder.miles import AwardOption, MilheiroTable
from trip_finder.models import DatePrice, PriceInsights, SearchError
from trip_finder.providers.mock import MockProvider
from trip_finder.service import FlightService

from .conftest import TODAY

START = date(2027, 3, 1)


class CalendarProvider:
    """Provedor falso com calendário e leitura de preço, como o da SerpApi."""

    name = "fakecal"

    def __init__(self, cheap_day: int = 5, insights: PriceInsights | None = None) -> None:
        self.cheap_day = cheap_day
        self.insights = insights
        self.calendar_calls = 0
        self.inner = MockProvider(today=TODAY)

    def search(self, query):
        return self.inner.search(query)

    def search_with_insights(self, query):
        return self.inner.search(query), self.insights

    def date_prices(self, origin, destination, depart_from, depart_to, *, trip_days=None, **kw):
        self.calendar_calls += 1
        out = []
        for i in range((depart_to - depart_from).days + 1):
            day = depart_from + timedelta(days=i)
            back = day + timedelta(days=trip_days) if trip_days else None
            out.append(DatePrice(day, back, 600.0 if i == self.cheap_day else 1000.0, "BRL"))
        return out

    def close(self):
        pass


class FixedAwards:
    name = "fake"
    programs = frozenset({"smiles", "azul"})

    def __init__(self, awards):
        self._awards = awards
        self.calls = 0

    def search_awards(self, origin, destination, depart_from, depart_to, cabin=None, programs=None):
        self.calls += 1
        return [a for a in self._awards if not programs or a.program in programs]

    def close(self):
        pass


def _award(day, miles, program="smiles", taxes=40.0):
    return AwardOption(
        "fake", program, "GRU", "REC", START + timedelta(days=day), "economy", miles, taxes, "BRL"
    )


def _finder(provider=None, awards=None):
    service = FlightService(provider or CalendarProvider(), cache=OfferCache(":memory:"))
    return DealFinder(service, awards, MilheiroTable())


def test_cash_deal_below_median():
    provider = CalendarProvider(cheap_day=5)
    finder = _finder(provider)
    [scan] = finder.cash_deals("GRU", ["REC"], START, START + timedelta(days=9), trip_days=7)
    assert scan.dates_checked == 10
    assert scan.median_price == 1000
    assert len(scan.deals) == 1
    deal = scan.deals[0]
    assert deal.point.departure_date == START + timedelta(days=5)
    assert deal.point.return_date == START + timedelta(days=12)
    assert deal.discount_pct == pytest.approx(40)
    assert "mediana" in deal.reasons[0]
    assert provider.calendar_calls == 1  # Um pedido para o intervalo todo.


def test_google_insights_add_reasons():
    insights = PriceInsights("BRL", 600, "low", 800, 1200)
    finder = _finder(CalendarProvider(insights=insights))
    [scan] = finder.cash_deals("GRU", ["REC"], START, START + timedelta(days=9))
    reasons = " ".join(scan.deals[0].reasons)
    assert "faixa típica do Google Flights" in reasons
    assert "como baixo" in reasons
    assert scan.to_dict()["google_insights"]["price_level"] == "low"


def test_no_insights_flag():
    insights = PriceInsights("BRL", 600, "low", 800, 1200)
    finder = _finder(CalendarProvider(insights=insights))
    [scan] = finder.cash_deals("GRU", ["REC"], START, START + timedelta(days=9), use_insights=False)
    assert scan.insights is None
    assert len(scan.deals[0].reasons) == 1


def test_no_deal_when_prices_are_flat():
    finder = _finder(CalendarProvider(cheap_day=99))
    [scan] = finder.cash_deals("GRU", ["REC"], START, START + timedelta(days=9))
    assert scan.deals == []


def test_cash_deals_without_calendar_uses_daily_search(service):
    finder = DealFinder(service)
    scans = finder.cash_deals("GRU", ["REC", "LIS"], START, START + timedelta(days=6))
    assert {s.destination for s in scans} == {"REC", "LIS"}
    assert all(s.dates_checked == 7 for s in scans)


def test_cash_deals_validation(service):
    finder = DealFinder(service)
    with pytest.raises(SearchError):
        finder.cash_deals("GRU", ["REC"], START, min_discount_pct=0)
    with pytest.raises(SearchError):
        finder.cash_deals("GRU", [" "], START)
    with pytest.raises(SearchError, match="consultas"):
        finder.cash_deals("GRU", ["REC", "LIS", "EZE"], START, START + timedelta(days=61))


def test_bad_destination_is_reported_not_raised():
    finder = _finder()
    scans = finder.cash_deals("GRU", ["REC", "GRU"], START, START + timedelta(days=4))
    errors = [s for s in scans if s.error]
    assert len(errors) == 1 and errors[0].destination == "GRU"


def test_awards_are_valued_against_cash():
    awards = FixedAwards(
        [_award(0, 30000), _award(1, 30000), _award(2, 30000), _award(5, 10000), _award(3, 70000)]
    )
    finder = _finder(awards=awards)
    result = finder.awards("GRU", "REC", START, START + timedelta(days=9))
    best = result.awards[0]
    assert best.award.miles == 10000
    # Dia 5 custa R$ 600 em dinheiro: (600 - 40) / 10 = R$ 56 por milheiro, 3,5x o padrão.
    assert best.valuation.value_per_milheiro_brl == pytest.approx(56)
    assert "rendem" in best.reasons[0]
    assert any("menos milhas que a mediana" in r for r in best.reasons)
    worst = result.awards[-1]
    assert worst.valuation.verdict == "dinheiro compensa"
    assert worst.reasons == []


def test_award_deals_keep_only_opportunities():
    awards = FixedAwards([_award(0, 30000), _award(5, 10000), _award(3, 70000)])
    finder = _finder(awards=awards)
    result = finder.award_deals("GRU", "REC", START, START + timedelta(days=9))
    assert [a.award.miles for a in result.awards] == [10000, 30000]


def test_awards_are_cached():
    awards = FixedAwards([_award(0, 30000)])
    finder = _finder(awards=awards)
    finder.awards("GRU", "REC", START, START + timedelta(days=9))
    finder.awards("GRU", "REC", START, START + timedelta(days=9))
    assert awards.calls == 1


def test_awards_warn_about_uncovered_program():
    finder = _finder(awards=FixedAwards([_award(0, 30000)]))
    result = finder.awards("GRU", "REC", START, programs=["latam", "smiles"])
    assert any("LATAM Pass" in w for w in result.warnings)


def test_awards_need_provider(service):
    with pytest.raises(SearchError, match="provedor de milhas"):
        DealFinder(service).awards("GRU", "REC", START)


def test_awards_validation():
    finder = _finder(awards=FixedAwards([]))
    with pytest.raises(SearchError):
        finder.awards("GRU", "GRU", START)
    with pytest.raises(SearchError):
        finder.awards("GRU", "REC", START, START - timedelta(days=1))
    with pytest.raises(SearchError):
        finder.awards("GRU", "REC", START, START + timedelta(days=90))


def test_mock_award_provider_end_to_end(service):
    from trip_finder.awards.mock import MockAwardProvider

    finder = DealFinder(service, MockAwardProvider(today=TODAY))
    result = finder.awards("GRU", "REC", START, START + timedelta(days=13))
    assert result.awards
    assert any("simuladas" in w for w in result.warnings)
    data = result.to_dict(limit=3)
    assert len(data["awards"]) <= 3
    assert {"miles", "valuation", "reasons"} <= set(data["awards"][0])


def test_from_env_without_key_has_no_award_provider(monkeypatch):
    monkeypatch.setenv("TRIP_FINDER_AWARD_PROVIDER", "seats_aero")
    finder = DealFinder.from_env()
    assert finder.award_provider is None
    finder.close()
    with pytest.raises(SearchError, match="SEATS_AERO_API_KEY"):
        DealFinder.from_env(award_provider_name="seats_aero")
