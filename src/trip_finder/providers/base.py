"""Interface comum dos provedores."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from ..models import Offer, SearchQuery


@runtime_checkable
class Provider(Protocol):
    """Um provedor recebe uma busca e devolve ofertas na moeda dele.

    O provedor não filtra por preço nem ordena: o serviço faz isso depois do cache.
    O provedor pode aplicar `query.max_stops`, se a API aceitar o filtro.
    """

    name: str

    def search(self, query: SearchQuery) -> list[Offer]: ...

    def close(self) -> None: ...
