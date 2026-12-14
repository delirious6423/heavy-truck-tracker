# Heavy Truck Sales vs. S&P 500 Recession Tracker

A zero-backend, zero-API-key dashboard that overlays U.S. heavy truck sales
(FRED `HTRUCKSSAAR`, millions of units, seasonally adjusted annual rate) with
the S&P 500 monthly close (Stooq `^SPX`), NBER recession shading (FRED
`USREC`), and a manual North American Class 8 net orders log (ACT Research /
FTR).

> **Status: local scaffold only — not yet published.** When deployed, the live
> site will be at <https://delirious6423.github.io/heavy-truck-tracker/>.
> Run it locally (below) until a GitHub repository and Pages site are created.

## Signal logic

Computed in `scripts/update_data.py` from the monthly truck-sales series:

| Signal | Trigger |
|---|---|
| **Recession Warning** | YoY change ≤ −20.0%, **or** drawdown from trailing 12-month peak ≤ −20.0% |
| **Growth Slowing** | 3 consecutive 3-month changes within ±3.0% (flat), **or** YoY change < 0% |
| **Expanding** | Default when neither condition above is met |

## Data sources

- FRED `HTRUCKSSAAR` — Heavy Weight Truck Sales, SAAR (millions of units)
- FRED `USREC` — NBER recession indicator (monthly)
- Stooq `^SPX` — S&P 500 monthly closes (from the late 1990s)
- Shiller S&P Composite via `datasets/s-and-p-500` — monthly S&P 500 levels
  back to 1871 (monthly averages of daily closes). Fills the pre-Stooq
  history (1967-1996) so the S&P line covers the full trucks range; where
  both sources exist, Stooq month-end closes take precedence. Note the
  definition change at the splice (~1996-11): averages before, closes after
  (overlap median difference ≈1.4%).
- `data/class8_orders.json` — manual ACT Research / FTR Class 8 orders log
  (prepend a new record at the top when a new monthly release comes out)

## Run locally

Requires Python 3.10+ (standard library only, no pip packages):

```bash
python3 scripts/update_data.py   # writes data/tracker.json
python3 -m http.server 8000      # http://127.0.0.1:8000/
```

## Automation (once published to GitHub)

`.github/workflows/update-data.yml` runs `scripts/update_data.py` and commits
the updated `data/tracker.json` back to the repo on:

- Mondays at 14:00 UTC (`0 14 * * 1`)
- The 5th and 12th of each month at 14:00 UTC (`0 14 5,12 * *`, post-BEA release)

plus manual `workflow_dispatch` runs. GitHub Pages serves `index.html` from
the repository root on the `main` branch.
