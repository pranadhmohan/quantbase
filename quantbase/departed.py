"""Companies that left the S&P 500: how many can be measured, and do the results change with them?

The main data covers only today's members, which flatters the averages: companies that
shrank or failed dropped out. This measures the departed ones that our sources still cover,
using the same method, but only for reports from while each company was in the index.
They go into a separate database, so the main results never change because of this.

Steps:
1. Membership history (fja05680/sp500): every ticker's start and end date in the index.
2. A ticker that ended but whose company is still a member under a new ticker is a rename,
   not a departure (FB -> META). A rename needs a current member whose ticker started
   within 3 days and whose SEC filing names, past or present, match the old company's name.
3. Departures with estimates in the earnings file while they were members are measured.
4. Share classes of one company (UA, UAA) are counted once.
"""
from __future__ import annotations

import json
import re
import time

import pandas as pd
import requests

from . import sources
from .analysis import mean_ci, prepare, stick_or_reverse, surprise_size

MEMBERSHIP_URL = "https://raw.githubusercontent.com/fja05680/sp500/master/sp500_ticker_start_end.csv"
SEC_NAMES_URL = "https://data.sec.gov/submissions/CIK{:010d}.json"
SINCE = "2016-01-01"
DB_PATH = "data/departed.db"
STOP = {"inc", "corp", "corporation", "co", "company", "the", "group", "holdings", "plc", "ltd",
        "limited", "new", "de", "and", "of"}


def words(name) -> frozenset:
    """Company name -> its distinctive words. 'Priceline.com Inc' and 'PRICELINE GROUP INC'
    both give {'priceline'}; '(Class A)' is dropped so share classes compare equal."""
    s = re.sub(r"\(class [a-z]\)", "", str(name).lower()).replace(".com", "").replace("&", "and")
    s = re.sub(r"[^a-z0-9 ]", "", s)
    return frozenset(w for w in s.split() if w not in STOP)


def membership() -> pd.DataFrame:
    df = pd.read_csv(sources.download(MEMBERSHIP_URL, "sp500_membership.csv"),
                     parse_dates=["start_date", "end_date"])
    df["ticker"] = df["ticker"].str.replace(".", "-", regex=False)
    return df


def sec_names(cik: int) -> list[str]:
    """A company's current and former names in SEC filings, saved once per company."""
    path = sources.RAW / "sec_names" / f"{cik}.json"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        agent = sources.sec_user_agent()
        r = requests.get(SEC_NAMES_URL.format(cik), headers={"User-Agent": agent}, timeout=60)
        time.sleep(0.2)
        r.raise_for_status()
        j = r.json()
        path.write_text(json.dumps([j.get("name", "")] + [f["name"] for f in j.get("formerNames", [])]))
    return json.loads(path.read_text())


def departures(members: pd.DataFrame, current: pd.DataFrame, names) -> pd.DataFrame:
    """Tickers that left the index since 2016, with renames taken out.

    `current`: today's list with ticker, name, date_added, cik. `names(cik)` gives a
    company's SEC names. Returns ticker, company, start, end, renamed_to (None if it left)."""
    ended = members[members["end_date"].notna() & (members["end_date"] >= SINCE)
                    & ~members["ticker"].isin(current["ticker"])].copy()
    # Current members whose ticker started after the company was already in the index.
    new_tickers = members[members["start_date"].notna()].merge(current, on="ticker")
    new_tickers = new_tickers[new_tickers["date_added"] < new_tickers["start_date"] - pd.Timedelta(days=30)]
    found = []  # (old ticker, new ticker, exact name match?)
    for r in ended.itertuples():
        same_day = new_tickers[(new_tickers["start_date"] - r.end_date).abs() <= pd.Timedelta(days=3)]
        old = words(r.company)
        for n in same_day.itertuples():
            known = [words(x) for x in names(int(n.cik))] + [words(n.name)]
            if old and any(old <= k for k in known):
                found.append((r.ticker, n.ticker, any(old == k for k in known)))
    f = pd.DataFrame(found, columns=["old", "new", "exact"])
    # Two old tickers can't both become one new ticker on the same day (Raytheon and United
    # Technologies -> RTX). Then only an exact name match counts; otherwise neither does.
    keep = []
    for _, g in f.groupby("new"):
        if len(g) == 1:
            keep += g["old"].tolist()
        elif g["exact"].sum() == 1:
            keep += g.loc[g["exact"], "old"].tolist()
    renamed = dict(f[f["old"].isin(keep)][["old", "new"]].itertuples(index=False))
    out = ended.rename(columns={"start_date": "start", "end_date": "end"})[["ticker", "company", "start", "end"]]
    out["renamed_to"] = out["ticker"].map(renamed)
    return out.reset_index(drop=True)


