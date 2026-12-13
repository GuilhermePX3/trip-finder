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


_FACTORIES: dict[str, Callable[[], Provider]] = {"mock": _mock, "duffel": _duffel}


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
