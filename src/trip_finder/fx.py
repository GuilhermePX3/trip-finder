"""Conversão de moeda com uma tabela de cotações local.

A ferramenta não consulta cotações online. As cotações padrão são aproximadas.
Para valores atuais, defina TRIP_FINDER_FX_RATES (ex.: "USD=5.40,EUR=5.85").
"""

from __future__ import annotations

from dataclasses import replace

from .models import Offer, SearchError

# Quantos BRL vale 1 unidade de cada moeda (valores aproximados, só como padrão).
DEFAULT_RATES_TO_BRL: dict[str, float] = {
    "BRL": 1.0,
    "USD": 5.40,
    "EUR": 5.85,
    "GBP": 6.85,
    "ARS": 0.0055,
    "CLP": 0.0058,
    "COP": 0.0014,
    "MXN": 0.29,
    "CAD": 3.90,
    "CHF": 6.20,
    "JPY": 0.036,
    "AUD": 3.55,
}


def parse_rates(raw: str | None) -> dict[str, float]:
    """Lê "USD=5.40,EUR=5.85" e devolve a tabela completa (padrão + valores lidos)."""
    rates = dict(DEFAULT_RATES_TO_BRL)
    if not raw:
        return rates
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        try:
            code, value = item.split("=", 1)
            rate = float(value)
        except ValueError as exc:
            raise SearchError(f"Cotação inválida em TRIP_FINDER_FX_RATES: {item!r}") from exc
        if rate <= 0:
            raise SearchError(f"A cotação de {code} precisa ser maior que zero.")
        rates[code.strip().upper()] = rate
    return rates


class CurrencyConverter:
    def __init__(self, rates_to_brl: dict[str, float] | None = None) -> None:
        self.rates = rates_to_brl or dict(DEFAULT_RATES_TO_BRL)

    def convert(self, amount: float, source: str, target: str) -> float:
        source, target = source.upper(), target.upper()
        if source == target:
            return amount
        for code in (source, target):
            if code not in self.rates:
                raise SearchError(
                    f"Sem cotação para {code}. Adicione em TRIP_FINDER_FX_RATES (ex.: {code}=1.23)."
                )
        return amount * self.rates[source] / self.rates[target]

    def convert_offer(self, offer: Offer, target: str) -> Offer:
        target = target.upper()
        if offer.currency == target:
            return offer
        return replace(
            offer,
            price=round(self.convert(offer.price, offer.currency, target), 2),
            currency=target,
            original_price=offer.price,
            original_currency=offer.currency,
        )
