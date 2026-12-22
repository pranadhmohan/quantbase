"""Where data comes from. Everything downstream only sees `DataSource`,
so a provider can be swapped without touching the math.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
import zipfile
from abc import ABC, abstractmethod
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import requests

from .reactions import Prices

RAW = Path("data/raw")
MARKET = "SPY"
COMPANIES_URL = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
EARNINGS_URL = "https://raw.githubusercontent.com/vivek-v-rao/Earnings-Dates/main/earnings_dates_all.csv"
PRICES_URL = "https://github.com/Johnbrick123/sp500-data/releases/download/data/prices.parquet"
SEC_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{:010d}.json"
SEC_PACKAGE = "stocks-earnings-dates"  # PyPI; bundles 8-K Item 2.02 dates from SEC EDGAR


def download(url: str, name: str) -> Path:
    """Download once, then reuse the saved copy."""
    path = RAW / name
    if not path.exists():
        RAW.mkdir(parents=True, exist_ok=True)
        print(f"downloading {name} ...")
        part = path.with_suffix(".part")
        with requests.get(url, stream=True, timeout=60) as r:
            r.raise_for_status()
            with part.open("wb") as f:
                for block in r.iter_content(1 << 20):
                    f.write(block)
        part.rename(path)
    return path


def companies() -> pd.DataFrame:
    """Today's S&P 500: ticker, name, sector."""
    df = pd.read_csv(download(COMPANIES_URL, "companies.csv"))
    return pd.DataFrame(
        {
            "ticker": df["Symbol"].str.replace(".", "-", regex=False),
            "name": df["Security"],
            "sector": df["GICS Sector"],
        }
    )


def sec_user_agent() -> str:
    """The SEC asks automated clients to name a contact: set QUANTBASE_SEC_USER_AGENT to
    something like "Your Name you@example.com"."""
    return os.environ.get("QUANTBASE_SEC_USER_AGENT", "QuantBase research script")


def ciks() -> dict[str, int]:
    """Ticker -> SEC company number (CIK), from the same S&P 500 list."""
    df = pd.read_csv(download(COMPANIES_URL, "companies.csv"))
    return dict(zip(df["Symbol"].str.replace(".", "-", regex=False), df["CIK"].astype(int)))


def sec_revenue_facts(tickers: list[str], max_age_days: float | None = None) -> dict[str, dict]:
    """Ticker -> the revenue part of its SEC company facts. Saved per company, so a re-run
    only fetches what's missing, plus files older than `max_age_days` when given (new quarters
    get filed, so the monthly update refreshes them). The SEC asks automated clients to name a contact: set
    QUANTBASE_SEC_USER_AGENT to something like "Your Name you@example.com"."""
    from .revenue import TAGS

    folder = RAW / "sec_revenue"
    folder.mkdir(parents=True, exist_ok=True)
    agent = sec_user_agent()
    numbers, out = ciks(), {}
    for t in tickers:
        if t not in numbers:
            continue
        path = folder / f"{numbers[t]}.json"
        stale = max_age_days is not None and path.exists() and time.time() - path.stat().st_mtime > max_age_days * 86400
        if not path.exists() or stale:
            r = requests.get(SEC_FACTS_URL.format(numbers[t]), headers={"User-Agent": agent}, timeout=60)
            time.sleep(0.2)  # SEC allows at most 10 requests a second
            if r.status_code == 404:
                path.write_text("{}")
            elif not r.ok:
                print(f"  {t}: SEC returned {r.status_code}, skipped")
                continue
            else:
                gaap = r.json().get("facts", {}).get("us-gaap", {})
                path.write_text(json.dumps({k: gaap[k] for k in TAGS if k in gaap}))
        out[t] = json.loads(path.read_text())
    return out


def sec_dates() -> pd.DataFrame:
    """Independent check on report dates: ticker, sec_date."""
    meta = requests.get(f"https://pypi.org/pypi/{SEC_PACKAGE}/json", timeout=60).json()
    wheel = next(u for u in meta["urls"] if u["filename"].endswith(".whl"))
    path = download(wheel["url"], "sec_dates.whl")
    db = RAW / "sec_dates.db"
    with zipfile.ZipFile(path) as z:
        db.write_bytes(z.read("stocks_earnings_dates/data/earnings.db"))
    with sqlite3.connect(db) as c:
        df = pd.read_sql("select Ticker ticker, Earnings_Date sec_date from earnings", c)
    df["sec_date"] = pd.to_datetime(df["sec_date"])
    return df


def _prices_from(g: pd.DataFrame) -> Prices:
    """`open` gets the same split/dividend adjustment as `adj_close`."""
    return Prices(
        dates=g["date"].to_numpy().astype("datetime64[D]"),
        open=(g["open"] * g["adj_close"] / g["close"]).to_numpy(float),
        close=g["adj_close"].to_numpy(float),
        volume=g["volume"].to_numpy(float),
    )


