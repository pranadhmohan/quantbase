"""Raw data -> database."""
from __future__ import annotations

import pandas as pd

from .db import Company, Event, upsert
from .reactions import WINDOWS, classify, compute_reaction, surprise_pct, timing_of
from .sources import MARKET, DataSource


def match_sec(events: pd.DataFrame, sec: pd.DataFrame) -> pd.Series:
    """Days between each report and the nearest SEC filing (within 20 days)."""
    left = events.assign(day=events["reported_at"].dt.normalize().astype("datetime64[ns]"))
    left = left.reset_index().sort_values("day")
    right = sec.assign(sec_date=sec["sec_date"].astype("datetime64[ns]")).sort_values("sec_date")
    m = pd.merge_asof(
        left, right, left_on="day", right_on="sec_date", by="ticker",
        direction="nearest", tolerance=pd.Timedelta("20D"),
    )
    return (m["sec_date"] - m["day"]).dt.days.set_axis(m["index"]).reindex(events.index)


def build(engine, source: DataSource, companies: pd.DataFrame, sec: pd.DataFrame | None,
          start: str, end: str) -> dict:
    """Compute every reaction and store it. Returns counts of what was dropped and why."""
    tickers = companies["ticker"].tolist()
    ev = source.earnings(tickers, start, end)
    n = {"found": len(ev)}
    ev = ev.dropna(subset=["eps_estimate", "eps_actual"]).reset_index(drop=True)
    n["missing_eps"] = n["found"] - len(ev)
    if "surprise_pct" not in ev:
        ev["surprise_pct"] = float("nan")
    ev["report_date"] = ev["reported_at"].dt.strftime("%Y-%m-%d")
    ev = ev.drop_duplicates(["ticker", "report_date"], keep="last").reset_index(drop=True)
    gaps = match_sec(ev, sec) if sec is not None and len(ev) else pd.Series(index=ev.index, dtype=float)
    # SEC filed 2-20 days away: one of the dates is wrong, so the reaction can't be trusted.
    conflict = gaps.abs() > 1
    n["date_conflict"] = int(conflict.sum())
    ev, gaps = ev[~conflict], gaps[~conflict]

    early = str((pd.Timestamp(start) - pd.Timedelta(days=30)).date())
    prices = source.prices(sorted(set(ev["ticker"])) + [MARKET], early)
    market = prices[MARKET]
    rows, n["no_prices"] = [], 0
    for e, sec_gap in zip(ev.itertuples(), gaps):
        at = e.reported_at.to_pydatetime()
        r = compute_reaction(prices[e.ticker], market, at) if e.ticker in prices else None
        if r is None or r.vs_market[1] is None:
            n["no_prices"] += 1
            continue
        surprise = surprise_pct(e.eps_actual, e.eps_estimate) if pd.isna(e.surprise_pct) else float(e.surprise_pct)
        row = dict(
            ticker=e.ticker, report_date=e.report_date, reported_at=at, timing=timing_of(at),
            eps_estimate=e.eps_estimate, eps_actual=e.eps_actual,
            surprise_pct=surprise, result=classify(e.eps_actual, e.eps_estimate, surprise),
            sec_gap_days=None if pd.isna(sec_gap) else int(sec_gap),
            gap=r.gap, volume_peak_on_day1=r.volume_peak_on_day1,
            path=[None if v is None else round(v, 5) for v in r.path],
        )
        for w in WINDOWS:
            row[f"raw_{w}"], row[f"mkt_{w}"] = r.raw[w], r.vs_market[w]
        rows.append(row)
    n["stored"] = len(rows)
    upsert(engine, Company, companies.to_dict("records"), ["ticker"])
    if rows:
        upsert(engine, Event, rows, ["ticker", "report_date"])
    return n