def current_members() -> pd.DataFrame:
    raw = pd.read_csv(sources.download(sources.COMPANIES_URL, "companies.csv"), parse_dates=["Date added"])
    return pd.DataFrame({"ticker": raw["Symbol"].str.replace(".", "-", regex=False), "name": raw["Security"],
                         "date_added": raw["Date added"], "cik": raw["CIK"].astype(int)})


def renames() -> pd.DataFrame:
    """Today's members that used another ticker since 2016: old, new, end (the switch day).
    The main build uses this so history under the old ticker isn't lost (BK -> BNY)."""
    left = departures(membership(), current_members(), sec_names)
    r = left[left["renamed_to"].notna()]
    return pd.DataFrame({"old": r["ticker"], "new": r["renamed_to"], "end": r["end"]}).reset_index(drop=True)


def coverage(left: pd.DataFrame, earnings: pd.DataFrame) -> pd.DataFrame:
    """For each departure: reports with an estimate and an actual while it was a member.
    `earnings`: ticker, report_date (datetime), eps_estimate, eps_actual."""
    e = earnings.dropna(subset=["eps_estimate", "eps_actual"])
    out = left.copy()
    out["start"] = out["start"].clip(lower=pd.Timestamp(SINCE))
    out["reports"] = [
        int(((e["ticker"] == r.ticker) & (e["report_date"] >= r.start)
             & (e["report_date"] <= r.end + pd.Timedelta(days=1))).sum())
        for r in out.itertuples()
    ]
    # One company with two share classes (UA, UAA): keep the class with more reports.
    out["company_key"] = out["company"].map(words)
    out = out.sort_values("reports", ascending=False)
    out["duplicate_class"] = out.duplicated("company_key") & (out["reports"] > 0)
    return out.drop(columns="company_key").sort_values("ticker").reset_index(drop=True)


class WhileMember(sources.DataSource):
    """The bulk files, limited to reports from while each company was in the index."""

    def __init__(self, windows: dict[str, tuple]):
        self.windows, self.files = windows, sources.PublicFiles()

    def earnings(self, tickers, start, end):
        ev = self.files.earnings(tickers, start, end)
        inside = [self.windows[t][0] <= at <= self.windows[t][1] + pd.Timedelta(days=1)
                  for t, at in zip(ev["ticker"], ev["reported_at"])]
        return ev[inside].reset_index(drop=True)

    def prices(self, tickers, start):
        return self.files.prices(tickers, start)


def build_departed(engine) -> dict:
    """Find, count and measure the departed companies. Returns the counts the site shows."""
    from .build import build

    left = departures(membership(), current_members(), sec_names)
    gone = left[left["renamed_to"].isna()]
    e = sources.PublicFiles().earnings(gone["ticker"].tolist(), SINCE, "2100-01-01")
    e = e.assign(report_date=e["reported_at"].dt.normalize())
    cov = coverage(gone, e)
    use = cov[(cov["reports"] > 0) & ~cov["duplicate_class"]]
    windows = {r.ticker: (r.start, r.end) for r in use.itertuples()}
    companies = pd.DataFrame({"ticker": use["ticker"], "name": use["company"], "sector": "Left the index"})
    n = build(engine, WhileMember(windows), companies, None, SINCE, "2100-01-01")
    measured = pd.read_sql("select count(distinct ticker) from events", engine).iloc[0, 0]
    return {
        "departures": len(gone), "renames": int(left["renamed_to"].notna().sum()),
        "with_estimates": int((cov["reports"] > 0).sum()), "no_estimates": int((cov["reports"] == 0).sum()),
        "duplicate_classes": int(cov["duplicate_class"].sum()), "measured": int(measured),
        "reports": n["stored"], "no_prices": n["no_prices"], "missing_eps": n["missing_eps"],
    }


def comparison(main: pd.DataFrame, departed: pd.DataFrame) -> dict:
    """The main figures for today's members, with the departed added, and the departed alone."""
    def figures(df):
        df = prepare(df)
        rows = {r["label"]: r for r in surprise_size(df)["rows"]}
        beats = df[df.result == "beat"]
        return {
            "reports": len(df), "companies": int(df.ticker.nunique()),
            "beat_share": float((df.result == "beat").mean()),
            "beat_fell": float((beats["raw_1"] < 0).mean()),
            "beat": mean_ci(beats, "mkt_1"), "miss": mean_ci(df[df.result == "miss"], "mkt_1"),
            "small_beat": rows["Beat by up to 5%"], "big_beat": rows["Beat by over 20%"],
            "drift": stick_or_reverse(df)["after_beat_30"],
        }

    return {"today": figures(main), "with": figures(pd.concat([main, departed], ignore_index=True)),
            "departed": figures(departed)}
