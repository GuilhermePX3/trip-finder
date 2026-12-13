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
from .awards import available_award_providers
from .cache import OfferCache, default_cache_path
from .deals import (
    DEFAULT_MIN_DISCOUNT_PCT,
    DEFAULT_MIN_RATIO,
    DEFAULT_PROMO_PCT,
    DealFinder,
)
from .fx import CurrencyConverter, parse_rates
from .miles import (
    DEFAULT_MILHEIRO_SOURCE,
    MilheiroTable,
    evaluate,
    parse_milheiro,
    program_label,
)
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


def _add_award_options(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--programs",
        default=None,
        help="programas separados por vírgula, ex.: smiles,azul (padrão: todos do provedor)",
    )
    p.add_argument(
        "--award-provider",
        choices=available_award_providers(),
        default=None,
        help="provedor de milhas (padrão: TRIP_FINDER_AWARD_PROVIDER ou mock)",
    )
    p.add_argument(
        "--milheiro",
        type=float,
        default=None,
        help="valor de 1.000 milhas em R$ para esta consulta (substitui a tabela)",
    )
    p.add_argument(
        "--min-ratio",
        type=float,
        default=DEFAULT_MIN_RATIO,
        help="oportunidade quando cada milheiro rende X vezes a referência "
        f"(padrão: {DEFAULT_MIN_RATIO})",
    )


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

    p = sub.add_parser("awards", help="assentos em milhas, comparados com a tarifa em dinheiro")
    p.add_argument("origin")
    p.add_argument("destination")
    p.add_argument("--from", dest="depart_from", required=True, help="início do intervalo de ida")
    p.add_argument("--to", dest="depart_to", default=None, help="fim do intervalo de ida")
    p.add_argument("--cabin", choices=[c.value for c in Cabin], default="economy")
    p.add_argument("--limit", type=int, default=15, help="número de linhas (padrão: 15)")
    p.add_argument(
        "--provider",
        choices=available_providers(),
        default=None,
        help="provedor dos preços em dinheiro (padrão: TRIP_FINDER_PROVIDER ou mock)",
    )
    _add_award_options(p)
    p.add_argument("--no-cache", action="store_true", help="ignora o cache SQLite")
    p.add_argument("--json", action="store_true", help="saída em JSON")

    p = sub.add_parser("miles-value", help="conta milhas contra dinheiro de uma emissão")
    p.add_argument("--miles", type=int, required=True, help="milhas da emissão")
    p.add_argument("--taxes", type=float, default=0.0, help="taxas da emissão (padrão: 0)")
    p.add_argument("--taxes-currency", default="BRL", help="moeda das taxas (padrão: BRL)")
    p.add_argument("--cash", type=float, default=None, help="preço do mesmo voo em dinheiro")
    p.add_argument("--cash-currency", default="BRL", help="moeda do preço (padrão: BRL)")
    p.add_argument("--program", default="smiles", help="programa (padrão: smiles)")
    p.add_argument("--milheiro", type=float, default=None, help="valor de 1.000 milhas em R$")
    p.add_argument("--json", action="store_true", help="saída em JSON")

    p = sub.add_parser("deals", help="oportunidades: datas baratas e milhas que rendem mais")
    p.add_argument("origin")
    p.add_argument("destinations", help="destinos separados por vírgula, ex.: REC,SSA,LIS")
    _add_window(p)
    p.add_argument(
        "--min-discount",
        type=float,
        default=DEFAULT_MIN_DISCOUNT_PCT,
        help="desconto mínimo sobre o preço habitual, em %% "
        f"(padrão: {DEFAULT_MIN_DISCOUNT_PCT:g})",
    )
    p.add_argument(
        "--miles",
        action="store_true",
        help="procura também emissões em milhas (só ida, cada destino)",
    )
    p.add_argument("--no-insights", action="store_true", help="não consulta a faixa típica")
    _add_award_options(p)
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


def _programs(args: argparse.Namespace) -> list[str] | None:
    if not getattr(args, "programs", None):
        return None
    return [p.strip() for p in args.programs.split(",") if p.strip()]


def _print_warnings(console: Console, warnings: list[str]) -> None:
    for text in warnings:
        console.print(f"[yellow]{text}[/yellow]")


