# Facebook Community Scout

Finds public Facebook groups that are popular with a target audience and ranks them with an
explainable score. The bundled audience profile targets **men in the United States aged 35+**.

- **Pluggable data providers**: Apify, SerpApi, Brave Search and ScrapeCreators. An offline
  `fake` provider makes everything work before you have any API key.
- **Desktop app**: native window UI via NiceGUI (`scout ui` / `scout-gui`).
- **Four interfaces over one service**: CLI (`scout`), desktop UI, HTTP API (FastAPI) and MCP
  server for AI agents.
- **Cost control**: every run is estimated first and refused above a budget cap.
- **Config as data**: audiences, niches, weights and prices live in YAML, not code.

> Facebook does not expose member age, gender or country. Audience fit is inferred from niche
> topics, US location signals and the wording of each group's name and description. See
> [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#scoring).

## Quick start (no keys needed)

```bash
make install                      # uv venv + editable install with dev tools
uv pip install -e ".[gui]"        # desktop UI (optional)
scout ui                          # open the desktop app (sample data / fake provider)
.venv/bin/scout providers         # which providers exist and which have keys
.venv/bin/scout queries --max-queries 10
.venv/bin/scout search --yes --export exports/demo.csv   # runs on offline sample data
.venv/bin/scout show latest
```

## Commands

| Command | What it does |
|---|---|
| `scout providers` | Lists providers, the active one, and whether its key is set |
| `scout audiences` | Lists audience profiles in `config/audiences/` |
| `scout queries` | Shows the search queries an audience generates |
| `scout estimate` | Estimates the cost of a search (no paid calls) |
| `scout cost -c 500` | Projects the cost of ending up with 500 ranked groups |
| `scout search` | Runs discovery, enrichment, scoring and ranking; asks before paid calls |
| `scout runs` / `scout show [RUN_ID]` | Lists runs / shows a run's ranked results |
| `scout export out.csv --run RUN_ID` | Exports results to `.csv`, `.json` or `.jsonl` |
| `scout top` | Best groups across all runs |
| `scout ui` | Desktop app (native window; `--browser` for a browser tab) |
| `scout api` | Serves the HTTP API (docs at `http://127.0.0.1:8000/docs`) |
| `scout mcp` | Runs the MCP server over stdio |

Useful `search` options: `--provider apify|serpapi|brave|fake`, `--enricher scrapecreators|none`,
`--niche fishing` (repeatable), `--location Texas` (repeatable), `--term "deer camp"`,
`--max-items 300`, `--max-spend 5`, `--dry-run`, `--json`.

## Choosing a provider

| Provider | Role | Free allowance | What you get |
|---|---|---|---|
| `apify` | discovery | $5 usage every month | Groups plus exact member count, posts per day, privacy, location |
| `serpapi` | discovery | 250 searches every month | Group links from Google; member counts only when the snippet shows them |
| `brave` | discovery | $5 every month (~1,000 searches) | Group links from Brave; member counts only when the snippet shows them |
| `scrapecreators` | enrichment | 100 credits once | Exact member count and activity for the best candidates |
| `fake` | both | unlimited | Offline sample data for tests and demos |

The most complete single option is `apify`. The all-US-company option is `serpapi` or `brave`
for discovery plus `scrapecreators` for enrichment.

## Costs

`scout cost -c <N>` prints the estimate for any provider. Approximate totals to end up with N
ranked groups (about 3 candidates per kept group):

| Groups kept | Apify | SerpApi + ScrapeCreators | Brave + ScrapeCreators |
|---|---|---|---|
| 100 | $0.79 - $1.52 | $0.91 - $2.10 | $0.46 - $0.73 |
| 500 | $3.94 - $7.58 | $4.54 - $10.45 | $2.26 - $3.61 |
| 1,000 | $7.88 - $15.15 | $9.07 - $20.87 | $4.52 - $7.22 |

Free allowances are not subtracted. Details and assumptions are in [docs/COSTS.md](docs/COSTS.md).

## Integrating with agents

- **MCP**: copy [mcp.example.json](mcp.example.json) into your MCP client config and set the
  paths. Tools: `list_providers`, `list_audiences`, `estimate_search`, `project_cost`,
  `search_communities`, `list_runs`, `get_run`, `top_communities`.
- **HTTP**: `scout api`, then `POST /search`, `POST /estimate`, `POST /cost-projection`,
  `GET /runs/{id}`, `GET /communities`. OpenAPI schema at `/openapi.json`.
- **CLI**: every command accepts `--json` for machine-readable output.
- **Python**: `from community_scout.service import ScoutService, SearchRequest`.

See [AGENTS.md](AGENTS.md) for agent-facing usage rules and how to change the code safely.

## Project layout

```
config/settings.yaml                  provider choice, budget, pipeline thresholds, prices
config/audiences/us_men_35_plus.yaml  niches, search terms, signals, scoring weights
src/community_scout/
  service.py            single entry point used by every interface
  pipeline.py           discover -> dedupe -> enrich top N -> filter -> score -> rank
  audience/             profile loading, query builder, scorer, US geo signals
  providers/            provider protocol, registry and one module per provider
  storage/              SQLite run history and CSV/JSON exporters
  interfaces/           cli.py, api.py, mcp_server.py
  cost.py               estimates, projections and the budget guard
tests/                  offline tests with recorded provider responses
docs/                   architecture, providers, costs
```

## Desktop executable

```bash
uv pip install -e ".[gui]"
scout ui                 # native window (Linux, macOS, Windows)
scout ui --browser       # same UI in your browser at http://127.0.0.1:8765

# Single-file binary (includes config/; place .env next to the binary)
make build-exe           # output: dist/scout-gui (Linux)

# Windows .exe: download from GitHub Actions → workflow "Build Windows executable"
# → artifact `scout-gui-windows` (zip with scout-gui.exe + config/).
```

The UI has tabs for **Search** (estimate, run, sortable grid, CSV export), **History** (reload past
runs) and **Leaderboard** (best groups across runs).

## Windows (PC) — atualizar e abrir sem baixar ZIP de novo

**Duplo clique** em `RODAR-SCOUT.bat` na pasta do projeto (onde está o `.env`). Isso sincroniza com o
GitHub, instala dependências e abre o app no navegador.

Se a pasta em Downloads estiver bagunçada (ZIP + Git), o script clona uma cópia limpa em
`%USERPROFILE%\facebookscraper`, copia `.env` e `data\` para lá e segue dali.

No Windows, o **Cursor** costuma usar a porta **8765** — o app local abre em **http://127.0.0.1:8767**
(padrão do `RODAR-SCOUT.bat`). Se a porta estiver ocupada, feche o terminal antigo com **Ctrl+C**.

### Apify: busca por nicho digitado e recarga

- Deixe **Interesses** vazio e preencha **Seus termos de busca** (ex. namoro, solteiros) — só esses termos
  vão para o Apify.
- Use o perfil **Audience** `us_singles_35_plus` para namoro/encontros ou qualquer outro perfil + termos livres.
- **Estimate** mostra a lista exata de queries antes de gastar.
- Saldo mensal aparece no selo **Apify $usado / $limite**.
- Se o saldo acabar: [console.apify.com/billing](https://console.apify.com/billing) → recarregar → rodar de novo.
  No `.env` você pode subir `SCOUT_MAX_SPEND_USD` e `SCOUT_MAX_ITEMS` para buscas grandes.

## Development

```bash
make check     # ruff lint + format check, mypy --strict, pytest
make format
make ui        # launch desktop during development
docker build -t fb-community-scout . && docker run --env-file .env -p 8000:8000 fb-community-scout
```

## Responsible use

Only public group metadata is collected; no member lists or personal data. Respect Meta's
terms, each group's rules and the laws that apply to you.

## Final step: add your keys

Everything above works without keys. When you are ready for real data:

1. `cp .env.example .env`
2. Create an account with the provider you chose and paste its key:
   - Apify: `APIFY_TOKEN` from https://console.apify.com/settings/integrations
   - SerpApi: `SERPAPI_API_KEY` from https://serpapi.com/manage-api-key
   - Brave: `BRAVE_SEARCH_API_KEY` from https://api-dashboard.search.brave.com/app/keys
   - ScrapeCreators (optional enricher): `SCRAPECREATORS_API_KEY` from https://app.scrapecreators.com
3. Set `SCOUT_PROVIDER` (and `SCOUT_ENRICHER` if you use one) in `.env`.
4. Check with `scout providers`, then start small:
   `scout search --max-items 20 --max-spend 0.50`.
