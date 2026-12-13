"""Servidor MCP (stdio) do trip-finder.

Ferramentas: search_flights, cheapest_dates, compare_destinations, find_deals, search_awards
e miles_value. Todas devolvem JSON.
Rode com `trip-finder-mcp`. A configuração vem das mesmas variáveis de ambiente da CLI.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from .awards import create_award_provider
from .deals import DEFAULT_MIN_DISCOUNT_PCT, DEFAULT_MIN_RATIO, DealFinder
from .fx import CurrencyConverter, parse_rates
from .miles import MilheiroTable, evaluate, parse_milheiro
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
- find_deals: datas e destinos bem abaixo do preço habitual e, com include_miles, emissões
  em milhas que rendem mais que o milheiro de referência. Bom para planejar sem data fixa.
- search_awards: assentos em milhas (por passageiro, só ida) comparados com a tarifa em
  dinheiro do mesmo dia: custo efetivo e quanto rende cada 1.000 milhas.
- miles_value: a conta de uma emissão que o usuário viu no site do programa.
Milhas: o valor do milheiro é uma referência configurada (não é cotação ao vivo); diga isso.
Se award_provider for "mock", as milhas são simuladas. Os assentos em milhas vêm de cache do
provedor: oriente a conferir no site do programa antes de emitir.
A ferramenta só pesquisa: ela não reserva, não compra e não emite passagens.
"""

mcp = MCPServer(name="trip-finder", instructions=INSTRUCTIONS)
_READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=True, idempotent_hint=True)

_service: FlightService | None = None
_finder: DealFinder | None = None
_lock = threading.Lock()


def get_service() -> FlightService:
    global _service
    with _lock:
        if _service is None:
            _service = FlightService.from_env()
        return _service


def set_service(service: FlightService | None) -> None:
    """Troca o serviço (usado nos testes)."""
    global _service, _finder
    with _lock:
        _service = service
        _finder = None


def get_finder() -> DealFinder:
    """Busca de oportunidades e milhas, sobre o mesmo serviço de voos."""
    global _finder
    service = get_service()
    with _lock:
        if _finder is None:
            try:
                awards = create_award_provider()
            except SearchError:
                awards = None
            milheiro = MilheiroTable(parse_milheiro(os.environ.get("TRIP_FINDER_MILHEIRO")))
            _finder = DealFinder(service, awards, milheiro)
        return _finder


def set_finder(finder: DealFinder | None) -> None:
    """Troca a busca de oportunidades (usado nos testes)."""
    global _finder
    with _lock:
        _finder = finder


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


@mcp.tool(annotations=_READ_ONLY)
def find_deals(
    origin: str,
    destinations: list[str],
    depart_from: str,
    depart_to: str | None = None,
    trip_days: int | None = None,
    adults: int = 1,
    children: int = 0,
    infants: int = 0,
    cabin: CabinName = "economy",
    max_stops: int | None = None,
    min_discount_pct: float = DEFAULT_MIN_DISCOUNT_PCT,
    include_miles: bool = False,
    programs: list[str] | None = None,
    min_ratio: float = DEFAULT_MIN_RATIO,
    milheiro_brl: float | None = None,
) -> dict[str, Any]:
    """Procura oportunidades para planejar uma viagem.

    Dinheiro: para cada destino, monta a curva de preços do intervalo de ida e marca as
    datas com preço pelo menos min_discount_pct abaixo da mediana do intervalo. Com o
    provedor serpapi, também compara a data mais barata com a faixa típica do Google
    Flights. trip_days define a volta (sem ele, só ida).

    Milhas (include_miles=true): para cada destino, lista as emissões em milhas (só ida,
    por passageiro) cujo milheiro rende pelo menos min_ratio vezes a referência do
    programa, ou que pedem bem menos milhas que o habitual no período. programs filtra os
    programas (ex.: ["smiles", "azul"]); milheiro_brl substitui o valor de referência.
    """
    with _tool_errors():
        finder = get_finder()
        start, end = parse_date(depart_from), _optional_date(depart_to)
        scans = finder.cash_deals(
            origin,
            destinations,
            start,
            end,
            trip_days=trip_days,
            passengers=Passengers(adults, children, infants),
            cabin=Cabin(cabin),
            max_stops=max_stops,
            min_discount_pct=min_discount_pct,
        )
        miles: list[dict[str, Any]] = []
        if include_miles:
            for dest in dict.fromkeys(d.strip().upper() for d in destinations if d.strip()):
                try:
                    result = finder.award_deals(
                        origin,
                        dest,
                        start,
                        end,
                        cabin=Cabin(cabin),
                        programs=programs,
                        milheiro_brl=milheiro_brl,
                        min_ratio=min_ratio,
                    )
                    miles.append(result.to_dict(limit=10))
                except SearchError as exc:
                    miles.append({"destination": dest, "error": str(exc)})
        return {
            "provider": finder.flights.provider.name,
            "award_provider": finder.award_provider.name if finder.award_provider else None,
            "currency": finder.flights.currency,
            "min_discount_pct": min_discount_pct,
            "cash": [s.to_dict() for s in scans],
            "miles": miles,
        }


@mcp.tool(annotations=_READ_ONLY)
def search_awards(
    origin: str,
    destination: str,
    depart_from: str,
    depart_to: str | None = None,
    cabin: CabinName = "economy",
    programs: list[str] | None = None,
    milheiro_brl: float | None = None,
    min_ratio: float = DEFAULT_MIN_RATIO,
    limit: int = 15,
) -> dict[str, Any]:
    """Assentos em milhas num intervalo de ida (até 62 dias), por passageiro, só ida.

    Cada emissão vem com a conta em BRL: taxas, custo efetivo (milhas x milheiro de
    referência + taxas), preço em dinheiro do mesmo dia, quanto rende cada 1.000 milhas,
    a razão contra a referência (acima de 1: milhas compensam) e o veredito. A lista vem
    da emissão que mais rende para a que menos rende. "reasons" explica as oportunidades.
    """
    with _tool_errors():
        finder = get_finder()
        result = finder.awards(
            origin,
            destination,
            parse_date(depart_from),
            _optional_date(depart_to),
            cabin=Cabin(cabin),
            programs=programs,
            milheiro_brl=milheiro_brl,
            min_ratio=min_ratio,
        )
        return result.to_dict(limit=max(1, limit))


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False))
def miles_value(
    miles: int,
    cash_price: float | None = None,
    taxes: float = 0.0,
    program: str = "smiles",
    taxes_currency: str = "BRL",
    cash_currency: str = "BRL",
    milheiro_brl: float | None = None,
) -> dict[str, Any]:
    """Faz a conta de uma emissão em milhas que o usuário viu (por exemplo, no site da Smiles).

    Devolve, em BRL: custo efetivo (milhas x milheiro + taxas), economia contra o preço em
    dinheiro, quanto rende cada 1.000 milhas e o veredito. Sem milheiro_brl, usa a tabela
    de referência (TRIP_FINDER_MILHEIRO ou o padrão para smiles, latam e azul).
    """
    with _tool_errors():
        valuation = evaluate(
            program=program,
            miles=miles,
            taxes=taxes,
            taxes_currency=taxes_currency,
            cash_price=cash_price,
            cash_currency=cash_currency,
            milheiro=MilheiroTable(parse_milheiro(os.environ.get("TRIP_FINDER_MILHEIRO"))),
            converter=CurrencyConverter(parse_rates(os.environ.get("TRIP_FINDER_FX_RATES"))),
            milheiro_brl=milheiro_brl,
        )
        return valuation.to_dict()


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
