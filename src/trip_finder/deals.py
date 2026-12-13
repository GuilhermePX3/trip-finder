"""Oportunidades: datas e destinos bem abaixo do preço habitual, e milhas que rendem mais.

Dinheiro: para cada destino, a ferramenta monta a curva de preços do intervalo (com a
SerpApi, 1 chamada de calendário por destino) e compara cada data com a mediana das datas
consultadas. Quando o provedor tem a leitura de preço do Google Flights, a data mais barata
também é comparada com a faixa típica da rota.

Milhas: cada assento em milhas é comparado com a tarifa em dinheiro do mesmo dia (só ida,
1 adulto, mesma cabine). É oportunidade quando cada milheiro rende bem mais que o valor de
referência do programa, ou quando o programa pede bem menos milhas que o habitual no período.
"""

from __future__ import annotations

import os
import statistics
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from .awards import AwardProvider, create_award_provider
from .cache import OfferCache
from .miles import (
    AwardOption,
    MilesValuation,
    MilheiroTable,
    evaluate,
    parse_milheiro,
    program_label,
)
from .models import (
    Cabin,
    DatePrice,
    Passengers,
    PriceInsights,
    SearchError,
    SearchQuery,
    normalize_iata,
)
from .service import MAX_DATE_SPAN_DAYS, MAX_QUERIES_PER_CALL, FlightService, date_pairs

DEFAULT_MIN_DISCOUNT_PCT = 15.0
DEFAULT_MIN_RATIO = 1.2
DEFAULT_PROMO_PCT = 25.0


def _money(value: float, currency: str) -> str:
    if currency == "BRL":
        text = f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"R$ {text}"
    return f"{currency} {value:,.2f}"


# Dinheiro ------------------------------------------------------------------------------
@dataclass
class CashDeal:
    destination: str
    point: DatePrice
    baseline: float
    baseline_source: str
    discount_pct: float
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "destination": self.destination,
            **self.point.to_dict(),
            "baseline": round(self.baseline, 2),
            "baseline_source": self.baseline_source,
            "discount_pct": round(self.discount_pct, 1),
            "reasons": self.reasons,
        }


@dataclass
class DestinationScan:
    destination: str
    dates_checked: int
    median_price: float | None
    cheapest: DatePrice | None
    insights: PriceInsights | None
    deals: list[CashDeal]
    error: str | None = None

    @property
    def best_discount(self) -> float:
        return max((d.discount_pct for d in self.deals), default=0.0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "destination": self.destination,
            "dates_checked": self.dates_checked,
            "median_price": round(self.median_price, 2) if self.median_price else None,
            "cheapest": self.cheapest.to_dict() if self.cheapest else None,
            "google_insights": self.insights.to_dict() if self.insights else None,
            "deals": [d.to_dict() for d in self.deals],
            "error": self.error,
        }


# Milhas --------------------------------------------------------------------------------
@dataclass
class EvaluatedAward:
    award: AwardOption
    valuation: MilesValuation
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.award.to_dict(),
            "valuation": self.valuation.to_dict(),
            "reasons": self.reasons,
        }


@dataclass
class AwardSearch:
    origin: str
    destination: str
    award_provider: str
    cash_provider: str
    awards: list[EvaluatedAward]
    warnings: list[str] = field(default_factory=list)

    def to_dict(self, limit: int | None = None) -> dict[str, Any]:
        items = self.awards[:limit] if limit else self.awards
        return {
            "origin": self.origin,
            "destination": self.destination,
            "award_provider": self.award_provider,
            "cash_provider": self.cash_provider,
            "currency": "BRL",
            "total_awards": len(self.awards),
            "awards": [a.to_dict() for a in items],
            "warnings": self.warnings,
        }


def _award_sort_key(item: EvaluatedAward) -> tuple[float, float, date]:
    ratio = item.valuation.ratio
    cost = item.valuation.effective_cost_brl
    return (
        -(ratio if ratio is not None else -1.0),
        cost if cost is not None else float("inf"),
        item.award.departure_date,
    )


