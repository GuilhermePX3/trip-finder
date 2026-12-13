"""Provedor Duffel (https://duffel.com/docs/api).

Usa POST /air/offer_requests?return_offers=true, que cria a busca e devolve as ofertas
na mesma resposta. Com um token de teste (duffel_test_...), a Duffel devolve só ofertas
da companhia fictícia "Duffel Airways", com preços que não são reais.
"""

from __future__ import annotations

import re
import time
from datetime import datetime
from typing import Any

import httpx

from ..models import Cabin, Leg, Offer, SearchError, SearchQuery, Segment

API_URL = "https://api.duffel.com"
API_VERSION = "v2"
CHILD_DEFAULT_AGE = 10
_DURATION_RE = re.compile(
    r"^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:\d+S)?)?$"
)


def parse_duration(value: str | None) -> int | None:
    """Converte uma duração ISO 8601 (ex.: "P1DT2H30M") em minutos."""
    if not value:
        return None
    match = _DURATION_RE.match(value)
    if not match:
        return None
    parts = {k: int(v) for k, v in match.groupdict(default="0").items()}
    return parts["days"] * 1440 + parts["hours"] * 60 + parts["minutes"]


def build_request_body(query: SearchQuery) -> dict[str, Any]:
    slices = [
        {
            "origin": query.origin,
            "destination": query.destination,
            "departure_date": query.departure_date.isoformat(),
        }
    ]
    if query.return_date:
        slices.append(
            {
                "origin": query.destination,
                "destination": query.origin,
                "departure_date": query.return_date.isoformat(),
            }
        )
    pax = query.passengers
    passengers: list[dict[str, Any]] = [{"type": "adult"} for _ in range(pax.adults)]
    passengers += [{"age": CHILD_DEFAULT_AGE} for _ in range(pax.children)]
    passengers += [{"type": "infant_without_seat"} for _ in range(pax.infants)]
    # A Duffel usa max_connections=1 quando o campo falta. Sem filtro, peça até 2.
    max_connections = 2 if query.max_stops is None else min(query.max_stops, 2)
    return {
        "data": {
            "slices": slices,
            "passengers": passengers,
            "cabin_class": Cabin(query.cabin).value,
            "max_connections": max_connections,
        }
    }


def _parse_dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _parse_offer(raw: dict[str, Any]) -> Offer:
    if not raw.get("slices"):
        raise ValueError("oferta sem trechos")
    legs = []
    for raw_slice in raw["slices"]:
        segments = tuple(
            Segment(
                origin=seg["origin"]["iata_code"],
                destination=seg["destination"]["iata_code"],
                departing_at=_parse_dt(seg["departing_at"]),
                arriving_at=_parse_dt(seg["arriving_at"]),
                carrier=(seg.get("marketing_carrier") or {}).get("iata_code") or "",
                flight_number=str(seg.get("marketing_carrier_flight_number") or ""),
            )
            for seg in raw_slice["segments"]
        )
        if not segments:
            raise ValueError("trecho sem segmentos")
        duration = parse_duration(raw_slice.get("duration"))
        if duration is None:
            # Sem fuso nas datas locais, esta conta é só uma aproximação.
            delta = segments[-1].arriving_at - segments[0].departing_at
            duration = int(delta.total_seconds() // 60)
        legs.append(Leg(segments, duration))
    owner = raw.get("owner") or {}
    return Offer(
        provider="duffel",
        offer_id=raw["id"],
        price=float(raw["total_amount"]),
        currency=raw["total_currency"],
        airline=owner.get("name") or owner.get("iata_code") or "?",
        legs=tuple(legs),
    )


def parse_offers(payload: dict[str, Any]) -> list[Offer]:
    offers = []
    for raw in (payload.get("data") or {}).get("offers") or []:
        try:
            offers.append(_parse_offer(raw))
        except (KeyError, TypeError, ValueError, IndexError):
            continue  # Ignora uma oferta malformada; as outras continuam válidas.
    return offers


def _error_message(response: httpx.Response) -> str:
    try:
        errors = response.json().get("errors") or []
    except ValueError:
        errors = []
    detail = "; ".join(e.get("message") or e.get("title") or "" for e in errors if e)
    return detail or response.text[:300]


class DuffelProvider:
    name = "duffel"

    def __init__(
        self,
        access_token: str,
        *,
        base_url: str = API_URL,
        timeout: float = 60.0,
        supplier_timeout_ms: int = 20000,
        max_retries: int = 3,
        transport: httpx.BaseTransport | None = None,
        sleep: Any = time.sleep,
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url,
            timeout=timeout,
            transport=transport,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Duffel-Version": API_VERSION,
                "Accept": "application/json",
                "Accept-Encoding": "gzip",
                "Content-Type": "application/json",
                "User-Agent": "trip-finder/0.1",
            },
        )
        self._supplier_timeout_ms = supplier_timeout_ms
        self._max_retries = max_retries
        self._sleep = sleep

    def close(self) -> None:
        self._client.close()

    def search(self, query: SearchQuery) -> list[Offer]:
        body = build_request_body(query)
        params = {"return_offers": "true", "supplier_timeout": str(self._supplier_timeout_ms)}
        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.post("/air/offer_requests", params=params, json=body)
            except httpx.HTTPError as exc:
                if attempt < self._max_retries:
                    self._sleep(2**attempt)
                    continue
                raise SearchError(f"Falha de rede ao consultar a Duffel: {exc}") from exc
            if response.status_code in (429, 502, 503, 504) and attempt < self._max_retries:
                wait = response.headers.get("retry-after")
                self._sleep(float(wait) if wait and wait.isdigit() else 2**attempt)
                continue
            if response.status_code == 401:
                raise SearchError("A Duffel recusou o token (401). Confira DUFFEL_ACCESS_TOKEN.")
            if response.status_code >= 400:
                raise SearchError(
                    f"A Duffel devolveu erro {response.status_code}: {_error_message(response)}"
                )
            return parse_offers(response.json())
        raise SearchError("A Duffel não respondeu depois de várias tentativas.")
