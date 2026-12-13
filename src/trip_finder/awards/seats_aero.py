"""Provedor de milhas Seats.aero (https://developers.seats.aero).

Usa a busca em cache da API de parceiros: GET /partnerapi/search, com a chave no
cabeçalho Partner-Authorization. A chave vem de uma assinatura Pro do Seats.aero, que
dá até 1.000 chamadas por dia, para uso não comercial (dez/2026).

O que a fonte cobre, segundo a documentação do Seats.aero (dez/2026):
- Smiles e Azul Fidelidade, além de muitos programas estrangeiros (Aeroplan, Flying
  Blue, United, American e outros).
- LATAM Pass não é coberto. Voos da LATAM podem aparecer por um programa parceiro.
- Os dados vêm do cache do Seats.aero: confira o assento no site do programa antes de
  emitir. `updated_at` diz quando o dado foi lido.

As taxas vêm dos trechos (`AvailabilityTrips`, com include_trips=true). O campo
`TotalTaxes` é inteiro, e a documentação não diz a unidade. O exemplo oficial (9489 AUD
num voo doméstico) indica centavos, então o valor é dividido por 100. Isso é uma
inferência: confira com a primeira resposta real.
"""

from __future__ import annotations

import time
from datetime import date
from typing import Any

import httpx

from ..miles import AwardOption
from ..models import Cabin, SearchError

API_URL = "https://seats.aero"
TAXES_DIVISOR = 100
MAX_PAGES = 4
_PREFIX = {
    Cabin.ECONOMY: "Y",
    Cabin.PREMIUM_ECONOMY: "W",
    Cabin.BUSINESS: "J",
    Cabin.FIRST: "F",
}
_CABIN_PARAM = {
    Cabin.ECONOMY: "economy",
    Cabin.PREMIUM_ECONOMY: "premium",
    Cabin.BUSINESS: "business",
    Cabin.FIRST: "first",
}
# Programas da lista de fontes da documentação (dez/2026).
SOURCES = frozenset(
    {
        "smiles",
        "azul",
        "eurobonus",
        "virginatlantic",
        "aeromexico",
        "american",
        "delta",
        "etihad",
        "united",
        "emirates",
        "aeroplan",
        "alaska",
        "velocity",
        "qantas",
        "connectmiles",
        "flyingblue",
        "jetblue",
        "qatar",
        "turkish",
        "singapore",
        "ethiopian",
        "saudia",
        "finnair",
        "lufthansa",
        "frontier",
        "spirit",
    }
)


def build_params(
    origin: str,
    destination: str,
    depart_from: date,
    depart_to: date,
    cabin: Cabin,
    programs: list[str] | None,
) -> dict[str, str]:
    params = {
        "origin_airport": origin.upper(),
        "destination_airport": destination.upper(),
        "start_date": depart_from.isoformat(),
        "end_date": depart_to.isoformat(),
        "cabins": _CABIN_PARAM[Cabin(cabin)],
        "include_trips": "true",
        "take": "500",
    }
    if programs:
        params["sources"] = ",".join(p.lower() for p in programs)
    return params


def _taxes_for(item: dict[str, Any], cabin: Cabin, miles: int) -> tuple[float | None, str | None]:
    trips = [
        t
        for t in item.get("AvailabilityTrips") or []
        if str(t.get("Cabin", "")).lower() == _CABIN_PARAM[Cabin(cabin)]
        and t.get("TotalTaxes") is not None
    ]
    if not trips:
        return None, None
    same = [t for t in trips if int(t.get("MileageCost") or 0) == miles]
    trip = min(same or trips, key=lambda t: int(t.get("TotalTaxes") or 0))
    return int(trip["TotalTaxes"]) / TAXES_DIVISOR, trip.get("TaxesCurrency") or None