def _awards_table(title: str, result: Any, limit: int) -> Table:
    table = Table(title=title, caption=f"{len(result.awards)} emissões")
    table.add_column("#", justify="right")
    table.add_column("Ida")
    table.add_column("Programa")
    table.add_column("Milhas", justify="right")
    table.add_column("Taxas", justify="right")
    table.add_column("Custo efetivo", justify="right", style="bold")
    table.add_column("Em dinheiro", justify="right")
    table.add_column("R$/milheiro", justify="right", style="bold green")
    table.add_column("Rende", justify="right")
    for i, item in enumerate(result.awards[:limit], 1):
        a, v = item.award, item.valuation
        taxes = format_money(v.taxes_brl, "BRL") if v.taxes_known else "?"
        ratio = f"{v.ratio:.1f}x".replace(".", ",") if v.ratio is not None else "-"
        if any("menos milhas" in r for r in item.reasons):
            ratio += " *"
        table.add_row(
            str(i),
            format_day(a.departure_date) + ("\ndireto" if a.direct else ""),
            program_label(a.program),
            f"{a.miles:,}".replace(",", "."),
            taxes,
            format_money(v.effective_cost_brl, "BRL"),
            format_money(v.cash_price_brl, "BRL"),
            format_money(v.value_per_milheiro_brl, "BRL"),
            ratio,
        )
    return table


_AWARDS_LEGEND = (
    "Custo efetivo = milhas x milheiro de referência + taxas. R$/milheiro = quanto cada "
    "1.000 milhas rendem contra o preço em dinheiro do mesmo dia. Rende acima de 1,0x: "
    "milhas compensam. * = bem menos milhas que o habitual no período."
)


def cmd_awards(args: argparse.Namespace, finder: DealFinder, console: Console) -> Any:
    result = finder.awards(
        args.origin,
        args.destination,
        parse_date(args.depart_from),
        parse_date(args.depart_to) if args.depart_to else None,
        cabin=Cabin(args.cabin),
        programs=_programs(args),
        milheiro_brl=args.milheiro,
        min_ratio=args.min_ratio,
    )
    if args.json:
        return result.to_dict(limit=args.limit)
    _print_warnings(console, result.warnings)
    if not result.awards:
        console.print("Nenhum assento em milhas encontrado nesse intervalo.")
        return None
    title = (
        f"Milhas: {airports.label(result.origin)} → {airports.label(result.destination)} "
        "(por passageiro, só ida)"
    )
    console.print(_awards_table(title, result, args.limit))
    console.print(f"[dim]{_AWARDS_LEGEND}[/dim]")
    return None


def _cmd_miles_value(args: argparse.Namespace, console: Console) -> int:
    load_dotenv(find_dotenv(usecwd=True))
    valuation = evaluate(
        program=args.program,
        miles=args.miles,
        taxes=args.taxes,
        taxes_currency=args.taxes_currency,
        cash_price=args.cash,
        cash_currency=args.cash_currency,
        milheiro=MilheiroTable(parse_milheiro(os.environ.get("TRIP_FINDER_MILHEIRO"))),
        converter=CurrencyConverter(parse_rates(os.environ.get("TRIP_FINDER_FX_RATES"))),
        milheiro_brl=args.milheiro,
    )
    if args.json:
        sys.stdout.write(json.dumps(valuation.to_dict(), ensure_ascii=False, indent=2) + "\n")
        return 0
    v = valuation
    table = Table(title=f"{program_label(v.program)}: {args.miles:,} milhas".replace(",", "."))
    table.add_column("Item")
    table.add_column("Valor", justify="right")
    table.add_row("Taxas", format_money(v.taxes_brl, "BRL"))
    table.add_row("Milheiro de referência", format_money(v.milheiro_brl, "BRL"))
    table.add_row("Custo efetivo", format_money(v.effective_cost_brl, "BRL"))
    table.add_row("Preço em dinheiro", format_money(v.cash_price_brl, "BRL"))
    table.add_row("Economia com milhas", format_money(v.savings_brl, "BRL"))
    table.add_row("Valor obtido por milheiro", format_money(v.value_per_milheiro_brl, "BRL"))
    console.print(table)
    console.print(f"Veredito: [bold]{v.verdict}[/bold]")
    if args.milheiro is None and v.milheiro_brl is not None:
        console.print(
            f"[dim]Milheiro da tabela ({DEFAULT_MILHEIRO_SOURCE} ou TRIP_FINDER_MILHEIRO).[/dim]"
        )
    return 0


