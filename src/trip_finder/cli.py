"""CLI trip-finder: tabela legível no terminal, ou JSON com --json."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from datetime import date
from typing import Any

from dotenv import find_dotenv, load_dotenv
from rich.console import Console
from rich.table import Table

from . import __version__, airports
from .cache import OfferCache, default_cache_path
from .models import Cabin, Offer, Passengers, SearchError, SearchQuery, parse_date
from .providers import available_providers
from .service import FlightService


def format_money(value: float | None, currency: str) -> str:
    if value is None:
        return "-"
    if currency == "BRL":
        text = f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
        return f"R$ {text}"
    return f"{currency} {value:,.2f}"


def format_duration(minutes: int) -> str:
    return f"{minutes // 60}h{minutes % 60:02d}"


_WEEKDAYS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]


def format_day(d: date) -> str:
    return f"{_WEEKDAYS[d.weekday()]} {d:%d/%m/%Y}"


def _stops(n: int) -> str:
    return "direto" if n == 0 else f"{n} escala" + ("s" if n > 1 else "")


def _leg_text(offer: Offer, index: int) -> str:
    if index >= len(offer.legs):
        return "-"
    leg = offer.legs[index]
    via = [s.destination for s in leg.segments[:-1]]
    route = f"{leg.departing_at:%d/%m %H:%M} → {leg.arriving_at:%d/%m %H:%M}"
    extra = f" via {', '.join(via)}" if via else ""
    return f"{route}\n{_stops(leg.stops)}{extra}, {format_duration(leg.duration_minutes)}"


# Argumentos comuns -------------------------------------------------------------------
def _add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--adults", type=int, default=1, help="adultos (padrão: 1)")
    p.add_argument("--children", type=int, default=0, help="crianças de 2 a 11 anos")
    p.add_argument("--infants", type=int, default=0, help="bebês de colo (menos de 2 anos)")
    p.add_argument("--cabin", choices=[c.value for c in Cabin], default="economy")
    p.add_argument("--max-stops", type=int, default=None, help="máximo de escalas (0 = direto)")
    p.add_argument("--max-price", type=float, default=None, help="preço total máximo")
    p.add_argument(
        "--provider",
        choices=available_providers(),
        default=None,
        help="provedor (padrão: TRIP_FINDER_PROVIDER ou mock)",
    )
    p.add_argument("--no-cache", action="store_true", help="ignora o cache SQLite")
    p.add_argument("--json", action="store_true", help="saída em JSON")


def _add_window(p: argparse.ArgumentParser) -> None:
    p.add_argument("--from", dest="depart_from", required=True, help="início do intervalo de ida")
    p.add_argument("--to", dest="depart_to", default=None, help="fim do intervalo de ida")
    p.add_argument(
        "--trip-days",
        type=int,
        default=None,
        help="dias entre ida e volta (sem este valor: só ida)",
    )
    p.add_argument(
        "--trip-days-max",
        type=int,
        default=None,
        help="duração máxima, para testar uma faixa de durações",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trip-finder", description="Busca as passagens aéreas mais baratas."
    )
    parser.add_argument("--version", action="version", version=f"trip-finder {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("search", help="busca com datas fixas")
    p.add_argument("origin")
    p.add_argument("destination")
    p.add_argument("--depart", required=True, help="data de ida (AAAA-MM-DD ou DD/MM/AAAA)")
    p.add_argument("--return", dest="return_date", default=None, help="data de volta")
    p.add_argument("--limit", type=int, default=10, help="número de ofertas (padrão: 10)")
    _add_common(p)

    p = sub.add_parser("dates", help="dia mais barato num intervalo de datas")
    p.add_argument("origin")
    p.add_argument("destination")
    _add_window(p)
    p.add_argument("--limit", type=int, default=15, help="número de datas (padrão: 15)")
    _add_common(p)

    p = sub.add_parser("compare", help="compara vários destinos")
    p.add_argument("origin")
    p.add_argument("destinations", help="destinos separados por vírgula, ex.: LIS,MAD,CDG")
    _add_window(p)
    _add_common(p)

    p = sub.add_parser("cache", help="gerencia o cache")
    p.add_argument(
        "action",
        choices=["clear", "purge"],
        help="clear: apaga tudo; purge: apaga só o que expirou",
    )

    sub.add_parser("providers", help="lista os provedores")
    return parser


def _passengers(args: argparse.Namespace) -> Passengers:
    return Passengers(args.adults, args.children, args.infants)


def _warn_mock(console: Console, provider: str) -> None:
    if provider == "mock":
        console.print("[yellow]Provedor mock: os preços são simulados, não são reais.[/yellow]")


# Comandos ----------------------------------------------------------------------------
def cmd_search(args: argparse.Namespace, service: FlightService, console: Console) -> Any:
    query = SearchQuery(
        args.origin,
        args.destination,
        parse_date(args.depart),
        parse_date(args.return_date) if args.return_date else None,
        _passengers(args),
        Cabin(args.cabin),
        args.max_stops,
    )
    result = service.search(query, max_price=args.max_price)
    if args.json:
        return result.to_dict(limit=args.limit)
    _warn_mock(console, result.provider)
    title = f"{airports.label(query.origin)} → {airports.label(query.destination)}, " + (
        f"{query.departure_date:%d/%m/%Y}"
        + (f" a {query.return_date:%d/%m/%Y}" if query.return_date else " (só ida)")
    )
    table = Table(
        title=title,
        caption=f"{len(result.offers)} ofertas" + (" (cache)" if result.from_cache else ""),
    )
    table.add_column("#", justify="right")
    table.add_column("Preço total", justify="right", style="bold green")
    table.add_column("Companhia")
    table.add_column("Ida")
    if query.round_trip:
        table.add_column("Volta")
    for i, offer in enumerate(result.offers[: args.limit], 1):
        row = [
            str(i),
            format_money(offer.price, offer.currency),
            offer.airline,
            _leg_text(offer, 0),
        ]
        if query.round_trip:
            row.append(_leg_text(offer, 1))
        table.add_row(*row)
    if not result.offers:
        console.print("Nenhuma oferta com esses filtros.")
    else:
        console.print(table)
    return None


def _window_kwargs(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "trip_days": args.trip_days,
        "trip_days_max": args.trip_days_max,
        "passengers": _passengers(args),
        "cabin": Cabin(args.cabin),
        "max_stops": args.max_stops,
        "max_price": args.max_price,
    }


def cmd_dates(args: argparse.Namespace, service: FlightService, console: Console) -> Any:
    options = service.cheapest_dates(
        args.origin,
        args.destination,
        parse_date(args.depart_from),
        parse_date(args.depart_to) if args.depart_to else None,
        **_window_kwargs(args),
    )
    if args.json:
        return {
            "provider": service.provider.name,
            "currency": service.currency,
            "dates": [o.to_dict() for o in options[: args.limit]],
        }
    _warn_mock(console, service.provider.name)
    table = Table(
        title=f"Datas mais baratas: {airports.label(args.origin.upper())} → "
        f"{airports.label(args.destination.upper())}",
        caption=f"{len(options)} datas consultadas",
    )
    table.add_column("#", justify="right")
    table.add_column("Ida")
    table.add_column("Volta")
    table.add_column("Menor preço", justify="right", style="bold green")
    table.add_column("Companhia")
    table.add_column("Escalas")
    for i, opt in enumerate(options[: args.limit], 1):
        best = opt.cheapest
        table.add_row(
            str(i),
            format_day(opt.departure_date),
            format_day(opt.return_date) if opt.return_date else "-",
            format_money(best.price, best.currency) if best else (opt.error or "sem oferta"),
            best.airline if best else "-",
            _stops(best.max_stops) if best else "-",
        )
    console.print(table)
    return None


def cmd_compare(args: argparse.Namespace, service: FlightService, console: Console) -> Any:
    destinations = [d for d in args.destinations.split(",") if d.strip()]
    results = service.compare_destinations(
        args.origin,
        destinations,
        parse_date(args.depart_from),
        parse_date(args.depart_to) if args.depart_to else None,
        **_window_kwargs(args),
    )
    if args.json:
        return {
            "provider": service.provider.name,
            "currency": service.currency,
            "destinations": [r.to_dict() for r in results],
        }
    _warn_mock(console, service.provider.name)
    table = Table(title=f"Comparação de destinos a partir de {airports.label(args.origin.upper())}")
    table.add_column("#", justify="right")
    table.add_column("Destino")
    table.add_column("Menor preço", justify="right", style="bold green")
    table.add_column("Ida")
    table.add_column("Volta")
    table.add_column("Companhia")
    for i, res in enumerate(results, 1):
        best = res.best.cheapest if res.best else None
        table.add_row(
            str(i),
            airports.label(res.destination),
            format_money(best.price, best.currency)
            if best
            else ("; ".join(res.errors) or "sem oferta"),
            f"{res.best.departure_date:%d/%m/%Y}" if best and res.best else "-",
            f"{res.best.return_date:%d/%m/%Y}"
            if best and res.best and res.best.return_date
            else "-",
            best.airline if best else "-",
        )
    console.print(table)
    return None


def _cmd_cache(args: argparse.Namespace, console: Console, err: Console) -> int:
    load_dotenv(find_dotenv(usecwd=True))
    if int(os.environ.get("TRIP_FINDER_CACHE_TTL", "3600")) <= 0:
        err.print("O cache está desligado (TRIP_FINDER_CACHE_TTL=0).")
        return 1
    cache = OfferCache(
        os.environ.get("TRIP_FINDER_CACHE_PATH") or default_cache_path(),
        ttl_seconds=int(os.environ.get("TRIP_FINDER_CACHE_TTL", "3600")),
    )
    try:
        count = cache.clear() if args.action == "clear" else cache.purge_expired()
    finally:
        cache.close()
    console.print(f"{count} registro(s) apagado(s).")
    return 0


_COMMANDS = {"search": cmd_search, "dates": cmd_dates, "compare": cmd_compare}


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    console = Console()
    err = Console(stderr=True)

    if args.command == "providers":
        for name in available_providers():
            print(name)
        return 0

    try:
        if args.command == "cache":
            return _cmd_cache(args, console, err)

        service = FlightService.from_env(args.provider, use_cache=not args.no_cache)
        try:
            data = _COMMANDS[args.command](args, service, console)
        finally:
            service.close()
    except SearchError as exc:
        err.print(f"[red]Erro:[/red] {exc}")
        return 2
    if data is not None:
        sys.stdout.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