def parse_availability(payload: dict[str, Any], cabin: Cabin) -> list[AwardOption]:
    prefix = _PREFIX[Cabin(cabin)]
    awards = []
    for item in payload.get("data") or []:
        try:
            if not item.get(f"{prefix}Available"):
                continue
            miles = int(str(item[f"{prefix}MileageCost"]).replace(",", ""))
            if miles <= 0:
                continue
            route = item.get("Route") or {}
            taxes, currency = _taxes_for(item, cabin, miles)
            seats = item.get(f"{prefix}RemainingSeats")
            awards.append(
                AwardOption(
                    provider="seats_aero",
                    program=str(item.get("Source") or route.get("Source") or "?").lower(),
                    origin=route["OriginAirport"],
                    destination=route["DestinationAirport"],
                    departure_date=date.fromisoformat(str(item["Date"])[:10]),
                    cabin=Cabin(cabin).value,
                    miles=miles,
                    taxes=taxes,
                    taxes_currency=currency,
                    airlines=str(item.get(f"{prefix}Airlines") or ""),
                    direct=item.get(f"{prefix}Direct"),
                    seats=int(seats) if seats else None,
                    updated_at=item.get("UpdatedAt"),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return awards


class SeatsAeroProvider:
    name = "seats_aero"
    programs: frozenset[str] | None = SOURCES

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = API_URL,
        timeout: float = 60.0,
        max_retries: int = 2,
        transport: httpx.BaseTransport | None = None,
        sleep: Any = time.sleep,
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url,
            timeout=timeout,
            transport=transport,
            headers={
                "Partner-Authorization": api_key,
                "Accept": "application/json",
                "User-Agent": "trip-finder/0.2",
            },
        )
        self._max_retries = max_retries
        self._sleep = sleep

    def close(self) -> None:
        self._client.close()

    def _get(self, params: dict[str, str]) -> dict[str, Any]:
        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.get("/partnerapi/search", params=params)
            except httpx.HTTPError as exc:
                if attempt < self._max_retries:
                    self._sleep(2**attempt)
                    continue
                raise SearchError(
                    f"Falha de rede ao consultar o Seats.aero: {type(exc).__name__}"
                ) from exc
            if response.status_code in (429, 502, 503, 504) and attempt < self._max_retries:
                self._sleep(2**attempt)
                continue
            if response.status_code in (401, 403):
                raise SearchError(
                    f"O Seats.aero recusou a chave ({response.status_code}). Confira "
                    "SEATS_AERO_API_KEY e se a assinatura Pro está ativa."
                )
            if response.status_code == 429:
                raise SearchError("O Seats.aero recusou por limite de chamadas (429).")
            if response.status_code >= 400:
                raise SearchError(
                    f"O Seats.aero devolveu erro {response.status_code}: {response.text[:200]}"
                )
            return response.json()
        raise SearchError("O Seats.aero não respondeu depois de várias tentativas.")

    def search_awards(
        self,
        origin: str,
        destination: str,
        depart_from: date,
        depart_to: date,
        cabin: Cabin = Cabin.ECONOMY,
        programs: list[str] | None = None,
    ) -> list[AwardOption]:
        supported = [p for p in programs or [] if p.lower() in SOURCES]
        if programs and not supported:
            return []
        params = build_params(origin, destination, depart_from, depart_to, cabin, supported)
        awards: list[AwardOption] = []
        seen: set[str] = set()
        skip = 0
        cursor: Any = None
        for _ in range(MAX_PAGES):
            page_params = dict(params)
            if cursor is not None:
                page_params.update({"cursor": str(cursor), "skip": str(skip)})
            payload = self._get(page_params)
            data = payload.get("data") or []
            fresh = [item for item in data if item.get("ID") not in seen]
            seen.update(item.get("ID") for item in fresh)
            awards += parse_availability({"data": fresh}, cabin)
            skip += len(data)
            cursor = payload.get("cursor", cursor)
            if not payload.get("hasMore") or not data:
                break
        return awards