class DealFinder:
    def __init__(
        self,
        flights: FlightService,
        awards: AwardProvider | None = None,
        milheiro: MilheiroTable | None = None,
    ) -> None:
        self.flights = flights
        self.award_provider = awards
        self.milheiro = milheiro or MilheiroTable()

    @classmethod
    def from_env(
        cls,
        provider_name: str | None = None,
        award_provider_name: str | None = None,
        use_cache: bool = True,
    ) -> DealFinder:
        flights = FlightService.from_env(provider_name, use_cache=use_cache)
        try:
            awards = create_award_provider(award_provider_name)
        except SearchError:
            if award_provider_name:
                flights.close()
                raise
            awards = None  # Sem chave do provedor configurado: só as funções de dinheiro.
        milheiro = MilheiroTable(parse_milheiro(os.environ.get("TRIP_FINDER_MILHEIRO")))
        return cls(flights, awards, milheiro)

    def close(self) -> None:
        self.flights.close()
        if self.award_provider:
            self.award_provider.close()

    @property
    def cache(self) -> OfferCache | None:
        return self.flights.cache

    # Dinheiro --------------------------------------------------------------------------
    def cash_deals(
        self,
        origin: str,
        destinations: list[str],
        depart_from: date,
        depart_to: date | None = None,
        *,
        trip_days: int | None = None,
        passengers: Passengers | None = None,
        cabin: Cabin = Cabin.ECONOMY,
        max_stops: int | None = None,
        min_discount_pct: float = DEFAULT_MIN_DISCOUNT_PCT,
        use_insights: bool = True,
    ) -> list[DestinationScan]:
        if not 0 < min_discount_pct < 100:
            raise SearchError("O desconto mínimo precisa estar entre 0 e 100%.")
        unique = list(dict.fromkeys(normalize_iata(d) for d in destinations if d.strip()))
        if not unique:
            raise SearchError("Informe pelo menos 1 destino.")
        pairs = date_pairs(depart_from, depart_to, trip_days)
        if not self.flights.has_calendar and len(pairs) * len(unique) > MAX_QUERIES_PER_CALL:
            raise SearchError(
                f"A busca geraria {len(pairs) * len(unique)} consultas. O limite é "
                f"{MAX_QUERIES_PER_CALL}: use menos destinos ou um intervalo menor."
            )
        passengers = passengers or Passengers()
        scans = []
        for dest in unique:
            try:
                curve = self.flights.price_curve(
                    origin,
                    dest,
                    depart_from,
                    depart_to,
                    trip_days=trip_days,
                    passengers=passengers,
                    cabin=cabin,
                    max_stops=max_stops,
                )
            except SearchError as exc:
                scans.append(DestinationScan(dest, 0, None, None, None, [], str(exc)))
                continue
            scans.append(
                self._scan(
                    origin,
                    dest,
                    curve,
                    passengers,
                    cabin,
                    max_stops,
                    min_discount_pct,
                    use_insights,
                )
            )
        scans.sort(
            key=lambda s: (
                -s.best_discount,
                s.cheapest.price if s.cheapest else float("inf"),
            )
        )
        return scans

    def _scan(
        self,
        origin: str,
        dest: str,
        curve: list[DatePrice],
        passengers: Passengers,
        cabin: Cabin,
        max_stops: int | None,
        min_discount_pct: float,
        use_insights: bool,
    ) -> DestinationScan:
        cheapest = min(curve, key=lambda p: (p.price, p.departure_date)) if curve else None
        median = statistics.median(p.price for p in curve) if len(curve) >= 3 else None
        deals: dict[tuple[date, date | None], CashDeal] = {}
        if median:
            for point in curve:
                discount = (1 - point.price / median) * 100
                if discount >= min_discount_pct:
                    deals[(point.departure_date, point.return_date)] = CashDeal(
                        dest,
                        point,
                        median,
                        f"mediana das {len(curve)} datas consultadas",
                        discount,
                        [
                            f"{discount:.0f}% abaixo da mediana das {len(curve)} datas "
                            f"({_money(median, point.currency)})"
                        ],
                    )

        insights = None
        if use_insights and cheapest and self.flights.has_insights:
            query = SearchQuery(
                origin,
                dest,
                cheapest.departure_date,
                cheapest.return_date,
                passengers,
                cabin,
                max_stops,
            )
            try:
                insights = self.flights.price_insights(query)
            except SearchError:
                insights = None
        if insights and cheapest:
            reasons = []
            if insights.typical_low and cheapest.price < insights.typical_low:
                low, high = insights.typical_low, insights.typical_high or insights.typical_low
                reasons.append(
                    "abaixo da faixa típica do Google Flights para a rota "
                    f"({_money(low, insights.currency)} a {_money(high, insights.currency)})"
                )
            if insights.price_level == "low":
                reasons.append("o Google Flights classifica o preço desta data como baixo")
            if reasons:
                key = (cheapest.departure_date, cheapest.return_date)
                if key in deals:
                    deals[key].reasons += reasons
                else:
                    baseline = insights.typical_low or cheapest.price
                    discount = max(0.0, (1 - cheapest.price / baseline) * 100)
                    deals[key] = CashDeal(
                        dest,
                        cheapest,
                        baseline,
                        "faixa típica do Google Flights",
                        discount,
                        reasons,
                    )
        ordered = sorted(deals.values(), key=lambda d: (-d.discount_pct, d.point.price))
        return DestinationScan(dest, len(curve), median, cheapest, insights, ordered)

    # Milhas ----------------------------------------------------------------------------
    def _require_awards(self) -> AwardProvider:
        if self.award_provider is None:
            raise SearchError(
                "Nenhum provedor de milhas configurado. Defina TRIP_FINDER_AWARD_PROVIDER "
                "(mock ou seats_aero) e, para o seats_aero, SEATS_AERO_API_KEY."
            )
        return self.award_provider

    def _fetch_awards(
        self,
        provider: AwardProvider,
        origin: str,
        destination: str,
        depart_from: date,
        depart_to: date,
        cabin: Cabin,
        programs: list[str] | None,
    ) -> list[AwardOption]:
        params = {
            "origin": origin,
            "destination": destination,
            "from": depart_from.isoformat(),
            "to": depart_to.isoformat(),
            "cabin": Cabin(cabin).value,
            "programs": sorted(programs or []),
        }
        cached = self.cache.get_json("awards", provider.name, params) if self.cache else None
        if cached is not None:
            return [AwardOption.from_dict(item) for item in cached]
        awards = provider.search_awards(
            origin, destination, depart_from, depart_to, cabin, programs
        )
        if self.cache:
            self.cache.set_json("awards", provider.name, params, [a.to_dict() for a in awards])
        return awards

    def awards(
        self,
        origin: str,
        destination: str,
        depart_from: date,
        depart_to: date | None = None,
        *,
        cabin: Cabin = Cabin.ECONOMY,
        programs: list[str] | None = None,
        milheiro_brl: float | None = None,
        min_ratio: float = DEFAULT_MIN_RATIO,
        promo_pct: float = DEFAULT_PROMO_PCT,
    ) -> AwardSearch:
        """Assentos em milhas no intervalo, cada um comparado com a tarifa em dinheiro."""
        provider = self._require_awards()
        origin, destination = normalize_iata(origin), normalize_iata(destination)
        if origin == destination:
            raise SearchError("A origem e o destino precisam ser diferentes.")
        depart_to = depart_to or depart_from
        if depart_to < depart_from:
            raise SearchError("O fim do intervalo de ida precisa ser igual ou posterior ao início.")
        if (depart_to - depart_from).days + 1 > MAX_DATE_SPAN_DAYS:
            raise SearchError(f"O intervalo de ida pode ter no máximo {MAX_DATE_SPAN_DAYS} dias.")
        if min_ratio <= 0:
            raise SearchError("A razão mínima precisa ser maior que zero.")
        programs = [p.strip().lower() for p in programs or [] if p.strip()] or None

        warnings: list[str] = []
        if programs and provider.programs is not None:
            missing = [p for p in programs if p not in provider.programs]
            for p in missing:
                warnings.append(f"{program_label(p)} não tem dados no provedor {provider.name}.")
        award_list = self._fetch_awards(
            provider, origin, destination, depart_from, depart_to, Cabin(cabin), programs
        )
        if provider.name == "mock":
            warnings.append("Provedor de milhas mock: as milhas e as taxas são simuladas.")

        cash: dict[date, float] = {}
        if award_list:
            try:
                curve = self.flights.price_curve(
                    origin, destination, depart_from, depart_to, cabin=Cabin(cabin)
                )
                cash = {p.departure_date: p.price for p in curve if p.return_date is None}
            except SearchError as exc:
                warnings.append(f"Sem preços em dinheiro para comparar: {exc}")

        by_program: dict[str, list[int]] = {}
        for a in award_list:
            by_program.setdefault(a.program, []).append(a.miles)
        medians = {p: statistics.median(v) for p, v in by_program.items() if len(v) >= 3}

        evaluated = []
        for a in award_list:
            valuation = evaluate(
                program=a.program,
                miles=a.miles,
                taxes=a.taxes,
                taxes_currency=a.taxes_currency,
                cash_price=cash.get(a.departure_date),
                cash_currency=self.flights.currency,
                milheiro=self.milheiro,
                converter=self.flights.converter,
                milheiro_brl=milheiro_brl,
            )
            reasons = []
            ratio = valuation.ratio
            if ratio is not None and ratio >= min_ratio and valuation.value_per_milheiro_brl:
                reasons.append(
                    f"cada 1.000 milhas rendem {_money(valuation.value_per_milheiro_brl, 'BRL')}, "
                    f"{ratio:.1f}x o milheiro de referência".replace(".", ",", 1)
                )
            median = medians.get(a.program)
            if median and a.miles <= median * (1 - promo_pct / 100):
                pct = (1 - a.miles / median) * 100
                reasons.append(
                    f"{pct:.0f}% menos milhas que a mediana do programa no período "
                    f"({int(median):,} milhas)".replace(",", ".")
                )
            evaluated.append(EvaluatedAward(a, valuation, reasons))
        evaluated.sort(key=_award_sort_key)
        if self.flights.provider.name == "mock" and cash:
            warnings.append("Provedor de dinheiro mock: os preços de comparação são simulados.")
        return AwardSearch(
            origin, destination, provider.name, self.flights.provider.name, evaluated, warnings
        )

    def award_deals(self, *args: Any, **kwargs: Any) -> AwardSearch:
        """Como `awards`, mas só com as emissões que são oportunidade."""
        result = self.awards(*args, **kwargs)
        result.awards = [a for a in result.awards if a.reasons]
        return result
