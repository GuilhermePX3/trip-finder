"""Milhas: programas, valor do milheiro e a conta milhas contra dinheiro.

Valor do milheiro: quanto 1.000 milhas de um programa valem para você. Pode ser o preço que
você pagou por elas ou o que conseguiria receber vendendo. Não há fonte pública com API e
termos que permitam consulta automática, então o valor vem de uma tabela local:

- padrão: médias publicadas pelo site Cartões e Viagens em 03/06/2026 (só como ponto de
  partida, confira antes de decidir);
- configuração: TRIP_FINDER_MILHEIRO (ex.: "smiles=16,latam=25.5,azul=16");
- por consulta: o parâmetro --milheiro da CLI ou milheiro_brl no MCP.

A conta de uma emissão em milhas:
- custo efetivo = milhas / 1000 x milheiro + taxas (em BRL);
- valor obtido por milheiro = (preço em dinheiro - taxas) / milhas x 1000;
- se o valor obtido for maior que o milheiro, emitir com milhas sai mais barato.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from .fx import CurrencyConverter
from .models import SearchError

PROGRAMS: dict[str, str] = {
    "smiles": "Smiles (GOL)",
    "latam": "LATAM Pass",
    "azul": "Azul Fidelidade",
    "tap": "TAP Miles&Go",
    "aeroplan": "Aeroplan (Air Canada)",
    "flyingblue": "Flying Blue (Air France-KLM)",
    "united": "United MileagePlus",
    "american": "American AAdvantage",
    "delta": "Delta SkyMiles",
    "alaska": "Alaska Mileage Plan",
    "connectmiles": "ConnectMiles (Copa)",
    "qatar": "Qatar Privilege Club",
    "emirates": "Emirates Skywards",
    "etihad": "Etihad Guest",
    "turkish": "Turkish Miles&Smiles",
    "eurobonus": "SAS EuroBonus",
    "virginatlantic": "Virgin Atlantic Flying Club",
    "aeromexico": "Aeromexico Rewards",
    "lufthansa": "Lufthansa Miles & More",
    "singapore": "Singapore KrisFlyer",
}

# R$ por 1.000 milhas. Fonte: Cartões e Viagens, valores com data de 03/06/2026.
# Os programas estrangeiros ficam sem padrão: o valor varia muito com a forma de compra.
DEFAULT_MILHEIRO_BRL: dict[str, float] = {
    "smiles": 16.0,
    "latam": 25.5,
    "azul": 16.0,
}
DEFAULT_MILHEIRO_SOURCE = "médias do site Cartões e Viagens em 03/06/2026"


def program_label(code: str) -> str:
    return PROGRAMS.get(code.lower(), code)


def parse_milheiro(raw: str | None) -> dict[str, float]:
    """Lê "smiles=16,latam=25.5" e devolve a tabela completa (padrão + valores lidos)."""
    table = dict(DEFAULT_MILHEIRO_BRL)
    if not raw:
        return table
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        try:
            code, value = item.split("=", 1)
            price = float(value.replace(",", "."))
        except ValueError as exc:
            raise SearchError(f"Valor inválido em TRIP_FINDER_MILHEIRO: {item!r}") from exc
        if price <= 0:
            raise SearchError(f"O milheiro de {code} precisa ser maior que zero.")
        table[code.strip().lower()] = price
    return table


@dataclass(frozen=True)
class AwardOption:
    """Um assento em milhas, por passageiro, só ida."""

    provider: str
    program: str
    origin: str
    destination: str
    departure_date: date
    cabin: str
    miles: int
    taxes: float | None
    taxes_currency: str | None
    airlines: str = ""
    direct: bool | None = None
    seats: int | None = None
    updated_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "program": self.program,
            "program_name": program_label(self.program),
            "origin": self.origin,
            "destination": self.destination,
            "departure_date": self.departure_date.isoformat(),
            "cabin": self.cabin,
            "miles": self.miles,
            "taxes": self.taxes,
            "taxes_currency": self.taxes_currency,
            "airlines": self.airlines,
            "direct": self.direct,
            "seats": self.seats,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AwardOption:
        return cls(
            provider=data["provider"],
            program=data["program"],
            origin=data["origin"],
            destination=data["destination"],
            departure_date=date.fromisoformat(data["departure_date"]),
            cabin=data["cabin"],
            miles=int(data["miles"]),
            taxes=data.get("taxes"),
            taxes_currency=data.get("taxes_currency"),
            airlines=data.get("airlines") or "",
            direct=data.get("direct"),
            seats=data.get("seats"),
            updated_at=data.get("updated_at"),
        )


@dataclass(frozen=True)
class MilesValuation:
    """Comparação de uma emissão em milhas com a tarifa em dinheiro, tudo em BRL."""

    program: str
    miles: int
    taxes_brl: float
    milheiro_brl: float | None
    cash_price_brl: float | None
    taxes_known: bool = True

    @property
    def effective_cost_brl(self) -> float | None:
        if self.milheiro_brl is None:
            return None
        return self.miles / 1000 * self.milheiro_brl + self.taxes_brl

    @property
    def value_per_milheiro_brl(self) -> float | None:
        if self.cash_price_brl is None or self.miles <= 0:
            return None
        return (self.cash_price_brl - self.taxes_brl) / self.miles * 1000

    @property
    def ratio(self) -> float | None:
        """Valor obtido dividido pelo milheiro. Acima de 1, as milhas compensam."""
        value = self.value_per_milheiro_brl
        if value is None or not self.milheiro_brl:
            return None
        return value / self.milheiro_brl

    @property
    def savings_brl(self) -> float | None:
        cost = self.effective_cost_brl
        if cost is None or self.cash_price_brl is None:
            return None
        return self.cash_price_brl - cost

    @property
    def verdict(self) -> str:
        if self.cash_price_brl is None:
            return "sem preço em dinheiro para comparar"
        if self.milheiro_brl is None:
            return "sem valor de milheiro para este programa (configure TRIP_FINDER_MILHEIRO)"
        savings = self.savings_brl or 0.0
        if savings > 0:
            return "milhas compensam"
        if savings < 0:
            return "dinheiro compensa"
        return "empate"

    def to_dict(self) -> dict[str, Any]:
        def r(value: float | None, digits: int = 2) -> float | None:
            return None if value is None else round(value, digits)

        return {
            "program": self.program,
            "miles": self.miles,
            "taxes_brl": r(self.taxes_brl),
            "taxes_known": self.taxes_known,
            "milheiro_brl": r(self.milheiro_brl),
            "cash_price_brl": r(self.cash_price_brl),
            "effective_cost_brl": r(self.effective_cost_brl),
            "savings_brl": r(self.savings_brl),
            "value_per_milheiro_brl": r(self.value_per_milheiro_brl),
            "ratio": r(self.ratio),
            "verdict": self.verdict,
        }


class MilheiroTable:
    def __init__(self, values: dict[str, float] | None = None) -> None:
        self.values = dict(DEFAULT_MILHEIRO_BRL if values is None else values)

    def get(self, program: str) -> float | None:
        return self.values.get(program.lower())


def evaluate(
    *,
    program: str,
    miles: int,
    taxes: float | None,
    taxes_currency: str | None,
    cash_price: float | None,
    cash_currency: str = "BRL",
    milheiro: MilheiroTable | None = None,
    converter: CurrencyConverter | None = None,
    milheiro_brl: float | None = None,
) -> MilesValuation:
    """Faz a conta de uma emissão. `milheiro_brl` substitui o valor da tabela."""
    if miles <= 0:
        raise SearchError("A quantidade de milhas precisa ser maior que zero.")
    if taxes is not None and taxes < 0:
        raise SearchError("As taxas não podem ser negativas.")
    if cash_price is not None and cash_price <= 0:
        raise SearchError("O preço em dinheiro precisa ser maior que zero.")
    if milheiro_brl is not None and milheiro_brl <= 0:
        raise SearchError("O valor do milheiro precisa ser maior que zero.")
    converter = converter or CurrencyConverter()
    table = milheiro or MilheiroTable()
    taxes_brl = 0.0
    if taxes:
        taxes_brl = converter.convert(taxes, (taxes_currency or "BRL").upper(), "BRL")
    cash_brl = None
    if cash_price is not None:
        cash_brl = converter.convert(cash_price, cash_currency.upper(), "BRL")
    return MilesValuation(
        program=program.lower(),
        miles=int(miles),
        taxes_brl=taxes_brl,
        milheiro_brl=milheiro_brl if milheiro_brl is not None else table.get(program),
        cash_price_brl=cash_brl,
        taxes_known=taxes is not None,
    )
