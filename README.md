# trip-finder

Busca de passagens aéreas mais baratas, conta de milhas e busca de oportunidades, pela linha
de comando ou por um servidor MCP que qualquer sessão do Claude pode usar para planejar
viagens.

A ferramenta só pesquisa. Ela não reserva, não compra e não envia alertas.

- Ida ou ida e volta.
- Datas fixas ou intervalo flexível (o dia mais barato).
- Vários destinos na mesma busca.
- Filtros: escalas, preço máximo, passageiros (adultos, crianças, bebês) e cabine.
- Preços em BRL, do mais barato para o mais caro.
- Cache em SQLite para consultas repetidas.
- Provedores plugáveis: `mock` (padrão, sem chave), `duffel` e `serpapi` (Google Flights).
- Milhas: custo efetivo de uma emissão (milhas x milheiro + taxas) contra o preço em
  dinheiro, e quanto rende cada 1.000 milhas.
- Oportunidades: datas bem abaixo do preço habitual da rota e emissões em milhas que rendem
  bem mais que o normal.

## Instalação

É preciso ter Python 3.11 ou mais recente.

### Para usar (versão publicada)

Instale uma versão fixa a partir das [releases](https://github.com/GuilhermePX3/trip-finder/releases),
com [pipx](https://pipx.pypa.io) ou [uv](https://docs.astral.sh/uv/). Cada um cria um
ambiente isolado e põe os comandos no `PATH`:

```bash
# pipx
pipx install "git+https://github.com/GuilhermePX3/trip-finder.git@v0.1.0"

# ou uv
uv tool install "git+https://github.com/GuilhermePX3/trip-finder.git@v0.1.0"
```

Para atualizar, rode o mesmo comando com a tag nova e `--force`. Cada release também traz o
wheel (`.whl`) e o código-fonte (`.tar.gz`) prontos, para instalar sem git:
`pipx install trip_finder-0.1.0-py3-none-any.whl`.

### Para desenvolver

```bash
git clone https://github.com/GuilhermePX3/trip-finder.git
cd trip-finder
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e .
cp .env.example .env             # opcional: só é necessário para mudar a configuração
```

A instalação cria 2 comandos: `trip-finder` (CLI) e `trip-finder-mcp` (servidor MCP).

## Uso da CLI

Sem configuração, a ferramenta usa o provedor `mock`. Os preços dele são **simulados**, e a
CLI mostra um aviso. Para preços reais, configure a Duffel (veja abaixo).

Datas: `AAAA-MM-DD` ou `DD/MM/AAAA`. Aeroportos: código IATA de 3 letras (GRU, GIG, LIS).

### Datas fixas

```bash
# Só ida
trip-finder search GRU LIS --depart 2027-03-10

# Ida e volta, 2 adultos e 1 criança, no máximo 1 escala, até R$ 15.000
trip-finder search GRU LIS --depart 2027-03-10 --return 2027-03-24 \
  --adults 2 --children 1 --max-stops 1 --max-price 15000
```

### Dia mais barato num intervalo

```bash
# Ida em qualquer dia de abril, só ida
trip-finder dates GRU REC --from 2027-04-01 --to 2027-04-30

# Ida em abril e volta 7 dias depois
trip-finder dates GRU REC --from 2027-04-01 --to 2027-04-30 --trip-days 7

# Ida em abril, viagem de 5 a 8 dias (testa todas as durações)
trip-finder dates GRU REC --from 2027-04-01 --to 2027-04-10 --trip-days 5 --trip-days-max 8
```

### Vários destinos

```bash
trip-finder compare GRU LIS,MAD,CDG,MIA,EZE --from 2027-05-01 --to 2027-05-07 --trip-days 10
```

### Oportunidades

```bash
# Datas de março bem abaixo do habitual, para 3 destinos, volta 7 dias depois
trip-finder deals GRU REC,SSA,LIS --from 2027-03-01 --to 2027-03-31 --trip-days 7

# O mesmo, com as emissões em milhas que rendem mais (só ida, Smiles e Azul)
trip-finder deals GRU REC,SSA --from 2027-03-01 --to 2027-03-31 --miles --programs smiles,azul
```

Uma data é oportunidade quando o preço fica pelo menos 15% abaixo da mediana das datas do
intervalo (`--min-discount` muda o valor). Com o provedor `serpapi`, a data mais barata
também é comparada com a faixa típica que o Google Flights mostra para a rota
(`--no-insights` desliga essa consulta extra).

Uma emissão em milhas é oportunidade quando cada 1.000 milhas rendem pelo menos 1,2 vez o
milheiro de referência do programa (`--min-ratio`), ou quando pede pelo menos 25% menos
milhas que a mediana do programa no intervalo.

### Milhas

```bash
# Assentos em milhas em março, cada um comparado com a tarifa em dinheiro do mesmo dia
trip-finder awards GRU REC --from 2027-03-01 --to 2027-03-31

# Conta de uma emissão que você viu no site do programa
trip-finder miles-value --program azul --miles 30000 --taxes 45 --cash 1100
```

O `miles-value` não consulta nada: ele faz a conta com os números que você informa. Use-o
para os programas que nenhuma fonte cobre (por exemplo, LATAM Pass). Exemplo de saída para
a linha acima: custo efetivo de R$ 525,00 (30 x R$ 16 + R$ 45), economia de R$ 575,00 e
R$ 35,17 por 1.000 milhas, 2,2 vezes o milheiro de referência: milhas compensam.

As contas de milhas são por passageiro e só de ida, porque é assim que os programas mostram
as emissões. Os valores ficam em BRL.

### Outras opções

| Opção | Efeito |
|---|---|
| `--adults`, `--children`, `--infants` | Passageiros. Crianças: 2 a 11 anos. Bebês: de colo. Máximo: 9. |
| `--cabin` | `economy`, `premium_economy`, `business` ou `first`. |
| `--max-stops` | Máximo de escalas. `0` = só voos diretos. |
| `--max-price` | Preço total máximo, na moeda de exibição (padrão BRL). |
| `--provider` | `mock`, `duffel` ou `serpapi`. Substitui `TRIP_FINDER_PROVIDER`. |
| `--award-provider` | `mock` ou `seats_aero` (`awards` e `deals`). Substitui `TRIP_FINDER_AWARD_PROVIDER`. |
| `--programs` | Programas de milhas, separados por vírgula: `smiles,azul`. |
| `--milheiro` | Valor de 1.000 milhas em R$ para a consulta. Substitui a tabela de referência. |
| `--no-cache` | Consulta o provedor e não usa o cache. |
| `--json` | Saída em JSON, em vez da tabela. |
| `--limit` | Quantas linhas mostrar (`search` e `dates`). |

Limites: o intervalo de ida tem no máximo 62 dias, e cada comando faz no máximo 150
consultas ao provedor.

`trip-finder providers` lista os provedores de dinheiro e de milhas.

Cache: `trip-finder cache clear` apaga tudo; `trip-finder cache purge` apaga só os
registros expirados.

## Provedor Duffel (preços reais)

### Por que a Duffel

Situação em dezembro de 2026:

- **Amadeus Self-Service:** fechou em 17/07/2026. As chaves self-service foram desativadas,
  e só o plano Enterprise (com contrato) continua.
- **Kiwi.com (Tequila):** desde 2024, parceiros novos só entram por convite.
- **Duffel:** aceita cadastro sem contrato e tem um modo de teste grátis. Por isso, a
  Duffel é o provedor real desta ferramenta.

### Cadastro e chave

1. Crie uma conta em <https://app.duffel.com>.
2. No painel, ligue o modo de teste (**Test mode**).
3. Abra **Developers → Access tokens** e crie um token. O token de teste começa com
   `duffel_test_`.
4. Coloque o token no `.env`:

   ```bash
   TRIP_FINDER_PROVIDER=duffel
   DUFFEL_ACCESS_TOKEN=duffel_test_...
   ```

5. Teste: `trip-finder search GRU LIS --depart 2027-03-10`

Atenção:

- **No modo de teste, os voos não são reais.** A Duffel só devolve ofertas da companhia
  fictícia "Duffel Airways", e os preços e horários também não são reais. O modo de teste
  serve para conferir a integração.
- **Para preços reais, é preciso um token de produção** (`duffel_live_...`). A Duffel
  pede a verificação da conta antes de liberar o modo de produção. Confira as condições e
  os limites de busca atuais em <https://duffel.com/pricing>.
- A Duffel devolve os preços na moeda da oferta (por exemplo, USD ou EUR). A ferramenta
  converte para BRL com uma tabela local de cotações aproximadas. Para valores atuais,
  defina `TRIP_FINDER_FX_RATES` (por exemplo, `USD=5.40,EUR=5.85`). Na saída JSON, o
  preço original aparece em `original_price` e `original_currency`.
- Cada data de um intervalo é 1 busca na Duffel. Um mês inteiro com ida e volta é cerca de
  30 buscas. O cache evita repetir buscas iguais dentro do prazo de validade.

## Google Flights pela SerpApi

O Google Flights não tem API pública. A [SerpApi](https://serpapi.com) lê os resultados do
Google Flights e devolve em JSON. É a fonte de preços reais mais simples para quem está no
Brasil.

O que a ferramenta usa:

- **Busca por datas:** as ofertas do Google Flights, com o link para abrir a busca no site.
- **Faixa típica de preço:** o Google Flights diz se o preço está baixo, típico ou alto para
  a rota. O `deals` usa essa leitura.
- **Calendário de preços:** o menor preço de cada dia de um intervalo, numa só chamada. O
  `deals` e o `awards` usam o calendário, por isso um mês inteiro custa 1 busca por destino.

Limites:

- O Google Flights reúne as tarifas das companhias e das agências. As promoções que saem só
  no site ou no app de uma companhia podem não aparecer.
- Na ida e volta, a resposta traz os voos de ida e o preço total da viagem. A ferramenta
  mostra o trecho de ida e uma nota; os voos de volta ficam no link do Google Flights.
- Os comandos `search`, `dates` e `compare` fazem 1 busca por data, como na Duffel.

### Cadastro e chave

1. Crie uma conta em <https://serpapi.com/users/sign_up>.
2. Copie a chave em **Dashboard → Your Private API Key** (<https://serpapi.com/manage-api-key>).
3. Coloque a chave no `.env` (ou no `env` do servidor MCP):

   ```bash
   TRIP_FINDER_PROVIDER=serpapi
   SERPAPI_API_KEY=...
   ```

4. Teste: `trip-finder search GRU REC --depart 2027-03-10`

Custo (página de preços em 12/12/2026): o plano grátis dá 250 buscas por mês; o Starter
custa US$ 25 por mês para 1.000 buscas. Buscas que a SerpApi devolve do cache dela, e buscas
com erro, não contam. O cache local da ferramenta também evita repetir buscas. Confira os
valores atuais em <https://serpapi.com/pricing>.

## Milhas pelo Seats.aero

### Fontes de milhas

Situação em dezembro de 2026:

- **Smiles, LATAM Pass e Azul Fidelidade:** não têm API pública. A ferramenta não lê os
  sites desses programas.
- **[Seats.aero](https://seats.aero):** junta a disponibilidade de assentos em milhas de
  vários programas, com API para assinantes Pro. Cobre Smiles e Azul (Tudo Azul), além de
  programas estrangeiros como TAP Miles&Go, Flying Blue, Aeroplan, United, American e
  outros. **Não cobre LATAM Pass.**
- **LATAM Pass:** sem fonte automática. Use o `miles-value` com os números do site.

### Cadastro e chave

1. Crie uma conta em <https://seats.aero> e assine o plano **Pro**. A API só funciona no
   Pro (US$ 12,99 por mês ou US$ 109,99 por ano, em 9/11/2026). Confira o valor atual no
   site antes de assinar.
2. Gere a chave em **Settings → API** (<https://seats.aero/settings>).
3. Coloque a chave no `.env` (ou no `env` do servidor MCP):

   ```bash
   TRIP_FINDER_AWARD_PROVIDER=seats_aero
   SEATS_AERO_API_KEY=pro_...
   ```

4. Teste: `trip-finder awards GRU LIS --from 2027-03-01 --to 2027-03-31`

Atenção:

- Os termos do Seats.aero permitem até 1.000 chamadas por dia no Pro, só para uso pessoal
  (não comercial). Cada busca da ferramenta é de 1 a 4 chamadas.
- Os dados vêm do cache do Seats.aero e podem ter algumas horas. A coluna `updated_at` do
  JSON diz quando o assento foi visto. Confirme no site do programa antes de transferir
  pontos ou emitir.
- A API não diz a unidade das taxas. A ferramenta trata o valor como centavos (por exemplo,
  `4590` BRL = R$ 45,90), como nos exemplos da documentação. Se as taxas parecerem 100
  vezes maiores ou menores, avise.

Sem chave, o provedor de milhas é o `mock`, com milhas e taxas **simuladas**.

### Milheiro de referência

O milheiro é o valor de 1.000 milhas em reais. A ferramenta usa este valor para o custo
efetivo e para dizer se uma emissão rende acima do normal. Não há API de cotação de
milheiro, então os valores vêm de uma tabela:

| Programa | Padrão |
|---|---|
| Smiles (`smiles`) | R$ 16,00 |
| LATAM Pass (`latam`) | R$ 25,50 |
| Azul Fidelidade (`azul`) | R$ 16,00 |

Os padrões são as cotações médias publicadas pelo site Cartões e Viagens em
03/06/2026. Para usar o seu valor (por exemplo, o preço que você pagou nas milhas), defina
`TRIP_FINDER_MILHEIRO`:

```bash
TRIP_FINDER_MILHEIRO=smiles=17.5,azul=15,tap=45
```

Os programas estrangeiros não têm padrão. Sem valor na tabela, a ferramenta mostra quanto
rende cada 1.000 milhas, mas não calcula o custo efetivo nem o veredito.

## Configuração

Variáveis de ambiente (ou arquivo `.env` na pasta onde o comando roda):

| Variável | Padrão | Efeito |
|---|---|---|
| `TRIP_FINDER_PROVIDER` | `mock` | Provedor de dinheiro: `mock`, `duffel` ou `serpapi`. |
| `DUFFEL_ACCESS_TOKEN` | (vazio) | Token da Duffel. |
| `SERPAPI_API_KEY` | (vazio) | Chave da SerpApi. |
| `TRIP_FINDER_SERPAPI_GL` | `br` | País da busca no Google Flights. |
| `TRIP_FINDER_SERPAPI_HL` | (vazio) | Idioma da busca no Google Flights, ex.: `pt-BR`. |
| `TRIP_FINDER_AWARD_PROVIDER` | `mock` | Provedor de milhas: `mock` ou `seats_aero`. |
| `SEATS_AERO_API_KEY` | (vazio) | Chave da API do Seats.aero (plano Pro). |
| `TRIP_FINDER_MILHEIRO` | (tabela acima) | Milheiro em R$ por programa: `smiles=16,azul=15`. |
| `TRIP_FINDER_CURRENCY` | `BRL` | Moeda de exibição. |
| `TRIP_FINDER_FX_RATES` | (tabela interna) | Cotações: quantos BRL vale 1 unidade de cada moeda. |
| `TRIP_FINDER_CACHE_PATH` | `~/.cache/trip-finder/cache.sqlite3` | Arquivo do cache. |
| `TRIP_FINDER_CACHE_TTL` | `3600` | Validade do cache, em segundos. `0` desliga o cache. |
| `TRIP_FINDER_MAX_WORKERS` | `4` | Buscas em paralelo nos intervalos de datas. |

## Servidor MCP

O comando `trip-finder-mcp` inicia um servidor MCP por stdio (SDK oficial `mcp`, versão
2.x). Ele tem 6 ferramentas, todas com saída JSON:

| Ferramenta | O que faz |
|---|---|
| `search_flights` | Datas fixas, só ida ou ida e volta. |
| `cheapest_dates` | Dia mais barato num intervalo de ida. `trip_days` define a volta. |
| `compare_destinations` | O destino mais barato de uma lista, no mesmo intervalo. |
| `find_deals` | Datas bem abaixo do habitual por destino e, com `include_miles`, emissões em milhas que rendem mais. |
| `search_awards` | Assentos em milhas num intervalo, cada um com a conta contra o preço em dinheiro. |
| `miles_value` | A conta de uma emissão que o usuário viu: custo efetivo, economia e veredito. |

Use o caminho completo do comando. Para ver o caminho, rode `which trip-finder-mcp`
(Windows: `where trip-finder-mcp`). Com pipx ou uv, o comando fica em `~/.local/bin/`; numa
instalação de desenvolvimento, rode com o ambiente virtual ativo.

O servidor pode iniciar em qualquer pasta. Por isso, passe a configuração por variáveis de
ambiente na configuração do cliente, e não pelo `.env`.

### Claude Code

```bash
# Com o mock (sem chave), para todos os seus projetos:
claude mcp add --scope user trip-finder -- /caminho/para/trip-finder/.venv/bin/trip-finder-mcp

# Com a Duffel:
claude mcp add --scope user trip-finder \
  -e TRIP_FINDER_PROVIDER=duffel \
  -e DUFFEL_ACCESS_TOKEN=duffel_test_... \
  -- /caminho/para/trip-finder/.venv/bin/trip-finder-mcp

# Com o Google Flights (SerpApi) e as milhas do Seats.aero:
claude mcp add --scope user trip-finder \
  -e TRIP_FINDER_PROVIDER=serpapi \
  -e SERPAPI_API_KEY=... \
  -e TRIP_FINDER_AWARD_PROVIDER=seats_aero \
  -e SEATS_AERO_API_KEY=pro_... \
  -- /caminho/para/trip-finder/.venv/bin/trip-finder-mcp
```

Confira com `claude mcp list`. Numa sessão, `/mcp` mostra o servidor e as ferramentas.
Exemplo de pedido: "Qual é o dia mais barato para ir de GRU a Lisboa em março de 2027,
voltando 10 dias depois?" ou "Tem alguma emissão boa em milhas de GRU para Recife em
março?"

### Claude Desktop

Abra **Settings → Developer → Edit Config**. O arquivo é:

- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`

Adicione o servidor:

```json
{
  "mcpServers": {
    "trip-finder": {
      "command": "/caminho/para/trip-finder/.venv/bin/trip-finder-mcp",
      "env": {
        "TRIP_FINDER_PROVIDER": "duffel",
        "DUFFEL_ACCESS_TOKEN": "duffel_test_..."
      }
    }
  }
}
```

No Windows, o comando fica em `C:\\caminho\\para\\trip-finder\\.venv\\Scripts\\trip-finder-mcp.exe`.
Para usar o mock, remova o bloco `env`. Reinicie o Claude Desktop depois de salvar.

## Desenvolvimento

```bash
pip install -e ".[dev]"
pytest            # testes com o mock e com respostas gravadas dos provedores
ruff check .      # lint
ruff format .     # formatação
```

Os testes não acessam a rede. As fixtures da SerpApi e do Seats.aero
(`tests/fixtures/serpapi_*.json` e `tests/fixtures/seats_aero_*.json`) também seguem a
documentação de cada API e não vieram de chamadas reais. Os testes da Duffel usam `httpx.MockTransport` e a fixture
`tests/fixtures/duffel_offer_request_gru_lis.json`. Essa fixture segue o formato da
documentação da API da Duffel, mas não veio de uma chamada real. Para gravar uma resposta
real, use:

```bash
DUFFEL_ACCESS_TOKEN=duffel_test_... python scripts/record_duffel_fixture.py GRU LIS 2027-03-10
```

### Nova versão

1. Mude `__version__` em `src/trip_finder/__init__.py` (o `pyproject.toml` lê dali).
2. Acrescente a seção da versão no `CHANGELOG.md`, no formato `## [X.Y.Z] - AAAA-MM-DD`.
3. Faça o commit na `main` e envie uma tag: `git tag vX.Y.Z && git push origin vX.Y.Z`.

O workflow `Release` confere se a tag bate com a versão e com o changelog, roda os testes,
gera o wheel e o sdist, testa a instalação e cria a GitHub Release com os arquivos.

### Novo provedor

1. Crie `src/trip_finder/providers/<nome>.py` com uma classe que tenha `name`,
   `search(query) -> list[Offer]` e `close()` (veja `providers/base.py`).
2. Registre a classe em `providers/registry.py`.

O provedor devolve as ofertas na moeda dele. O serviço converte a moeda, filtra, ordena e
guarda no cache.

### Estrutura

```
src/trip_finder/
  models.py       dados: busca, passageiros, oferta, trecho, segmento, preço por data
  service.py      cache, conversão, filtros, ordenação, intervalos de datas
  cache.py        cache SQLite
  fx.py           conversão de moeda
  airports.py     tabela de aeroportos (mock e nomes de cidades)
  cli.py          CLI trip-finder
  mcp_server.py   servidor MCP trip-finder-mcp
  miles.py        milheiro de referência e conta de milhas contra dinheiro
  deals.py        busca de oportunidades em dinheiro e em milhas
  providers/      preços em dinheiro: base, registro, mock, duffel e serpapi
  awards/         assentos em milhas: base, registro, mock e seats_aero
```
