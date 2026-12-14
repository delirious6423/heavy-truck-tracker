#!/usr/bin/env python3
"""Fetch FRED Heavy Truck Sales, NBER recessions, and S&P 500 monthly data."""

import csv
import io
import json
import shutil
import subprocess
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
OUT_FILE = DATA_DIR / "tracker.json"
CLASS8_FILE = DATA_DIR / "class8_orders.json"

FRED_TRUCKS_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=HTRUCKSSAAR"
FRED_USREC_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=USREC"
STOOQ_SPX_URL = "https://stooq.com/q/d/l/?s=%5Espx&i=m"
# Long-history S&P 500 supplement: tidied CSV of Robert Shiller's monthly
# S&P Composite series (datasets/s-and-p-500, auto-updated monthly from
# Shiller's workbook; monthly averages of daily closes, from 1871).
# Stooq's ^SPX monthly file only starts in the late 1990s and is often
# anti-bot-blocked on CI runners, so Shiller is the production series:
# monthly averages give one consistent definition for the full history
# (1967-present), and Stooq only fills months Shiller has not published
# yet (see fetch_spx_monthly).
SHILLER_SPX_URL = "https://raw.githubusercontent.com/datasets/s-and-p-500/main/data/data.csv"


def fetch_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "heavy-truck-tracker/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read().decode("utf-8")
    except Exception:
        # FRED's CSV endpoint stalls HTTP/1.1 clients (urllib) from some
        # networks (observed locally and on GitHub Actions runners: read
        # timeout waiting for the status line), while HTTP/2 works fine.
        # Fall back to the system curl (preinstalled on GitHub's Ubuntu
        # runners) before giving up. Still zero pip dependencies.
        curl = shutil.which("curl")
        if curl is None:
            raise
        # NOTE: no custom -A/User-Agent here: FRED resets HTTP/2 streams
        # carrying one (observed), while curl's default UA succeeds.
        result = subprocess.run(
            [curl, "-fsSL", "--retry", "3", "--retry-all-errors",
             "--retry-delay", "5", "--max-time", "120", url],
            capture_output=True, timeout=300, check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"curl fallback failed ({result.returncode}) for {url}: "
                f"{result.stderr.decode('utf-8', 'replace')[:200]}"
            ) from None
        return result.stdout.decode("utf-8")


def parse_fred_csv(text: str) -> dict[str, float]:
    rows: dict[str, float] = {}
    reader = csv.reader(io.StringIO(text))
    next(reader, None)  # header
    for row in reader:
        if len(row) < 2 or not row[1] or row[1] == ".":
            continue
        ym = row[0][:7]
        try:
            rows[ym] = float(row[1])
        except ValueError:
            continue
    return rows


def parse_stooq_monthly(text: str) -> dict[str, float]:
    rows: dict[str, float] = {}
    reader = csv.DictReader(io.StringIO(text))
    for row in reader:
        date_str = row.get("Date") or ""
        close_str = row.get("Close") or ""
        if len(date_str) >= 7 and close_str:
            try:
                rows[date_str[:7]] = float(close_str)
            except ValueError:
                continue
    return rows


def parse_shiller_csv(text: str) -> dict[str, float]:
    rows: dict[str, float] = {}
    reader = csv.DictReader(io.StringIO(text))
    for row in reader:
        date_str = row.get("Date") or ""
        spx_str = row.get("SP500") or ""
        if len(date_str) >= 7 and spx_str:
            try:
                rows[date_str[:7]] = float(spx_str)
            except ValueError:
                continue
    return rows


def fetch_spx_monthly() -> dict[str, float]:
    """S&P 500 monthly levels with full history.

    Shiller monthly averages (from 1871) are the production series — one
    consistent definition across the whole chart. Stooq month-end closes
    only fill gaps Shiller has not published yet (e.g. the newest month).
    If either source is unreachable or returns non-CSV content (e.g.
    Stooq's anti-bot page parses to an empty dict), the other still
    provides coverage.
    """
    stooq: dict[str, float] = {}
    try:
        stooq = parse_stooq_monthly(fetch_text(STOOQ_SPX_URL))
    except Exception:
        stooq = {}
    shiller: dict[str, float] = {}
    try:
        shiller = parse_shiller_csv(fetch_text(SHILLER_SPX_URL))
    except Exception:
        shiller = {}
    return {**stooq, **shiller}


def build_recession_ranges(usrec: dict[str, float], min_ym: str) -> list[list[str]]:
    ranges: list[list[str]] = []
    in_rec = False
    start = None
    prev = None
    for ym in sorted(usrec.keys()):
        if ym < min_ym:
            continue
        val = usrec[ym]
        if val >= 0.5 and not in_rec:
            in_rec = True
            start = ym
        elif val < 0.5 and in_rec:
            in_rec = False
            ranges.append([start, prev or start])
            start = None
        prev = ym
    if in_rec and start:
        ranges.append([start, prev or start])
    return ranges


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    trucks = parse_fred_csv(fetch_text(FRED_TRUCKS_URL))
    usrec = parse_fred_csv(fetch_text(FRED_USREC_URL))
    spx = fetch_spx_monthly()

    class8 = []
    if CLASS8_FILE.exists():
        class8 = json.loads(CLASS8_FILE.read_text(encoding="utf-8"))

    months = sorted(trucks.keys())
    series = []
    flat_streak = 0

    for i, ym in enumerate(months):
        val = trucks[ym]
        yoy_pct = None
        if i >= 12 and trucks[months[i - 12]] > 0:
            yoy_pct = round(((val / trucks[months[i - 12]]) - 1.0) * 100.0, 2)

        chg_3m_pct = None
        if i >= 3 and trucks[months[i - 3]] > 0:
            chg_3m_pct = round(((val / trucks[months[i - 3]]) - 1.0) * 100.0, 2)

        window_12 = [trucks[months[j]] for j in range(max(0, i - 11), i + 1)]
        peak_12m = max(window_12)
        drawdown_12m_pct = round(((val / peak_12m) - 1.0) * 100.0, 2) if peak_12m > 0 else 0.0

        if chg_3m_pct is not None and -3.0 <= chg_3m_pct <= 3.0:
            flat_streak += 1
        else:
            flat_streak = 0

        if (yoy_pct is not None and yoy_pct <= -20.0) or drawdown_12m_pct <= -20.0:
            signal = "Recession Warning"
        elif flat_streak >= 3 or (yoy_pct is not None and yoy_pct < 0):
            signal = "Growth Slowing"
        else:
            signal = "Expanding"

        sp_close = spx.get(ym)
        sp_yoy = None
        if sp_close is not None and i >= 12:
            prev_sp = spx.get(months[i - 12])
            if prev_sp and prev_sp > 0:
                sp_yoy = round(((sp_close / prev_sp) - 1.0) * 100.0, 2)

        series.append({
            "month": ym,
            "trucks_saar": round(val, 3),
            "yoy_pct": yoy_pct,
            "chg_3m_pct": chg_3m_pct,
            "drawdown_12m_pct": drawdown_12m_pct,
            "signal": signal,
            "sp500_close": round(sp_close, 2) if sp_close is not None else None,
            "sp500_yoy_pct": sp_yoy,
            "recession": int(usrec.get(ym, 0) >= 0.5),
        })

    recessions = build_recession_ranges(usrec, months[0]) if months else []
    payload = {
        "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "latest": series[-1] if series else None,
        "recessions": recessions,
        "class8_orders": class8,
        "series": series,
    }
    OUT_FILE.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Wrote {len(series)} monthly records to {OUT_FILE}")


if __name__ == "__main__":
    main()
