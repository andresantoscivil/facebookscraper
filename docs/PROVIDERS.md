# Providers

## Built-in providers

| Name | Role | Key | Billing | Module |
|---|---|---|---|---|
| `apify` | discovery | `APIFY_TOKEN` | per delivered group | `providers/apify.py` |
| `serpapi` | discovery | `SERPAPI_API_KEY` | per search | `providers/serpapi.py` |
| `brave` | discovery | `BRAVE_SEARCH_API_KEY` | per search | `providers/brave.py` |
| `scrapecreators` | enrichment | `SCRAPECREATORS_API_KEY` | per group | `providers/scrapecreators.py` |
| `fake` | both | none | free | `providers/fake.py` |

### Apify

Runs an Apify Store actor, polls until it finishes and reads its dataset. The default actor,
`topapi~facebook-groups-search-scraper`, finds groups through a web index and reads each
group's public About data (exact members, posts per day and month, privacy, locations). The
run is capped on Apify's side with `maxTotalChargeUsd`.

To use another actor, change `providers.apify.actor_id` in `config/settings.yaml` and, if its
input differs, add fields under `providers.apify.extra_input`. `ApifyProvider.to_community`
already reads common alternative field names (`name`, `url`, `membersCount`, `memberInfo`,
`postFrequency`). Alternatives seen in the Apify Store:
`crawl-node~facebook-groups-search-scraper` and `easyapi~facebook-groups-search-scraper`.

### SerpApi and Brave

Search `site:facebook.com/groups <term> <location>` and keep only group links. Member counts,
activity and privacy are parsed from the result snippet when present (e.g.
"Public group · 45K members · 10+ posts a day"). Pair them with an enricher for exact numbers.

### ScrapeCreators

Calls `GET /v1/facebook/group` for each of the top `enrich_top_n` candidates and fills exact
member count, posts per day (posts last month / 30), privacy, categories and creation date.

## Adding a provider

1. Create `src/community_scout/providers/<name>.py` with a class that satisfies
   `DiscoveryProvider` or `EnrichmentProvider` from `providers/base.py`:

```python
class MyProvider:
    name = "myprovider"
    env_var = "MYPROVIDER_API_KEY"

    def __init__(self, ctx: ProviderContext) -> None:
        self.ctx = ctx

    def is_configured(self) -> bool:
        return bool(self.ctx.api_key)

    def estimate_cost(self, queries: list[SearchQuery], max_items: int) -> CostLine: ...

    def search(self, queries, *, max_items, min_members=None) -> SearchResult:
        key = self.ctx.require_key(self.env_var)
        data = self.ctx.http.get_json("https://api.example.com/search", headers={...})
        return SearchResult(communities=[...], requests_made=1)
```

2. Register it in `providers/registry.py`: add it to `DISCOVERY` or `ENRICHERS`, add its key
   field to `SECRET_FIELDS` and a line to `DESCRIPTIONS`.
3. Add the key to `Secrets` in `config.py` (lowercase field, e.g. `myprovider_api_key`) and to
   `.env.example`.
4. Add options under `providers.<name>` and prices under `pricing.<name>` in
   `config/settings.yaml`.
5. Add a recorded response in `tests/fixtures/` and a test in `tests/test_providers.py` using
   `mock_http`.

Use `parsing.py` helpers (`parse_group_url`, `parse_member_count`, `parse_posts_per_day`,
`parse_privacy`) to normalize values, and raise `ProviderError` for failures.
