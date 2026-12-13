"""Modelos de dados da busca de voos."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any

_IATA_RE = re.compile(r"^[A-Z]{3}$")


class Cabin(StrEnum):
    ECONOMY = "economy"
    PREMIUM_ECONOMY = "premium_economy"
    BUSINESS = "business"
    FIRST = "first"


class SearchError(ValueError):
    """Erro de entrada ou de provedor, com mensagem para o usuário."""


def normalize_iata(code: str) -> str:
    value = code.strip().upper()
    if not _IATA_RE.match(value):
        raise SearchError(f"Código IATA inválido: {code!r}. Use 3 letras, por exemplo GRU.")
    return value


@dataclass(frozen=True)
class Passengers:
    adults: int = 1
    children: int = 0
    infants: int = 0

    def __post_init__(self) -> None:
        if self.adults < 1:
            raise SearchError("A busca precisa de pelo menos 1 adulto.")
        if self.children < 0 or self.infants < 0:
            raise SearchError("A quantidade de passageiros não pode ser negativa.")
        if self.infants > self.adults:
            raise SearchError("Cada bebê de colo precisa de 1 adulto.")
        if self.total > 9:
            raise SearchError("O limite é 9 passageiros por busca.")

    @property
    def total(self) -> int:
        return self.adults + self.children + self.infants


@dataclass(frozen=True)
class SearchQuery:
    """Uma busca para uma data de ida (e, opcional, uma data de volta)."""

    origin: str
    destination: str
    departure_date: date
    return_date: date | None = None
    passengers: Passengers = field(default_factory=Passengers)
    cabin: Cabin = Cabin.ECONOMY
    max_stops: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "origin", normalize_iata(self.origin))
        object.__setattr__(self, "destination", normalize_iata(self.destination))
        if self.origin == self.destination:
            raise SearchError("A origem e o destino precisam ser diferentes.")
        if self.return_date and self.return_date < self.departure_date:
            raise SearchError("A data de volta precisa ser igual ou posterior à data de ida.")
        if self.max_stops is not None and self.max_stops < 0:
            raise SearchError("O número máximo de escalas não pode ser negativo.")

    @property
    def round_trip(self) -> bool:
        return self.return_date is not None

    def cache_key(self) -> dict[str, Any]:
        """Chave do cache. Os filtros de preço ficam fora; o provedor não os recebe."""
        return {
            "origin": self.origin,
            "destination": self.destination,
            "departure_date": self.departure_date.isoformat(),
            "return_date": self.return_date.isoformat() if self.return_date else None,
            "passengers": asdict(self.passengers),
            "cabin": self.cabin.value,
            "max_stops": self.max_stops,
        }


@dataclass(frozen=True)
class Segment:
    origin: str
    destination: str
    departing_at: datetime
    arriving_at: datetime
    carrier: str
    flight_number: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "origin": self.origin,
            "destination": self.destination,
            "departing_at": self.departing_at.isoformat(),
            "arriving_at": self.arriving_at.isoformat(),
            "carrier": self.carrier,
            "flight_number": self.flight_number,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Segment:
        return cls(
            origin=data["origin"],
            destination=data["destination"],
            departing_at=datetime.fromisoformat(data["departing_at"]),
            arriving_at=datetime.fromisoformat(data["arriving_at"]),
            carrier=data["carrier"],
            flight_number=data["flight_number"],
        )


@dataclass(frozen=True)
class Leg:
    """Um trecho da viagem (ida ou volta), com 1 ou mais segmentos."""

    segments: tuple[Segment, ...]
    duration_minutes: int

    @property
    def origin(self) -> str:
        return self.segments[0].origin

    @property
    def destination(self) -> str:
        return self.segments[-1].destination

    @property
    def stops(self) -> int:
        return len(self.segments) - 1

    @property
    def departing_at(self) -> datetime:
        return self.segments[0].departing_at

    @property
    def arriving_at(self) -> datetime:
        return self.segments[-1].arriving_at

    def to_dict(self) -> dict[str, Any]:
        return {
            "origin": self.origin,
            "destination": self.destination,
            "departing_at": self.departing_at.isoformat(),
            "arriving_at": self.arriving_at.isoformat(),
            "stops": self.stops,
            "duration_minutes": self.duration_minutes,
            "segments": [s.to_dict() for s in self.segments],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Leg:
        return cls(
            segments=tuple(Segment.from_dict(s) for s in data["segments"]),
            duration_minutes=int(data["duration_minutes"]),
        )


@dataclass(frozen=True)
class Offer:
    """Uma oferta de preço total para todos os passageiros."""

    provider: str
    offer_id: str
    price: float
    currency: str
    airline: str
    legs: tuple[Leg, ...]
    original_price: float | None = None
    original_currency: str | None = None
    link: str | None = None
    note: str | None = None

    @property
    def max_stops(self) -> int:
        return max(leg.stops for leg in self.legs)

    @property
    def total_duration_minutes(self) -> int:
        return sum(leg.duration_minutes for leg in self.legs)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "provider": self.provider,
            "offer_id": self.offer_id,
            "price": round(self.price, 2),
            "currency": self.currency,
            "airline": self.airline,
            "max_stops": self.max_stops,
            "total_duration_minutes": self.total_duration_minutes,
            "legs": [leg.to_dict() for leg in self.legs],
        }
        if self.original_currency and self.original_currency != self.currency:
            data["original_price"] = self.original_price
            data["original_currency"] = self.original_currency
        if self.link:
            data["link"] = self.link
        if self.note:
            data["note"] = self.note
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Offer:
        return cls(
            provider=data["provider"],
            offer_id=data["offer_id"],
            price=float(data["price"]),
            currency=data["currency"],
            airline=data["airline"],
            legs=tuple(Leg.from_dict(leg) for leg in data["legs"]),
            original_price=data.get("original_price"),
            original_currency=data.get("original_currency"),
            link=data.get("link"),
            note=data.get("note"),
        )


@dataclass(frozen=True)
class DatePrice:
    """O menor preço de uma data (ida e, opcional, volta), sem os detalhes do voo."""

    departure_date: date
    return_date: date | None
    price: float
    currency: str
    offer: Offer | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "departure_date": self.departure_date.isoformat(),
            "return_date": self.return_date.isoformat() if self.return_date else None,
            "price": round(self.price, 2),
            "currency": self.currency,
            "cheapest": self.offer.to_dict() if self.offer else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DatePrice:
        return cls(
            departure_date=date.fromisoformat(data["departure_date"]),
            return_date=date.fromisoformat(data["return_date"])
            if data.get("return_date")
            else None,
            price=float(data["price"]),
            currency=data["currency"],
            offer=Offer.from_dict(data["cheapest"]) if data.get("cheapest") else None,
        )


@dataclass(frozen=True)
class PriceInsights:
    """Leitura de preço do Google Flights para uma busca: nível e faixa típica da rota."""

    currency: str
    lowest_price: float | None = None
    price_level: str | None = None  # "low", "typical" ou "high"
    typical_low: float | None = None
    typical_high: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "currency": self.currency,
            "lowest_price": self.lowest_price,
            "price_level": self.price_level,
            "typical_low": self.typical_low,
            "typical_high": self.typical_high,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PriceInsights:
        return cls(
            currency=data["currency"],
            lowest_price=data.get("lowest_price"),
            price_level=data.get("price_level"),
            typical_low=data.get("typical_low"),
            typical_high=data.get("typical_high"),
        )


def parse_date(value: str | date) -> date:
    """Aceita AAAA-MM-DD ou DD/MM/AAAA."""
    if isinstance(value, date):
        return value
    text = value.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise SearchError(f"Data inválida: {value!r}. Use AAAA-MM-DD ou DD/MM/AAAA.")
