# Changelog

As versões seguem o [versionamento semântico](https://semver.org/lang/pt-BR/).

## [0.1.0] - 2026-12-13

Primeira versão.

- CLI `trip-finder` com os comandos `search` (datas fixas), `dates` (dia mais barato num
  intervalo) e `compare` (vários destinos), mais `cache clear` e `cache purge`.
- Servidor MCP `trip-finder-mcp` por stdio, com as ferramentas `search_flights`,
  `cheapest_dates` e `compare_destinations`.
- Provedores `mock` (padrão, preços simulados) e `duffel` (dados reais com token).
- Conversão para BRL com cotações configuráveis e cache em SQLite.
