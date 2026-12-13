# Changelog

As versões seguem o [versionamento semântico](https://semver.org/lang/pt-BR/).

## [Não lançado]

- Provedor `serpapi`: preços do Google Flights pela SerpApi, com a faixa típica de preço da
  rota e o calendário de preços (1 chamada para um intervalo inteiro).
- Milhas: comando `miles-value` e ferramenta MCP `miles_value`, com o custo efetivo
  (milhas x milheiro + taxas) contra o preço em dinheiro. Milheiro configurável em
  `TRIP_FINDER_MILHEIRO`.
- Assentos em milhas: comando `awards` e ferramenta MCP `search_awards`, com os provedores
  `mock` e `seats_aero` (Seats.aero Pro).
- Oportunidades: comando `deals` e ferramenta MCP `find_deals`, com datas bem abaixo do
  preço habitual e emissões em milhas que rendem mais.
- `trip-finder providers` lista também os provedores de milhas.

## [0.1.0] - 2026-12-13

Primeira versão.

- CLI `trip-finder` com os comandos `search` (datas fixas), `dates` (dia mais barato num
  intervalo) e `compare` (vários destinos), mais `cache clear` e `cache purge`.
- Servidor MCP `trip-finder-mcp` por stdio, com as ferramentas `search_flights`,
  `cheapest_dates` e `compare_destinations`.
- Provedores `mock` (padrão, preços simulados) e `duffel` (dados reais com token).
- Conversão para BRL com cotações configuráveis e cache em SQLite.
