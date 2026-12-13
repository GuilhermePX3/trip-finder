"""Servidor MCP (stdio) do trip-finder.

Ferramentas: search_flights, cheapest_dates e compare_destinations. Todas devolvem JSON.
Rode com `trip-finder-mcp`. A configuração vem das mesmas variáveis de ambiente da CLI.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from .models import Cabin, Passengers, SearchError, SearchQuery, parse_date
from .service import FlightService

CabinName = Literal["economy", "premium_economy", "business", "first"]

INSTRUCTIONS = """\
Busca passagens aéreas e ordena do mais barato para o mais caro. Use códigos IATA de 3 letras
(GRU, GIG, LIS). Datas no formato AAAA-MM-DD. Preços são o total para todos os passageiros,
na moeda configurada (padrão BRL). Se "provider" for "mock", os preços são simulados: diga isso
ao usuário. Ferramentas:
- search_flights: datas fixas, só ida ou ida e volta.
- cheapest_dates: dia mais barato num intervalo de ida (até 62 dias); trip_days dá a volta.
- compare_destinations: o destino mais barato de uma lista, no mesmo intervalo.
A ferramenta só pesquisa: ela não reserva nem compra passagens.
"""

mcp = MCPServer(name="trip-finder", instructions=INSTRUCTIONS)
_READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=True, idempotent_hint=True)

_service: FlightService | None = None
_lock = threading.Lock()


def get_service() -> FlightService:
    global _service
    with _lock:
        if _service is None:
            _service = FlightService.from_env()
        return _service


def set_service(service: FlightService | None) -> None:
    """Troca o serviço (usado nos testes)."""
    global _service
    with _lock:
        _service = service


@contextmanager
def _tool_errors() -> Iterator[None]:
    """Repassa ao modelo a mensagem dos erros de entrada e de provedor.

    No SDK 2.x, uma exceção comum chega ao cliente sem o texto. ToolError leva o texto.
    """
    try:
        yield
    except SearchError as exc:
        raise ToolError(str(exc)) from exc


def _optional_date(value: str | None) -> date | None:
    return parse_date(value) if value else None


@mcp.tool(annotations=_READ_ONLY)
def search_flights(
    origin: str,
    destination: str,
    departure_date: str,
    return_date: str | None = None,
    adults: int = 1,
    children: int = 0,
    infants: int = 0,
    cabin: CabinName = "economy",
    max_stops: int | None = None,
    max_price: float | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Busca voos em datas fixas. Sem return_date, a busca é só de ida.

    Devolve as ofertas do mais barato para o mais caro, com preço total, companhia,
    horários, escalas e duração de cada trecho.
    """
    with _tool_errors():
        service = get_service()
        query = SearchQuery(
            origin,
            destination,
            parse_date(departure_date),
            _optional_date(return_date),
            Passengers(adults, children, infants),
            Cabin(cabin),
            max_stops,
        )
        return service.search(query, max_price=max_price).to_dict(limit=max(1, limit))


@mcp.tool(annotations=_READ_ONLY)
def cheapest_dates(
    origin: str,
    destination: str,
    depart_from: str,
    depart_to: str | None = None,
    trip_days: int | None = None,
    trip_days_max: int | None = None,
    adults: int = 1,
    children: int = 0,
    infants: int = 0,
    cabin: CabinName = "economy",
    max_stops: int | None = None,
    max_price: float | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """Encontra o dia mais barato para viajar num intervalo de datas de ida.

    Sem trip_days, a busca é só de ida. Com trip_days, a volta é trip_days depois da ida.
    Com trip_days e trip_days_max, testa todas as durações da faixa. Limite: 150 consultas.
    """
    with _tool_errors():
        service = get_service()
        options = service.cheapest_dates(
            origin,
            destination,
            parse_date(depart_from),
            _optional_date(depart_to),
            trip_days=trip_days,
            trip_days_max=trip_days_max,
            passengers=Passengers(adults, children, infants),
            cabin=Cabin(cabin),
            max_stops=max_stops,
            max_price=max_price,
        )
        return {
            "provider": service.provider.name,
            "currency": service.currency,
            "dates_checked": len(options),
            "dates": [o.to_dict() for o in options[: max(1, limit)]],
        }


@mcp.tool(annotations=_READ_ONLY)
def compare_destinations(
    origin: str,
    destinations: list[str],
    depart_from: str,
    depart_to: str | None = None,
    trip_days: int | None = None,
    trip_days_max: int | None = None,
    adults: int = 1,
    children: int = 0,
    infants: int = 0,
    cabin: CabinName = "economy",
    max_stops: int | None = None,
    max_price: float | None = None,
) -> dict[str, Any]:
    """Compara vários destinos e mostra o menor preço e a melhor data de cada um.

    Use o mesmo intervalo de ida para todos os destinos. Sem depart_to, a ida é só em
    depart_from. Os destinos vêm do mais barato para o mais caro.
    """
    with _tool_errors():
        service = get_service()
        results = service.compare_destinations(
            origin,
            destinations,
            parse_date(depart_from),
            _optional_date(depart_to),
            trip_days=trip_days,
            trip_days_max=trip_days_max,
            passengers=Passengers(adults, children, infants),
            cabin=Cabin(cabin),
            max_stops=max_stops,
            max_price=max_price,
        )
        return {
            "provider": service.provider.name,
            "currency": service.currency,
            "destinations": [r.to_dict() for r in results],
        }


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
