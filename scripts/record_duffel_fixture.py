"""Grava uma resposta real da Duffel para usar como fixture nos testes.

Uso:
    DUFFEL_ACCESS_TOKEN=duffel_test_... python scripts/record_duffel_fixture.py GRU LIS 2027-03-10

O arquivo vai para tests/fixtures/duffel_recorded_<ORIGEM>_<DESTINO>.json.
A resposta não contém o token. Confira o arquivo antes de fazer commit.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import httpx

from trip_finder.models import SearchQuery, parse_date
from trip_finder.providers.duffel import API_URL, API_VERSION, build_request_body


def main(argv: list[str]) -> int:
    if len(argv) not in (3, 4):
        print(__doc__)
        return 1
    token = os.environ.get("DUFFEL_ACCESS_TOKEN")
    if not token:
        print("Defina DUFFEL_ACCESS_TOKEN.")
        return 1
    origin, destination, depart = argv[:3]
    back = parse_date(argv[3]) if len(argv) == 4 else None
    query = SearchQuery(origin, destination, parse_date(depart), back)
    response = httpx.post(
        f"{API_URL}/air/offer_requests",
        params={"return_offers": "true", "supplier_timeout": "20000"},
        json=build_request_body(query),
        headers={
            "Authorization": f"Bearer {token}",
            "Duffel-Version": API_VERSION,
            "Accept": "application/json",
        },
        timeout=60,
    )
    response.raise_for_status()
    out = Path("tests/fixtures") / f"duffel_recorded_{query.origin}_{query.destination}.json"
    out.write_text(json.dumps(response.json(), indent=2, ensure_ascii=False))
    print(f"Gravado em {out} ({len(response.json()['data']['offers'])} ofertas).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
