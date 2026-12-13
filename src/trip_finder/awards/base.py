"""Interface comum dos provedores de milhas."""

from __future__ import annotations

from datetime import date
from typing import Protocol, runtime_checkable

from ..miles import AwardOption
from ..models import Cabin


@runtime_checkable
class AwardProvider(Protocol):
    """Devolve assentos em milhas (por passageiro, só ida) num intervalo de datas.

    `programs` diz quais programas o provedor cobre (None: não se sabe).
    """

    name: str
    programs: frozenset[str] | None

    def search_awards(
        self,
        origin: str,
        destination: str,
        depart_from: date,
        depart_to: date,
        cabin: Cabin = Cabin.ECONOMY,
        programs: list[str] | None = None,
    ) -> list[AwardOption]: ...

    def close(self) -> None: ...
