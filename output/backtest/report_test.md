# Backtest (TEST period only, pre-registered variants)
2022-01-31 .. 2026-11-30, 59 month-ends, 1389 companies

## Returns (monthly rebalance, equal weight, no trading costs)

| portfolio | annual | volatility | max drawdown | worst month | months beating universe |
|---|---|---|---|---|---|
| universe equal-weight | 8.9% | 17.3% | -19.4% | -10.0% | 0% |
| passed gates equal-weight | 8.5% | 16.9% | -18.3% | -8.8% | 37% |
| SPY | 11.8% | 15.3% | -20.2% | -9.2% | 58% |
| RSP | 8.6% | 15.7% | -18.5% | -9.4% | 49% |
| current model: top 25 | 8.0% | 18.0% | -17.0% | -9.5% | 46% |
| current model: top 200 | 10.5% | 16.6% | -17.2% | -8.8% | 49% |
| growth weight 25%: top 25 | 9.6% | 18.1% | -19.4% | -11.0% | 46% |
| growth weight 25%: top 200 | 10.6% | 16.5% | -16.5% | -8.5% | 47% |

Top 25 monthly turnover: 24% of names replaced per month (at ~0.2% per trade side this costs about 1.1% a year).

## Return by score decile (10 = highest score)

| decile | avg next 3 months | avg next 12 months |
|---|---|---|
| 1 | 2.32% | 19.78% |
| 2 | 2.43% | 14.25% |
| 3 | 2.42% | 11.58% |
| 4 | 1.57% | 13.25% |
| 5 | 2.83% | 12.39% |
| 6 | 2.54% | 10.94% |
| 7 | 2.56% | 13.71% |
| 8 | 2.88% | 13.38% |
| 9 | 2.93% | 11.91% |
| 10 | 3.29% | 14.72% |

## Does each family predict returns? (rank correlation with next-3-month return)

| family / score | average IC | months positive | t-stat (rough) |
|---|---|---|---|
| quality_score | 0.007 | 53% | 0.4 |
| value_score | 0.022 | 49% | 0.7 |
| momentum_score | 0.035 | 70% | 1.0 |
| resilience_score | 0.002 | 49% | 0.1 |
| growth_score | 0.013 | 53% | 0.7 |
| score | 0.034 | 67% | 1.6 |

t-stat is divided by sqrt(3) for overlapping 3-month windows; above ~2 is a signal, below ~1 is noise.

## Survivorship

Large filers (revenue > $500M) that are not listed today and so have no prices: median 523 per quarter-end. Their returns are missing from every portfolio above; failures among them make the results look better than they were.
