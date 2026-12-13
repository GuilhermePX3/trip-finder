"""Regras de busca: cache, conversão, filtros, ordenação e buscas por intervalo."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from dotenv import find_dotenv, load_dotenv

from .cache import OfferCache, default_cache_path
from .fx import CurrencyConverter, parse_rates
from .models import Cabin, Offer, Passengers, SearchError, SearchQuery
from .providers import Provider, create_provider

MAX_DATE_SPAN_DAYS = 62
MAX_QUERIES_PER_CALL = 150


@dataclass
class SearchResult:
    query: SearchQuery
    offers: list[Offer]
    currency: str
    provider: str
    from_cache: bool = False

    def to_dict(self, limit: int | None = None) -> dict[str, Any]:
        offers = self.offers[:limit] if limit else self.offers
        return {
            "provider": self.provider,
            "currency": self.currency,
            "from_cache": self.from_cache,
            "query": self.query.cache_key(),
            "total_offers": len(self.offers),
            "offers": [o.to_dict() for o in offers],
        }


@dataclass
class DateOption:
    departure_date: date
    return_date: date | None
    cheapest: Offer | None
    offers_found: int = 0
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "departure_date": self.departure_date.isoformat(),
            "return_date": self.return_date.isoformat() if self.return_date else None,
            "price": round(self.cheapest.price, 2) if self.cheapest else None,
            "offers_found": self.offers_found,
            "cheapest": self.cheapest.to_dict() if self.cheapest else None,
            "error": self.error,
        }


@dataclass
class DestinationOption:
    destination: str
    best: DateOption | None
    dates_checked: int
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        best = self.best.to_dict() if self.best and self.best.cheapest else None
        return {
            "destination": self.destination,
            "price": best["price"] if best else None,
            "departure_date": best["departure_date"] if best else None,
            "return_date": best["return_date"] if best else None,
            "dates_checked": self.dates_checked,
            "cheapest": best["cheapest"] if best else None,
            "errors": self.errors,
        }


def _sort_key(offer: Offer) -> tuple[float, int, int]:
    return (offer.price, offer.max_stops, offer.total_duration_minutes)


def _price_key(option: DateOption) -> tuple[float, date]:
    price = option.cheapest.price if option.cheapest else float("inf")
    return (price, option.departure_date)


def date_pairs(
    depart_from: date,
    depart_to: date | None = None,
    trip_days: int | None = None,
    trip_days_max: int | None = None,
) -> list[tuple[date, date | None]]:
    """Lista as combinações (ida, volta) de um intervalo flexível."""
    depart_to = depart_to or depart_from
    if depart_to < depart_from:
        raise SearchError("O fim do intervalo de ida precisa ser igual ou posterior ao início.")
    span = (depart_to - depart_from).days + 1
    if span > MAX_DATE_SPAN_DAYS:
        raise SearchError(f"O intervalo de ida pode ter no máximo {MAX_DATE_SPAN_DAYS} dias.")
    if trip_days_max is not None and trip_days is None:
        raise SearchError("Informe trip_days junto com trip_days_max.")
    if trip_days is not None and trip_days < 0:
        raise SearchError("A duração da viagem não pode ser negativa.")
    if trip_days_max is not None and trip_days is not None and trip_days_max < trip_days:
        raise SearchError("trip_days_max precisa ser maior ou igual a trip_days.")

    durations: list[int | None]
    if trip_days is None:
        durations = [None]
    else:
        durations = list(range(trip_days, (trip_days_max or trip_days) + 1))
    pairs = []
    for offset in range(span):
        out = depart_from + timedelta(days=offset)
        for nights in durations:
            pairs.append((out, out + timedelta(days=nights) if nights is not None else None))
    if len(pairs) > MAX_QUERIES_PER_CALL:
        raise SearchError(
            f"A busca geraria {len(pairs)} consultas. O limite é {MAX_QUERIES_PER_CALL}: "
            "reduza o intervalo de datas ou a faixa de duração."
        )
    return pairs


class FlightService:
    def __init__(
        self,
        provider: Provider,
        cache: OfferCache | None = None,
        converter: CurrencyConverter | None = None,
        currency: str = "BRL",
        max_workers: int = 4,
    ) -> None:
        self.provider = provider
        self.cache = cache
        self.converter = converter or CurrencyConverter()
        self.currency = currency.upper()
        self.max_workers = max(1, max_workers)

    @classmethod
    def from_env(cls, provider_name: str | None = None, use_cache: bool = True) -> FlightService:
        load_dotenv(find_dotenv(usecwd=True))
        cache = None
        ttl = int(os.environ.get("TRIP_FINDER_CACHE_TTL", "3600"))
        if use_cache and ttl > 0:
            path = os.environ.get("TRIP_FINDER_CACHE_PATH") or default_cache_path()
            cache = OfferCache(path, ttl_seconds=ttl)
        return cls(
            provider=create_provider(provider_name),
            cache=cache,
            converter=CurrencyConverter(parse_rates(os.environ.get("TRIP_FINDER_FX_RATES"))),
            currency=os.environ.get("TRIP_FINDER_CURRENCY", "BRL"),
            max_workers=int(os.environ.get("TRIP_FINDER_MAX_WORKERS", "4")),
        )

    def close(self) -> None:
        self.provider.close()
        if self.cache:
            self.cache.close()

    # Busca simples ---------------------------------------------------------------------
    def _raw_offers(self, query: SearchQuery) -> tuple[list[Offer], bool]:
        if self.cache:
            cached = self.cache.get(self.provider.name, query)
            if cached is not None:
                return cached, True
        offers = self.provider.search(query)
        if self.cache:
            self.cache.set(self.provider.name, query, offers)
        return offers, False

    def search(self, query: SearchQuery, max_price: float | None = None) -> SearchResult:
        raw, from_cache = self._raw_offers(query)
        offers = [self.converter.convert_offer(o, self.currency) for o in raw]
        if query.max_stops is not None:
            offers = [o for o in offers if o.max_stops <= query.max_stops]
        if max_price is not None:
            offers = [o for o in offers if o.price <= max_price]
        offers.sort(key=_sort_key)
        return SearchResult(query, offers, self.currency, self.provider.name, from_cache)

    # Datas flexíveis -------------------------------------------------------------------
    def cheapest_dates(
        self,
        origin: str,
        destination: str,
        depart_from: date,
        depart_to: date | None = None,
        *,
        trip_days: int | None = None,
        trip_days_max: int | None = None,
        passengers: Passengers | None = None,
        cabin: Cabin = Cabin.ECONOMY,
        max_stops: int | None = None,
        max_price: float | None = None,
    ) -> list[DateOption]:
        pairs = date_pairs(depart_from, depart_to, trip_days, trip_days_max)
        passengers = passengers or Passengers()
        queries = [
            SearchQuery(origin, destination, out, back, passengers, cabin, max_stops)
            for out, back in pairs
        ]

        def run(query: SearchQuery) -> DateOption:
            try:
                result = self.search(query, max_price=max_price)
            except SearchError as exc:
                return DateOption(query.departure_date, query.return_date, None, 0, str(exc))
            best = result.offers[0] if result.offers else None
            return DateOption(query.departure_date, query.return_date, best, len(result.offers))

        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            options = list(pool.map(run, queries))
        options.sort(key=_price_key)
        return options

    # Vários destinos -------------------------------------------------------------------
    def compare_destinations(
        self,
        origin: str,
        destinations: list[str],
        depart_from: date,
        depart_to: date | None = None,
        **kwargs: Any,
    ) -> list[DestinationOption]:
        unique = list(dict.fromkeys(d.strip().upper() for d in destinations if d.strip()))
        if not unique:
            raise SearchError("Informe pelo menos 1 destino.")
        pairs = date_pairs(
            depart_from, depart_to, kwargs.get("trip_days"), kwargs.get("trip_days_max")
        )
        if len(pairs) * len(unique) > MAX_QUERIES_PER_CALL:
            raise SearchError(
                f"A comparação geraria {len(pairs) * len(unique)} consultas. O limite é "
                f"{MAX_QUERIES_PER_CALL}: use menos destinos ou um intervalo menor."
            )
        results = []
        for dest in unique:
            try:
                options = self.cheapest_dates(origin, dest, depart_from, depart_to, **kwargs)
            except SearchError as exc:
                results.append(DestinationOption(dest, None, 0, [str(exc)]))
                continue
            best = options[0] if options and options[0].cheapest else None
            errors = sorted({o.error for o in options if o.error})
            results.append(DestinationOption(dest, best, len(options), errors))
        results.sort(
            key=lambda r: r.best.cheapest.price if r.best and r.best.cheapest else float("inf")
        )
        return results
