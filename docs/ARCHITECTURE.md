# Architecture

## Overview

```mermaid
flowchart LR
  subgraph interfaces [Interfaces]
    CLI[cli.py]
    API[api.py]
    MCP[mcp_server.py]
  end
  CLI --> Service
  API --> Service
  MCP --> Service
  Service[service.py] --> QueryBuilder[audience/query_builder.py]
  Service --> Pipeline[pipeline.py]
  Service --> Store[storage/sqlite.py]
  Pipeline --> CostGuard[cost.py]
  Pipeline --> Discovery[DiscoveryProvider]
  Pipeline --> Enricher[EnrichmentProvider]
  Pipeline --> Scorer[audience/scorer.py]
  Discovery --> Apify[apify]
  Discovery --> SerpApi[serpapi]
  Discovery --> Brave[brave]
  Discovery --> Fake[fake]
  Enricher --> ScrapeCreators[scrapecreators]
```

Every interface calls `ScoutService`, so CLI, HTTP and MCP behave the same way. The service
loads settings and the audience profile, builds queries, creates providers through the
registry and runs the pipeline.

## Pipeline

1. **Queries**: `build_queries` expands each niche's `search` terms by the profile's
   `locations` (or `--location`), interleaving niches so a query limit keeps topic variety.
2. **Estimate and budget guard**: the discovery and enrichment providers estimate their cost;
   the run is refused when the high estimate is above `max_spend_usd` (unless forced).
3. **Discovery**: one provider returns candidate groups normalized into `Community` models.
4. **Dedupe**: records are merged by vanity name or numeric group id, keeping the most complete
   values (records with About data win).
5. **Enrichment** (optional): the top `enrich_top_n` candidates that lack About data are sent
   to the enricher for exact member counts and activity.
6. **Filter and rank**: drop groups below `min_members`, with clear non-US signals, or below
   `min_score`, then rank by score and member count.
7. **Persist**: the run report and the best record of each group are stored in SQLite and can
   be exported.

## Scoring

Each component is in [0, 1]. The total is the weighted sum times 100 minus penalties. Weights
are set per audience in YAML (`scoring.weights`) and normalized.

| Component | How it is computed |
|---|---|
| `popularity` | log scale of members: 100 -> 0, 1,000,000 -> 1 |
| `activity` | log scale of posts per day: 0 -> 0, 100+ -> 1; unknown -> `unknown_activity` |
| `niche_fit` | best matching niche weight, more matched terms and niches add a little |
| `us_fit` | 1 with US signals (state names, "City, ST", "USA"), 0 with only foreign signals, 0.5 with none |
| `audience_fit` | 0.5 baseline, up with positive signals ("dads", "veterans"), down with negative ones ("moms", "ladies") |
| `openness` | public 1, unknown 0.7, private 0.5 |
| penalties | `penalty_per_term` per marketplace/spam term, `penalty_per_negative_signal` per off-audience signal |

The breakdown and human-readable `notes` are returned with every result.

## Extension points

| Change | Where |
|---|---|
| New data source | New module in `providers/`, one line in `providers/registry.py` |
| New audience | New YAML file in `config/audiences/` |
| Different weights, niches, signals | The audience YAML |
| New price or free tier | `pricing` in `config/settings.yaml` |
| New storage backend | Replace `storage/sqlite.py` behind the same methods used by `service.py` |
| New interface (Slack bot, cron job) | Call `ScoutService` |

## Configuration and secrets

- `config/settings.yaml`: non-secret settings. `SCOUT_PROVIDER`, `SCOUT_ENRICHER`,
  `SCOUT_MAX_SPEND_USD` and `SCOUT_DB_PATH` override it.
- `.env`: API keys only (see `.env.example`).
- `SCOUT_HOME`: project root used to resolve relative paths and to find `.env`; defaults to the
  current directory. Set it when an agent launches the MCP server from another directory.
