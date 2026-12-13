"""Escolha do provedor pelo nome."""

from __future__ import annotations

import os
from collections.abc import Callable

from ..models import SearchError
from .base import Provider


def _mock() -> Provider:
    from .mock import MockProvider

    return MockProvider()


def _duffel() -> Provider:
    from .duffel import DuffelProvider

    token = os.environ.get("DUFFEL_ACCESS_TOKEN", "").strip()
    if not token:
        raise SearchError(
            "O provedor duffel precisa de DUFFEL_ACCESS_TOKEN. Veja o README (seção Duffel) "
            "ou use --provider mock."
        )
    return DuffelProvider(token)


def _serpapi() -> Provider:
    from .serpapi import SerpApiProvider

    key = os.environ.get("SERPAPI_API_KEY", "").strip()
    if not key:
        raise SearchError(
            "O provedor serpapi precisa de SERPAPI_API_KEY. Veja o README (seção Google "
            "Flights pela SerpApi) ou use --provider mock."
        )
    return SerpApiProvider(
        key,
        currency=os.environ.get("TRIP_FINDER_CURRENCY", "BRL"),
        gl=os.environ.get("TRIP_FINDER_SERPAPI_GL", "br").strip() or "br",
        hl=os.environ.get("TRIP_FINDER_SERPAPI_HL", "").strip() or None,
    )


_FACTORIES: dict[str, Callable[[], Provider]] = {
    "mock": _mock,
    "duffel": _duffel,
    "serpapi": _serpapi,
}


def available_providers() -> list[str]:
    return sorted(_FACTORIES)


def create_provider(name: str | None = None) -> Provider:
    key = (name or os.environ.get("TRIP_FINDER_PROVIDER") or "mock").strip().lower()
    factory = _FACTORIES.get(key)
    if factory is None:
        raise SearchError(
            f"Provedor desconhecido: {key!r}. Opções: {', '.join(available_providers())}."
        )
    return factory()
