"""Interface comum dos provedores."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..models import Offer, SearchQuery


@runtime_checkable
class Provider(Protocol):
    """Um provedor recebe uma busca e devolve ofertas na moeda dele.

    O provedor não filtra por preço nem ordena: o serviço faz isso depois do cache.
    O provedor pode aplicar `query.max_stops`, se a API aceitar o filtro.

    Dois métodos são opcionais, e o serviço usa os dois quando existem:
    - `search_with_insights(query) -> (ofertas, PriceInsights | None)`: as ofertas e a
      leitura de preço da rota (nível e faixa típica), na mesma chamada.
    - `date_prices(origin, destination, depart_from, depart_to, *, trip_days, passengers,
      cabin, max_stops) -> list[DatePrice]`: o menor preço de cada dia, numa chamada só.
    """

    name: str

    def search(self, query: SearchQuery) -> list[Offer]: ...

    def close(self) -> None: ...
