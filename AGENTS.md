# AGENTS.md

Guidance for AI agents that **use** this tool and for agents that **change** this code.

## Using the tool

Prefer the MCP server (`scout mcp`, see `mcp.example.json`), the desktop UI (`scout ui`), or the
HTTP API (`scout api`). The CLI exposes the same operations with `--json` on every command.

Rules:

1. **Estimate before searching.** Call `estimate_search` (or `project_cost` for "how much for N
   groups") and report the USD range before any `search_communities` call with a paid provider.
2. **Respect the budget.** Searches are refused when the high estimate exceeds `max_spend_usd`
   (default `SCOUT_MAX_SPEND_USD`). Do not raise the budget or use `force` without the user's
   explicit approval.
3. **Start small.** Use `max_items` of 20-50 and a few `niches` for a first paid run.
4. **Use `dry_run=True`** to show the planned queries without spending.
5. **Never print or store API keys.** They are read from `.env` only.
6. **Read results with their score breakdown.** Each result has `popularity`, `activity`,
   `niche_fit`, `us_fit`, `audience_fit` and `notes` explaining the total.

Typical flow: `list_providers` -> `estimate_search(niches=[...], max_items=50)` -> user approval
-> `search_communities(...)` -> `get_run("latest")`.

## Changing the code

Setup and checks:

```bash
make install
make check        # ruff, mypy --strict, pytest (all offline)
```

Architecture: see `docs/ARCHITECTURE.md`. Key boundaries:

- `service.py` is the only module interfaces talk to. New features go there first, then get
  exposed in `interfaces/cli.py`, `interfaces/api.py` and `interfaces/mcp_server.py`.
- Providers never read global state. They receive a `ProviderContext` (HTTP client, key,
  options, prices) and return `Community` models. Add one by following `docs/PROVIDERS.md`.
- Audience behavior (niches, terms, signals, weights) belongs in
  `config/audiences/*.yaml`, not in code. A new audience is a new YAML file.
- Prices belong in `config/settings.yaml` under `pricing`, so estimates stay updatable.

Conventions:

- Python 3.11+, type hints everywhere, `mypy --strict` clean, ruff formatted (line length 100).
- Tests must not touch the network: use `httpx.MockTransport` through `tests/conftest.py`
  (`mock_http`) and add recorded responses under `tests/fixtures/`.
- Provider errors raise `ProviderError`/`MissingCredentialsError` with messages that never
  include keys.