class DataSource(ABC):
    @abstractmethod
    def earnings(self, tickers: list[str], start: str, end: str) -> pd.DataFrame:
        """ticker, reported_at (naive New York time), eps_estimate, eps_actual,
        surprise_pct (optional: the provider's unrounded figure)."""

    @abstractmethod
    def prices(self, tickers: list[str], start: str) -> dict[str, Prices]: ...


class Renamed(DataSource):
    """Reports filed under a company's old ticker count for its current one (BK -> BNY).

    `renames`: old, new, end (the day the old ticker stopped). Old-ticker reports up to that
    day are relabelled, unless the new ticker already has a report within 20 days: then the
    source already filed that history under the new ticker (BB&T -> TFC) and it would count twice.
    Prices come from the new ticker, which carries the full history."""

    def __init__(self, inner: DataSource, renames: pd.DataFrame):
        self.inner, self.renames = inner, renames

    def earnings(self, tickers, start, end):
        r = self.renames[self.renames["new"].isin(tickers)]
        ev = self.inner.earnings(list(tickers) + r["old"].tolist(), start, end)
        mine = ev[ev["ticker"].isin(tickers)]
        moved = []
        for x in r.itertuples():
            old = ev[(ev["ticker"] == x.old) & (ev["reported_at"] <= x.end + pd.Timedelta(days=1))]
            have = pd.DatetimeIndex(mine.loc[mine["ticker"] == x.new, "reported_at"])
            near = [bool(len(have)) and bool((abs(have - at) <= pd.Timedelta(days=20)).any()) for at in old["reported_at"]]
            moved.append(old[~pd.Series(near, index=old.index, dtype=bool)].assign(ticker=x.new))
        return pd.concat([mine, *moved], ignore_index=True)

    def prices(self, tickers, start):
        return self.inner.prices(tickers, start)


def relabel_sec(sec: pd.DataFrame, renames: pd.DataFrame) -> pd.DataFrame:
    """SEC filing dates listed under an old ticker also check the new one."""
    old = sec.merge(renames[["old", "new"]], left_on="ticker", right_on="old")
    return pd.concat([sec, old.assign(ticker=old["new"])[["ticker", "sec_date"]]], ignore_index=True)


class PublicFiles(DataSource):
    """Free bulk files on GitHub. No API key."""

    def earnings(self, tickers, start, end):
        df = pd.read_csv(download(EARNINGS_URL, "earnings.csv"))
        df = df[df["ticker"].isin(tickers)]
        at = pd.to_datetime(df["earnings_datetime_utc"], utc=True)
        out = pd.DataFrame(
            {
                "ticker": df["ticker"],
                "reported_at": at.dt.tz_convert("America/New_York").dt.tz_localize(None),
                "eps_estimate": df["EPS Estimate"],
                "eps_actual": df["Reported EPS"],
                "surprise_pct": df["Surprise(%)"],
            }
        )
        day = out["reported_at"].dt.strftime("%Y-%m-%d")
        return out[(day >= start) & (day <= end)].reset_index(drop=True)

    def prices(self, tickers, start):
        path = download(PRICES_URL, "prices.parquet")
        names = pd.DataFrame({"ticker": tickers})  # noqa: F841 (read by duckdb)
        df = duckdb.sql(
            f"""select ticker, date, open, close, adj_close, volume from '{path}'
                join names using (ticker)
                where date >= '{start}' and adj_close > 0 order by ticker, date"""
        ).df()
        return {t: _prices_from(g) for t, g in df.groupby("ticker")}


class YahooLive(DataSource):
    """Fresh data through yfinance, for reports newer than the bulk file."""

    def earnings(self, tickers, start, end):
        import yfinance as yf

        rows = []
        for t in tickers:
            try:
                d = yf.Ticker(t).get_earnings_dates(limit=12)
            except Exception as e:  # one bad ticker must not stop the run
                print(f"  {t}: skipped ({e})")
                continue
            if d is None or d.empty:
                continue
            rows.append(
                pd.DataFrame(
                    {
                        "ticker": t,
                        "reported_at": d.index.tz_convert("America/New_York").tz_localize(None),
                        "eps_estimate": d["EPS Estimate"].to_numpy(),
                        "eps_actual": d["Reported EPS"].to_numpy(),
                        "surprise_pct": d["Surprise(%)"].to_numpy(),
                    }
                )
            )
        if not rows:
            return pd.DataFrame(columns=["ticker", "reported_at", "eps_estimate", "eps_actual"])
        out = pd.concat(rows, ignore_index=True)
        day = out["reported_at"].dt.strftime("%Y-%m-%d")
        return out[(day >= start) & (day <= end)].reset_index(drop=True)

    def prices(self, tickers, start):
        import yfinance as yf

        out = {}
        for k in range(0, len(tickers), 25):
            batch = tickers[k : k + 25]
            raw = yf.download(batch, start=start, auto_adjust=False, group_by="ticker", progress=False)
            for t in batch:
                if t not in raw.columns.get_level_values(0):
                    continue
                g = raw[t].dropna(subset=["Adj Close"]).reset_index()
                g.columns = [str(c).lower().replace(" ", "_") for c in g.columns]
                if len(g):
                    out[t] = _prices_from(g)
        return out
