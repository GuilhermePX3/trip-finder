"""Provedor mock: preços sintéticos, mas plausíveis e estáveis.

O mock não consulta nenhum serviço. O mesmo pedido gera sempre o mesmo resultado.
O preço depende da distância, do mês, do dia da semana, da antecedência, da cabine,
dos passageiros e do número de escalas. Use o mock para testar e demonstrar a ferramenta.
Os horários ignoram fusos: a chegada é a partida mais a duração, no horário da origem.
Os preços NÃO são reais.
"""

from __future__ import annotations

import hashlib
import random
from datetime import date, datetime, timedelta
from itertools import pairwise

from .. import airports
from ..models import Cabin, Leg, Offer, SearchQuery, Segment

_DOMESTIC_BR = [
    ("LA", "LATAM", ["GRU", "BSB"]),
    ("G3", "GOL", ["GRU", "BSB", "GIG"]),
    ("AD", "Azul", ["VCP", "CNF", "REC"]),
]
_INTERNATIONAL = [
    ("LA", "LATAM", ["GRU", "LIM", "SCL"]),
    ("TP", "TAP Air Portugal", ["LIS", "OPO"]),
    ("IB", "Iberia", ["MAD"]),
    ("AF", "Air France", ["CDG"]),
    ("KL", "KLM", ["AMS"]),
    ("AA", "American Airlines", ["MIA", "JFK"]),
    ("CM", "Copa Airlines", ["PTY"]),
    ("AV", "Avianca", ["BOG"]),
    ("AR", "Aerolíneas Argentinas", ["AEP", "EZE"]),
    ("EK", "Emirates", ["DXB"]),
    ("QR", "Qatar Airways", ["DOH"]),
    ("TK", "Turkish Airlines", ["IST"]),
]
_CABIN_FACTOR = {
    Cabin.ECONOMY: 1.0,
    Cabin.PREMIUM_ECONOMY: 1.6,
    Cabin.BUSINESS: 3.2,
    Cabin.FIRST: 5.0,
}
_HIGH_SEASON = {1: 1.22, 2: 1.05, 7: 1.18, 12: 1.30}
_WEEKDAY = {0: 1.02, 1: 0.90, 2: 0.88, 3: 0.97, 4: 1.12, 5: 0.95, 6: 1.10}


def _rng(*parts: object) -> random.Random:
    digest = hashlib.sha256("|".join(map(str, parts)).encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


class MockProvider:
    name = "mock"
    currency = "BRL"

    def __init__(self, today: date | None = None) -> None:
        self._today = today

    @property
    def today(self) -> date:
        return self._today or date.today()

    def close(self) -> None:
        pass

    # Preço base de 1 adulto, ida, classe econômica, voo direto.
    def _base_fare(self, origin: str, destination: str) -> float:
        km = airports.distance_km(origin, destination)
        domestic = airports.country(origin) == airports.country(destination) == "BR"
        return 140 + 0.42 * km if domestic else 650 + 0.36 * km

    def _date_factor(self, origin: str, destination: str, day: date) -> float:
        factor = _HIGH_SEASON.get(day.month, 1.0) * _WEEKDAY[day.weekday()]
        advance = (day - self.today).days
        if advance < 7:
            factor *= 1.55
        elif advance < 21:
            factor *= 1.25
        elif advance < 45:
            factor *= 1.08
        # Variação diária estável, para o "dia mais barato" ter sentido.
        factor *= _rng("day", origin, destination, day.isoformat()).uniform(0.85, 1.15)
        return factor

    def _airlines(self, origin: str, destination: str) -> list[tuple[str, str, list[str]]]:
        domestic = airports.country(origin) == airports.country(destination) == "BR"
        return _DOMESTIC_BR if domestic else _INTERNATIONAL

    @staticmethod
    def _detour(origin: str, hub: str, destination: str) -> float:
        direct = max(airports.distance_km(origin, destination), 1.0)
        via = airports.distance_km(origin, hub) + airports.distance_km(hub, destination)
        return via / direct

    def _routes(self, origin: str, destination: str) -> list[tuple[str, str, list[list[str]]]]:
        """Companhias com rota plausível e os caminhos possíveis (lista de conexões)."""
        routes = []
        known = airports.get(origin) is not None and airports.get(destination) is not None
        for code, airline, hubs in self._airlines(origin, destination):
            at_endpoint = origin in hubs or destination in hubs
            others = sorted(
                (h for h in hubs if h not in (origin, destination)),
                key=lambda h: self._detour(origin, h, destination),
            )
            good = [h for h in others if self._detour(origin, h, destination) < 1.35]
            paths: list[list[str]] = []
            if at_endpoint:
                paths.append([])
            paths += [[h] for h in good]
            if len(good) >= 2:
                pair = sorted(good[:2], key=lambda h: airports.distance_km(origin, h))
                if self._detour(origin, pair[0], pair[1]) < 1.6:
                    paths.append(pair)
            if not known and not paths and others:
                paths.append([others[0]])
            if paths:
                routes.append((code, airline, paths))
        if not routes:  # Rota sem companhia plausível: usa conexões genéricas.
            routes = [("XX", "Mock Air", [["PTY"], ["LIS"], ["MAD"]])]
        return routes

    def _leg(self, rng: random.Random, points: list[str], day: date, carrier: str) -> Leg:
        start = datetime(
            day.year,
            day.month,
            day.day,
            rng.choice([6, 8, 10, 13, 16, 19, 22]),
            rng.choice([0, 15, 30, 45]),
        )
        segments = []
        current = start
        for a, b in pairwise(points):
            minutes = int(airports.distance_km(a, b) / 820 * 60) + 35
            arrive = current + timedelta(minutes=minutes)
            segments.append(Segment(a, b, current, arrive, carrier, f"{rng.randint(100, 9899)}"))
            current = arrive + timedelta(minutes=rng.choice([75, 110, 150, 210, 280]))
        duration = int((segments[-1].arriving_at - start).total_seconds() // 60)
        return Leg(tuple(segments), duration)

    def search(self, query: SearchQuery) -> list[Offer]:
        o, d = query.origin, query.destination
        rng = _rng("offers", *query.cache_key().values())
        pax = query.passengers
        pax_factor = pax.adults + 0.75 * pax.children + 0.10 * pax.infants
        cabin = _CABIN_FACTOR[query.cabin]
        out_factor = self._date_factor(o, d, query.departure_date)
        back_factor = self._date_factor(d, o, query.return_date) if query.return_date else 0.0
        routes = self._routes(o, d)

        offers: list[Offer] = []
        for idx in range(rng.randint(4, 9)):
            code, airline, paths = rng.choice(routes)
            via = rng.choice(paths)
            stops = len(via)
            if query.max_stops is not None and stops > query.max_stops:
                continue
            stop_factor = {0: 1.15, 1: 1.0, 2: 0.86}[stops]
            noise = rng.uniform(0.92, 1.12)
            fare = self._base_fare(o, d) * stop_factor * noise * cabin
            price = fare * out_factor
            legs = [self._leg(rng, [o, *via, d], query.departure_date, code)]
            if query.return_date:
                price += fare * back_factor * 0.92
                legs.append(self._leg(rng, [d, *reversed(via), o], query.return_date, code))
            offers.append(
                Offer(
                    provider=self.name,
                    offer_id=f"mock_{o}{d}_{query.departure_date:%Y%m%d}_{idx}",
                    price=round(price * pax_factor, 2),
                    currency=self.currency,
                    airline=airline,
                    legs=tuple(legs),
                )
            )
        return offers
