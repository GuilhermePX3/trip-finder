"""Escolha do provedor de milhas pelo nome."""

from __future__ import annotations

import os
from collections.abc import Callable

from ..models import SearchError
from .base import AwardProvider


def _mock() -> AwardProvider:
    from .mock import MockAwardProvider

    return MockAwardProvider()


def _seats_aero() -> AwardProvider:
    from .seats_aero import SeatsAeroProvider

    key = os.environ.get("SEATS_AERO_API_KEY", "").strip()
    if not key:
        raise SearchError(
            "O provedor de milhas seats_aero precisa de SEATS_AERO_API_KEY. Veja o README "
            "(seção Milhas pelo Seats.aero) ou use --award-provider mock."
        )
    return SeatsAeroProvider(key)


_FACTORIES: dict[str, Callable[[], AwardProvider]] = {"mock": _mock, "seats_aero": _seats_aero}


def available_award_providers() -> list[str]:
    return sorted(_FACTORIES)


def create_award_provider(name: str | None = None) -> AwardProvider:
    key = (name or os.environ.get("TRIP_FINDER_AWARD_PROVIDER") or "mock").strip().lower()
    factory = _FACTORIES.get(key.replace("-", "_").replace(".", "_"))
    if factory is None:
        raise SearchError(
            f"Provedor de milhas desconhecido: {key!r}. "
            f"Opções: {', '.join(available_award_providers())}."
        )
    return factory()
