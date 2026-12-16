# Costs

All numbers are estimates from the unit prices in `config/settings.yaml` (`pricing`). Check the
provider's pricing page before large runs and update the YAML when prices change. Run
`scout cost -c <N> -p <provider> [-e scrapecreators]` for any combination.

## Unit prices (checked December 2026)

| Provider | Unit | Low | High | Free allowance |
|---|---|---|---|---|
| Apify actor, with About data | group | $0.0026 | $0.0050 | $5 usage every month, no card |
| Apify actor, search row only | group | $0.0008 | $0.0016 | same |
| SerpApi | search (~10 results) | $0.010 | $0.025 | 250 searches every month |
| Brave Search API | search (up to 20 results) | $0.005 | $0.005 | $5 every month (card required, set a $5 limit) |
| ScrapeCreators | group | $0.00099 | $0.00188 | 100 credits once |

"Low" is the best paid price; "high" is the entry or free-plan price, which is what a small
account usually pays. Apify Store prices are advertised for the best plan, and free-plan
accounts often pay 2-3x that, which is why the high value is higher.

## Projection for N ranked groups

Assumptions, all adjustable in code (`cost.py`) or via `--keep-ratio`:

- About 1 in 3 candidates survives dedupe, filters and the minimum score, so N groups need
  about 3N candidates.
- A web search yields about half of its results as new, distinct groups.
- The enrichment line assumes every candidate is enriched. In a real run only the top
  `enrich_top_n` (default 50) are enriched, so it usually costs less.

| Groups kept | Apify | SerpApi only | SerpApi + ScrapeCreators | Brave only | Brave + ScrapeCreators |
|---|---|---|---|---|---|
| 100 | $0.79 - $1.52 | $0.61 - $1.52 | $0.91 - $2.10 | $0.15 | $0.46 - $0.73 |
| 500 | $3.94 - $7.58 | $3.04 - $7.60 | $4.54 - $10.45 | $0.76 | $2.26 - $3.61 |
| 1,000 | $7.88 - $15.15 | $6.07 - $15.18 | $9.07 - $20.87 | $1.52 | $4.52 - $7.22 |
| 5,000 | $39.40 - $75.76 | $30.31 - $75.78 | $45.31 - $104.26 | $7.58 | $22.58 - $36.07 |

Calls behind those numbers, for 1,000 kept groups: Apify bills ~3,031 groups across a few
actor runs; SerpApi needs ~607 searches; Brave ~304 searches; ScrapeCreators ~3,031 group
lookups at most.

## What the free tiers cover per month

| Setup | Roughly free per month |
|---|---|
| Apify ($5) | ~1,000-1,900 candidates with About data, i.e. ~330-640 ranked groups |
| SerpApi (250 searches) | ~1,250 candidates, but member counts only when snippets show them |
| Brave ($5) | ~1,000 searches, ~10,000 candidates, same snippet limitation |
| ScrapeCreators (100 credits once) | exact data for the top 100 candidates, once |

Search-only setups are cheap but rank less accurately, because exact member counts and
activity come only from About data (Apify or an enricher).

## Safety nets

- `scout estimate` and `scout search --dry-run` never spend money.
- `scout search` shows the estimate and asks before paid calls (skip with `--yes`).
- Runs whose high estimate exceeds `SCOUT_MAX_SPEND_USD` are refused unless `--force`.
- Apify runs carry `maxTotalChargeUsd`, so Apify stops the actor at the estimated maximum.
