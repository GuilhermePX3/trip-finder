"""Provedor Google Flights pela SerpApi (https://serpapi.com/google-flights-api).

Duas chamadas da SerpApi são usadas:

- `engine=google_flights`: as ofertas de uma data, mais a leitura de preço do Google
  (`price_insights`: nível do preço e faixa típica da rota).
- `engine=google_flights_calendar`: o menor preço de cada dia de um intervalo, numa
  chamada só. É o que a busca de oportunidades usa para varrer um mês gastando 1 busca.

Cada chamada que não vem do cache da SerpApi conta 1 busca do plano. Buscas em cache, com
erro ou sem resultado não contam, segundo a página de preços da SerpApi (dez/2026).

Ida e volta: o Google Flights devolve primeiro as opções de ida, já com o preço total de
ida e volta. Os horários da volta exigem outra chamada por opção, então a oferta traz só
o trecho de ida e uma nota dizendo isso.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import replace
from datetime import date, datetime
from typing import Any

import httpx

from ..models import (
    Cabin,
    DatePrice,
    Leg,
    Offer,
    Passengers,
    PriceInsights,
    SearchError,
    SearchQuery,
    Segment,
)

API_URL = "https://serpapi.com"
_TRAVEL_CLASS = {
    Cabin.ECONOMY: "1",
    Cabin.PREMIUM_ECONOMY: "2",
    Cabin.BUSINESS: "3",
    Cabin.FIRST: "4",
}
ROUND_TRIP_NOTE = (
    "Preço total de ida e volta. Os horários da volta aparecem no Google Flights (link)."
)


def stops_param(max_stops: int | None) -> str | None:
    """Converte o máximo de escalas no filtro `stops` da SerpApi."""
    if max_stops is None:
        return None  # 0 = qualquer número; é o padrão, não precisa mandar.
    return {0: "1", 1: "2"}.get(max_stops, "3")


def _passenger_params(passengers: Passengers) -> dict[str, str]:
    params = {"adults": str(passengers.adults)}
    if passengers.children:
        params["children"] = str(passengers.children)
    if passengers.infants:
        params["infants_on_lap"] = str(passengers.infants)
    return params


def build_params(query: SearchQuery, *, currency: str, gl: str, hl: str | None) -> dict[str, str]:
    params = {
        "engine": "google_flights",
        "departure_id": query.origin,
        "arrival_id": query.destination,
        "outbound_date": query.departure_date.isoformat(),
        "type": "1" if query.round_trip else "2",
        "travel_class": _TRAVEL_CLASS[Cabin(query.cabin)],
        "currency": currency,
        "gl": gl,
        **_passenger_params(query.passengers),
    }
    if query.return_date:
        params["return_date"] = query.return_date.isoformat()
    stops = stops_param(query.max_stops)
    if stops:
        params["stops"] = stops
    if hl:
        params["hl"] = hl
    return params


def build_calendar_params(
    origin: str,
    destination: str,
    depart_from: date,
    depart_to: date,
    *,
    trip_days: int | None,
    passengers: Passengers,
    cabin: Cabin,
    max_stops: int | None,
    currency: str,
    gl: str,
    hl: str | None,
) -> dict[str, str]:
    params = {
        "engine": "google_flights_calendar",
        "departure_id": origin,
        "arrival_id": destination,
        "date_range_start": depart_from.isoformat(),
        "date_range_end": depart_to.isoformat(),
        "type": "2" if trip_days is None else "1",
        "travel_class": _TRAVEL_CLASS[Cabin(cabin)],
        "currency": currency,
        "gl": gl,
        **_passenger_params(passengers),
    }
    if trip_days is not None:
        params["round_trip_days"] = str(trip_days)
    stops = stops_param(max_stops)
    if stops:
        params["stops"] = stops
    if hl:
        params["hl"] = hl
    return params


def _parse_time(value: str) -> datetime:
    return datetime.strptime(value.strip(), "%Y-%m-%d %H:%M")


def _split_flight_number(value: str, fallback: str) -> tuple[str, str]:
    """ "LA 8084" vira ("LA", "8084")."""
    parts = (value or "").split()
    if len(parts) >= 2:
        return parts[0], "".join(parts[1:])
    return fallback, value or ""


def _parse_itinerary(raw: dict[str, Any], query: SearchQuery, currency: str) -> Offer:
    flights = raw["flights"]
    if not flights:
        raise ValueError("itinerário sem voos")
    if raw.get("price") is None:
        raise ValueError("itinerário sem preço")
    segments = []
    for f in flights:
        carrier, number = _split_flight_number(f.get("flight_number", ""), f.get("airline", ""))
        segments.append(
            Segment(
                origin=f["departure_airport"]["id"],
                destination=f["arrival_airport"]["id"],
                departing_at=_parse_time(f["departure_airport"]["time"]),
                arriving_at=_parse_time(f["arrival_airport"]["time"]),
                carrier=carrier,
                flight_number=number,
            )
        )
    duration = raw.get("total_duration")
    if duration is None:
        duration = sum(int(f.get("duration") or 0) for f in flights) + sum(
            int(lay.get("duration") or 0) for lay in raw.get("layovers") or []
        )
    airlines = list(dict.fromkeys(f.get("airline") or "?" for f in flights))
    token = raw.get("booking_token") or raw.get("departure_token") or repr(segments)
    return Offer(
        provider="serpapi",
        offer_id="gf_" + hashlib.sha256(token.encode()).hexdigest()[:16],
        price=float(raw["price"]),
        currency=currency,
        airline=" + ".join(airlines),
        legs=(Leg(tuple(segments), int(duration)),),
        note=ROUND_TRIP_NOTE if query.round_trip else None,
    )


def parse_offers(payload: dict[str, Any], query: SearchQuery, currency: str) -> list[Offer]:
    link = (payload.get("search_metadata") or {}).get("google_flights_url")
    offers: list[Offer] = []
    seen: set[str] = set()
    for raw in [*(payload.get("best_flights") or []), *(payload.get("other_flights") or [])]:
        try:
            offer = _parse_itinerary(raw, query, currency)
        except (KeyError, TypeError, ValueError, IndexError):
            continue  # Ignora um itinerário malformado; os outros continuam válidos.
        if offer.offer_id in seen:
            continue
        seen.add(offer.offer_id)
        if link:
            offer = replace(offer, link=link)
        offers.append(offer)
    return offers


def parse_insights(payload: dict[str, Any], currency: str) -> PriceInsights | None:
    raw = payload.get("price_insights")
    if not raw:
        return None
    typical = raw.get("typical_price_range") or []
    return PriceInsights(
        currency=currency,
        lowest_price=float(raw["lowest_price"]) if raw.get("lowest_price") is not None else None,
        price_level=raw.get("price_level"),
        typical_low=float(typical[0]) if len(typical) >= 1 else None,
        typical_high=float(typical[1]) if len(typical) >= 2 else None,
    )


def parse_calendar(payload: dict[str, Any], currency: str) -> list[DatePrice]:
    prices = []
    for item in payload.get("prices") or []:
        try:
            back = item.get("return_date")
            prices.append(
                DatePrice(
                    departure_date=date.fromisoformat(item["outbound_date"]),
                    return_date=date.fromisoformat(back) if back else None,
                    price=float(item["price"]),
                    currency=currency,
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    prices.sort(key=lambda p: (p.departure_date, p.return_date or p.departure_date))
    return prices


def _is_empty_result(message: str) -> bool:
    text = message.lower()
    return "hasn't returned any results" in text or "no results" in text


class SerpApiProvider:
    name = "serpapi"

    def __init__(
        self,
        api_key: str,
        *,
        currency: str = "BRL",
        gl: str = "br",
        hl: str | None = None,
        base_url: str = API_URL,
        timeout: float = 90.0,
        max_retries: int = 2,
        transport: httpx.BaseTransport | None = None,
        sleep: Any = time.sleep,
    ) -> None:
        self._api_key = api_key
        self.currency = currency.upper()
        self._gl = gl
        self._hl = hl
        self._client = httpx.Client(
            base_url=base_url,
            timeout=timeout,
            transport=transport,
            headers={"Accept": "application/json", "User-Agent": "trip-finder/0.2"},
        )
        self._max_retries = max_retries
        self._sleep = sleep

    def close(self) -> None:
        self._client.close()

    def _get(self, params: dict[str, str]) -> dict[str, Any]:
        full = {**params, "api_key": self._api_key, "output": "json"}
        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.get("/search", params=full)
            except httpx.HTTPError as exc:
                if attempt < self._max_retries:
                    self._sleep(2**attempt)
                    continue
                raise SearchError(
                    f"Falha de rede ao consultar a SerpApi: {type(exc).__name__}"
                ) from exc
            if response.status_code in (500, 502, 503, 504) and attempt < self._max_retries:
                self._sleep(2**attempt)
                continue
            try:
                payload = response.json()
            except ValueError:
                payload = {}
            message = str(payload.get("error") or "")
            if response.status_code == 401:
                raise SearchError("A SerpApi recusou a chave (401). Confira SERPAPI_API_KEY.")
            if response.status_code == 429:
                raise SearchError(
                    "A SerpApi recusou a busca por limite (429): as buscas do mês podem ter "
                    "acabado. Veja o uso em https://serpapi.com/manage-api-key."
                )
            if message and _is_empty_result(message):
                return {}
            if response.status_code >= 400 or message:
                detail = message or response.text[:200]
                raise SearchError(f"A SerpApi devolveu erro {response.status_code}: {detail}")
            return payload
        raise SearchError("A SerpApi não respondeu depois de várias tentativas.")

    # Interface de provedor ---------------------------------------------------------------
    def search_with_insights(self, query: SearchQuery) -> tuple[list[Offer], PriceInsights | None]:
        payload = self._get(build_params(query, currency=self.currency, gl=self._gl, hl=self._hl))
        return parse_offers(payload, query, self.currency), parse_insights(payload, self.currency)

    def search(self, query: SearchQuery) -> list[Offer]:
        return self.search_with_insights(query)[0]

    def date_prices(
        self,
        origin: str,
        destination: str,
        depart_from: date,
        depart_to: date,
        *,
        trip_days: int | None = None,
        passengers: Passengers | None = None,
        cabin: Cabin = Cabin.ECONOMY,
        max_stops: int | None = None,
    ) -> list[DatePrice]:
        params = build_calendar_params(
            origin,
            destination,
            depart_from,
            depart_to,
            trip_days=trip_days,
            passengers=passengers or Passengers(),
            cabin=cabin,
            max_stops=max_stops,
            currency=self.currency,
            gl=self._gl,
            hl=self._hl,
        )
        prices = parse_calendar(self._get(params), self.currency)
        return [p for p in prices if depart_from <= p.departure_date <= depart_to]