def cmd_deals(args: argparse.Namespace, finder: DealFinder, console: Console) -> Any:
    destinations = [d for d in args.destinations.split(",") if d.strip()]
    depart_from = parse_date(args.depart_from)
    depart_to = parse_date(args.depart_to) if args.depart_to else None
    if args.trip_days_max is not None:
        raise SearchError("O comando deals aceita só --trip-days (uma duração).")
    scans = finder.cash_deals(
        args.origin,
        destinations,
        depart_from,
        depart_to,
        trip_days=args.trip_days,
        passengers=_passengers(args),
        cabin=Cabin(args.cabin),
        max_stops=args.max_stops,
        min_discount_pct=args.min_discount,
        use_insights=not args.no_insights,
    )
    award_results = []
    if args.miles:
        for dest in dict.fromkeys(d.strip().upper() for d in destinations):
            try:
                award_results.append(
                    finder.award_deals(
                        args.origin,
                        dest,
                        depart_from,
                        depart_to,
                        cabin=Cabin(args.cabin),
                        programs=_programs(args),
                        milheiro_brl=args.milheiro,
                        min_ratio=args.min_ratio,
                        promo_pct=DEFAULT_PROMO_PCT,
                    )
                )
            except SearchError as exc:
                award_results.append(exc)
    if args.json:
        return {
            "provider": finder.flights.provider.name,
            "currency": finder.flights.currency,
            "min_discount_pct": args.min_discount,
            "cash": [s.to_dict() for s in scans],
            "miles": [
                r.to_dict() if not isinstance(r, Exception) else {"error": str(r)}
                for r in award_results
            ],
        }
    _warn_mock(console, finder.flights.provider.name)
    table = Table(
        title=f"Oportunidades em dinheiro a partir de {airports.label(args.origin.upper())}",
        caption=f"desconto mínimo: {args.min_discount:g}% sobre o preço habitual",
    )
    table.add_column("Destino")
    table.add_column("Ida")
    table.add_column("Volta")
    table.add_column("Preço", justify="right", style="bold green")
    table.add_column("Habitual", justify="right")
    table.add_column("Desconto", justify="right")
    table.add_column("Base do habitual")
    rows = 0
    google_notes: list[str] = []
    for scan in scans:
        if scan.error:
            table.add_row(scan.destination, "-", "-", "-", "-", "-", scan.error)
            rows += 1
            continue
        for deal in scan.deals:
            p = deal.point
            extra = [r for r in deal.reasons if "Google" in r]
            if extra:
                google_notes.append(
                    f"{scan.destination}, {p.departure_date:%d/%m}: " + "; ".join(extra)
                )
            table.add_row(
                scan.destination,
                format_day(p.departure_date),
                format_day(p.return_date) if p.return_date else "-",
                format_money(p.price, p.currency),
                format_money(deal.baseline, p.currency),
                f"{deal.discount_pct:.0f}%",
                deal.baseline_source,
            )
            rows += 1
    if rows:
        console.print(table)
        for note in google_notes:
            console.print(f"[green]{note}[/green]")
    else:
        console.print(
            f"Nenhuma data ficou {args.min_discount:g}% ou mais abaixo do preço habitual."
        )
    for result in award_results:
        if isinstance(result, Exception):
            console.print(f"[red]Milhas:[/red] {result}")
            continue
        _print_warnings(console, result.warnings)
        if result.awards:
            title = (
                f"Oportunidades em milhas: {airports.label(result.origin)} → "
                f"{airports.label(result.destination)} (por passageiro, só ida)"
            )
            console.print(_awards_table(title, result, 10))
            console.print(f"[dim]{_AWARDS_LEGEND}[/dim]")
        else:
            console.print(
                f"Nenhuma emissão em milhas acima da referência para {result.destination}."
            )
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
_DEAL_COMMANDS = {"awards": cmd_awards, "deals": cmd_deals}


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    console = Console()
    err = Console(stderr=True)

    if args.command == "providers":
        print("Preços em dinheiro (--provider):")
        for name in available_providers():
            print(f"  {name}")
        print("Milhas (--award-provider):")
        for name in available_award_providers():
            print(f"  {name}")
        return 0

    try:
        if args.command == "cache":
            return _cmd_cache(args, console, err)
        if args.command == "miles-value":
            return _cmd_miles_value(args, console)
        if args.command in _DEAL_COMMANDS:
            finder = DealFinder.from_env(
                args.provider, args.award_provider, use_cache=not args.no_cache
            )
            try:
                data = _DEAL_COMMANDS[args.command](args, finder, console)
            finally:
                finder.close()
        else:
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
