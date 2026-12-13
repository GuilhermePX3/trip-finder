"""Tabela pequena de aeroportos, usada pelo provedor mock e na saída da CLI.

Um código fora da tabela continua válido para a Duffel. O mock estima a distância
por um valor derivado do código.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Airport:
    code: str
    city: str
    country: str
    lat: float
    lon: float


_DATA = [
    ("GRU", "São Paulo", "BR", -23.43, -46.47),
    ("CGH", "São Paulo", "BR", -23.63, -46.66),
    ("VCP", "Campinas", "BR", -23.01, -47.13),
    ("GIG", "Rio de Janeiro", "BR", -22.81, -43.25),
    ("SDU", "Rio de Janeiro", "BR", -22.91, -43.16),
    ("BSB", "Brasília", "BR", -15.87, -47.92),
    ("CNF", "Belo Horizonte", "BR", -19.62, -43.97),
    ("SSA", "Salvador", "BR", -12.91, -38.33),
    ("REC", "Recife", "BR", -8.13, -34.92),
    ("FOR", "Fortaleza", "BR", -3.78, -38.53),
    ("NAT", "Natal", "BR", -5.77, -35.37),
    ("MCZ", "Maceió", "BR", -9.51, -35.79),
    ("POA", "Porto Alegre", "BR", -29.99, -51.17),
    ("CWB", "Curitiba", "BR", -25.53, -49.18),
    ("FLN", "Florianópolis", "BR", -27.67, -48.55),
    ("IGU", "Foz do Iguaçu", "BR", -25.60, -54.49),
    ("MAO", "Manaus", "BR", -3.04, -60.05),
    ("BEL", "Belém", "BR", -1.38, -48.48),
    ("EZE", "Buenos Aires", "AR", -34.82, -58.54),
    ("AEP", "Buenos Aires", "AR", -34.56, -58.42),
    ("SCL", "Santiago", "CL", -33.39, -70.79),
    ("MVD", "Montevidéu", "UY", -34.84, -56.03),
    ("LIM", "Lima", "PE", -12.02, -77.11),
    ("BOG", "Bogotá", "CO", 4.70, -74.15),
    ("PTY", "Cidade do Panamá", "PA", 9.07, -79.38),
    ("MEX", "Cidade do México", "MX", 19.44, -99.07),
    ("CUN", "Cancún", "MX", 21.04, -86.87),
    ("MIA", "Miami", "US", 25.79, -80.29),
    ("MCO", "Orlando", "US", 28.43, -81.31),
    ("JFK", "Nova York", "US", 40.64, -73.78),
    ("LAX", "Los Angeles", "US", 33.94, -118.41),
    ("YYZ", "Toronto", "CA", 43.68, -79.63),
    ("LIS", "Lisboa", "PT", 38.77, -9.13),
    ("OPO", "Porto", "PT", 41.24, -8.68),
    ("MAD", "Madri", "ES", 40.49, -3.57),
    ("BCN", "Barcelona", "ES", 41.30, 2.08),
    ("CDG", "Paris", "FR", 49.01, 2.55),
    ("LHR", "Londres", "GB", 51.47, -0.45),
    ("FCO", "Roma", "IT", 41.80, 12.25),
    ("MXP", "Milão", "IT", 45.63, 8.72),
    ("FRA", "Frankfurt", "DE", 50.03, 8.57),
    ("AMS", "Amsterdã", "NL", 52.31, 4.76),
    ("ZRH", "Zurique", "CH", 47.46, 8.55),
    ("IST", "Istambul", "TR", 41.26, 28.74),
    ("DXB", "Dubai", "AE", 25.25, 55.36),
    ("DOH", "Doha", "QA", 25.27, 51.61),
    ("JNB", "Joanesburgo", "ZA", -26.14, 28.25),
    ("NRT", "Tóquio", "JP", 35.77, 140.39),
    ("SYD", "Sydney", "AU", -33.95, 151.18),
]

AIRPORTS: dict[str, Airport] = {row[0]: Airport(*row) for row in _DATA}


def get(code: str) -> Airport | None:
    return AIRPORTS.get(code.upper())


def label(code: str) -> str:
    airport = get(code)
    return f"{code} ({airport.city})" if airport else code


def country(code: str) -> str | None:
    airport = get(code)
    return airport.country if airport else None


def distance_km(a: str, b: str) -> float:
    """Distância do grande círculo. Para códigos fora da tabela, um valor estável."""
    pa, pb = get(a), get(b)
    if pa is None or pb is None:
        digest = hashlib.sha256(f"{min(a, b)}{max(a, b)}".encode()).digest()
        return 800 + int.from_bytes(digest[:2], "big") % 9000
    lat1, lon1, lat2, lon2 = map(math.radians, (pa.lat, pa.lon, pb.lat, pb.lon))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6371 * math.asin(math.sqrt(h))
