# Backtest (practice period only)
2015-01-31 .. 2021-12-31, 84 month-ends, 1055 companies

## Returns (monthly rebalance, equal weight, no trading costs)

| portfolio | annual | volatility | max drawdown | worst month | months beating universe |
|---|---|---|---|---|---|
| universe equal-weight | 13.2% | 17.4% | -27.0% | -19.0% | 0% |
| passed gates equal-weight | 13.6% | 17.0% | -25.7% | -17.5% | 52% |
| SPY | 14.4% | 14.6% | -19.4% | -12.5% | 51% |
| RSP | 12.3% | 16.3% | -26.7% | -18.0% | 43% |
| current model: top 25 | 11.1% | 16.4% | -20.2% | -11.4% | 48% |
| current model: top 200 | 14.9% | 16.0% | -23.5% | -14.7% | 51% |
| growth weight 25%: top 25 | 14.2% | 16.5% | -18.7% | -11.2% | 49% |
| growth weight 25%: top 200 | 14.5% | 16.3% | -22.9% | -14.9% | 54% |
| SBC-adjusted FCF yield: top 25 | 11.8% | 16.4% | -19.2% | -10.2% | 51% |
| SBC-adjusted FCF yield: top 200 | 14.9% | 16.0% | -23.4% | -14.6% | 54% |
| growth caps fixed: top 25 | 11.1% | 16.2% | -19.2% | -10.3% | 46% |
| growth caps fixed: top 200 | 14.8% | 16.1% | -23.7% | -14.9% | 51% |

Top 25 monthly turnover: 24% of names replaced per month (at ~0.2% per trade side this costs about 1.2% a year).

## Return by score decile (10 = highest score)

| decile | avg next 3 months | avg next 12 months |
|---|---|---|
| 1 | 2.78% | 10.75% |
| 2 | 3.21% | 13.43% |
| 3 | 3.87% | 13.40% |
| 4 | 3.16% | 13.14% |
| 5 | 3.37% | 13.68% |
| 6 | 3.67% | 14.32% |
| 7 | 3.20% | 13.81% |
| 8 | 3.74% | 13.45% |
| 9 | 3.89% | 14.25% |
| 10 | 2.92% | 13.18% |

## Does each family predict returns? (rank correlation with next-3-month return)

| family / score | average IC | months positive | t-stat (rough) |
|---|---|---|---|
| quality_score | 0.013 | 54% | 0.8 |
| value_score | -0.018 | 42% | -0.6 |
| momentum_score | 0.001 | 54% | 0.0 |
| resilience_score | 0.004 | 51% | 0.2 |
| growth_score | 0.026 | 61% | 1.6 |
| score | 0.009 | 58% | 0.5 |

t-stat is divided by sqrt(3) for overlapping 3-month windows; above ~2 is a signal, below ~1 is noise.

## Survivorship

Large filers (revenue > $500M) that are not listed today and so have no prices: median 523 per quarter-end. Their returns are missing from every portfolio above; failures among them make the results look better than they were.
