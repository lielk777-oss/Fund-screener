# Notes for Claude (daily review)

- Owner: Liel. Write everything for him in Hebrew. Research for discussion only, never a trade decision.
- Nightly results live in `output/latest/`. Start with `run_summary.json` (check `status`, `latest_price_date`, stage counts), then `top.md`, then `ranking.csv` / `universe_metrics.csv` for detail and peers.
- Peers for a company: same `sic` (fallback: same `sector`) in `universe_metrics.csv`, 5–8 closest by `market_cap`, plus the industry median row.
- Gate reason codes and parameter names map 1:1 to the parameter document ("מודל הסינון המוסדי – פרמטרים לאישור", https://claude.ai/artifact/R6swyRUL9UwPHv2cAh1BuA).
- Insider buying, 13F holdings and analyst revisions are not computed here yet; check them in the deep dive when relevant.
- Run tests offline: `python -m pytest -q tests`.
