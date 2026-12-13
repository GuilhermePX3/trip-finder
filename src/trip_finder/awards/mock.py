"""Provedor de milhas mock: assentos e milhas simulados, estáveis e plausíveis.

Não consulta nenhum serviço. As milhas saem da tarifa simulada do provedor mock de
dinheiro, divididas por um milheiro de referência e com uma variação por data, para que
algumas emissões valham mais que o milheiro e outras menos. NÃO são dados reais.
"""

from __future__ import annotations

from datetime import date, timedelta

from .. import airports
from ..miles import AwardOption
from ..models import Cabin, SearchQuery
from ..providers.mock import MockProvider, _rng

_DOMESTIC = ["smiles", "latam", "azul"]
_INTERNATIONAL = ["smiles", "latam", "tap", "flyingblue", "aeroplan"]
_BRAZILIAN = {"smiles", "latam", "azul"}
_REFERENCE_MILHEIRO = {
    "smiles": 16.0,
    "latam": 25.5,
    "azul": 16.0,
    "tap": 50.0,
    "flyingblue": 80.0,
    "aeroplan": 75.0,
}
_AIRLINES = {
    "smiles": "G3",
    "latam": "LA",
    "azul": "AD",
    "tap": "TP",
    "flyingblue": "AF",
    "aeroplan": "TP",
}


class MockAwardProvider:
    name = "mock"
    programs: frozenset[str] | None = frozenset(_REFERENCE_MILHEIRO)

    def __init__(self, today: date | None = None) -> None:
        self._cash = MockProvider(today=today)

    def close(self) -> None:
        pass

    def search_awards(
        self,
        origin: str,
        destination: str,
        depart_from: date,
        depart_to: date,
        cabin: Cabin = Cabin.ECONOMY,
        programs: list[str] | None = None,
    ) -> list[AwardOption]:
        o, d = origin.upper(), destination.upper()
        domestic = airports.country(o) == airports.country(d) == "BR"
        candidates = _DOMESTIC if domestic else _INTERNATIONAL
        if programs:
            wanted = {p.lower() for p in programs}
            candidates = [p for p in candidates if p in wanted]
        awards: list[AwardOption] = []
        day = depart_from
        while day <= depart_to:
            offers = self._cash.search(SearchQuery(o, d, day, cabin=Cabin(cabin)))
            cash = min((offer.price for offer in offers), default=None)
            for program in candidates:
                rng = _rng("award", program, o, d, day.isoformat(), Cabin(cabin).value)
                if cash is None or rng.random() > 0.7:
                    continue
                factor = rng.uniform(0.4, 1.3)
                miles = cash / (_REFERENCE_MILHEIRO[program] / 1000) * factor
                miles = max(500, round(miles / 500) * 500)
                if program in _BRAZILIAN:
                    taxes = rng.uniform(25, 60) if domestic else rng.uniform(250, 900)
                    currency = "BRL"
                else:
                    taxes, currency = rng.uniform(60, 250), "USD"
                awards.append(
                    AwardOption(
                        provider=self.name,
                        program=program,
                        origin=o,
                        destination=d,
                        departure_date=day,
                        cabin=Cabin(cabin).value,
                        miles=miles,
                        taxes=round(taxes, 2),
                        taxes_currency=currency,
                        airlines=_AIRLINES[program],
                        direct=rng.random() < 0.4,
                        seats=rng.randint(1, 9),
                    )
                )
            day += timedelta(days=1)
        return awards
