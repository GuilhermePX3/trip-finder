"""Cache SQLite das respostas dos provedores.

O cache guarda as ofertas brutas (na moeda do provedor), antes de filtros e conversão.
Assim, a mesma consulta com outro preço máximo ou outra moeda usa o mesmo registro.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from .models import Offer, SearchQuery

_SCHEMA = """
CREATE TABLE IF NOT EXISTS offers_cache (
    key TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    query TEXT NOT NULL,
    offers TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS json_cache (
    key TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    provider TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at REAL NOT NULL
);
"""


def default_cache_path() -> Path:
    return Path.home() / ".cache" / "trip-finder" / "cache.sqlite3"


class OfferCache:
    def __init__(self, path: str | Path, ttl_seconds: int = 3600) -> None:
        self.ttl = ttl_seconds
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    @staticmethod
    def make_key(provider: str, query: SearchQuery) -> tuple[str, str]:
        query_json = json.dumps(query.cache_key(), sort_keys=True)
        digest = hashlib.sha256(f"{provider}|{query_json}".encode()).hexdigest()
        return digest, query_json

    @property
    def enabled(self) -> bool:
        return self.ttl > 0

    def get(self, provider: str, query: SearchQuery) -> list[Offer] | None:
        if not self.enabled:
            return None
        key, _ = self.make_key(provider, query)
        with self._lock:
            row = self._conn.execute(
                "SELECT offers, created_at FROM offers_cache WHERE key = ?", (key,)
            ).fetchone()
        if row is None or time.time() - row[1] > self.ttl:
            return None
        return [Offer.from_dict(item) for item in json.loads(row[0])]

    def set(self, provider: str, query: SearchQuery, offers: list[Offer]) -> None:
        if not self.enabled:
            return
        key, query_json = self.make_key(provider, query)
        payload = json.dumps([o.to_dict() for o in offers])
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO offers_cache VALUES (?, ?, ?, ?, ?)",
                (key, provider, query_json, payload, time.time()),
            )
            self._conn.commit()

    # Outros dados em JSON (leitura de preço, calendário, milhas) ------------------------
    @staticmethod
    def _json_key(kind: str, provider: str, params: dict[str, Any]) -> str:
        text = json.dumps(params, sort_keys=True, default=str)
        return hashlib.sha256(f"{kind}|{provider}|{text}".encode()).hexdigest()

    def get_json(self, kind: str, provider: str, params: dict[str, Any]) -> Any | None:
        if not self.enabled:
            return None
        key = self._json_key(kind, provider, params)
        with self._lock:
            row = self._conn.execute(
                "SELECT payload, created_at FROM json_cache WHERE key = ?", (key,)
            ).fetchone()
        if row is None or time.time() - row[1] > self.ttl:
            return None
        return json.loads(row[0])

    def set_json(self, kind: str, provider: str, params: dict[str, Any], payload: Any) -> None:
        if not self.enabled:
            return
        key = self._json_key(kind, provider, params)
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO json_cache VALUES (?, ?, ?, ?, ?)",
                (key, kind, provider, json.dumps(payload), time.time()),
            )
            self._conn.commit()

    def clear(self) -> int:
        with self._lock:
            count = self._conn.execute("DELETE FROM offers_cache").rowcount
            count += self._conn.execute("DELETE FROM json_cache").rowcount
            self._conn.commit()
        return count

    def purge_expired(self) -> int:
        limit = time.time() - self.ttl
        with self._lock:
            count = self._conn.execute(
                "DELETE FROM offers_cache WHERE created_at < ?", (limit,)
            ).rowcount
            count += self._conn.execute(
                "DELETE FROM json_cache WHERE created_at < ?", (limit,)
            ).rowcount
            self._conn.commit()
        return count

    def close(self) -> None:
        with self._lock:
            self._conn.close()
