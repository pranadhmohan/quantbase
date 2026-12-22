"""Quarterly revenue growth from SEC filings (XBRL company facts).

This is actual revenue only. There's no free source of past revenue *estimates*, so it
can't measure a revenue surprise. It measures whether revenue growth sped up or slowed.

Rules, so nothing is guessed:
* Companies label revenue differently, and many switched labels in 2018. Growth only ever
  compares two figures with the same label (tag).
* Growth compares a quarter with the same quarter a year earlier *as printed in the same
  filing*, so both figures are on the same basis.
* Q4 is rarely filed on its own. It's the annual total minus Q1-Q3, and only when those
  three quarters use the same tag, run back to back from the start of the fiscal year, and
  leave a positive Q4 of 80-100 days.
* Anything that fails is dropped, and the reason is counted.
"""
from __future__ import annotations

import pandas as pd

# Tried in this order for each quarter. Top-line "Revenues" first: for some companies the
# contract-revenue tag leaves out lease or interest income.
TAGS = (
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueGoodsNet",
    "RevenuesNetOfInterestExpense",
)
QUARTER_DAYS, YEAR_DAYS = (80, 100), (350, 380)
YEAR = pd.Timedelta(days=365)
SLACK = pd.Timedelta(days=7)
FORMS = ("10-Q", "10-K")  # original filings only, no amendments
MATCH_DAYS = 95  # a report covers the latest quarter that ended within this many days before it


def facts_frame(facts: dict) -> pd.DataFrame:
    """Company-facts JSON (the us-gaap part) -> one row per revenue figure in a 10-Q or 10-K."""
    rows = [
        {"tag": tag, "accn": f["accn"], "form": f["form"], "filed": f["filed"],
         "start": f["start"], "end": f["end"], "val": float(f["val"])}
        for tag in TAGS
        for f in facts.get(tag, {}).get("units", {}).get("USD", [])
        if f.get("form") in FORMS and "start" in f
    ]
    cols = ["tag", "accn", "form", "filed", "start", "end", "val"]
    df = pd.DataFrame(rows, columns=cols)
    for c in ("filed", "start", "end"):
        df[c] = pd.to_datetime(df[c])
    df["days"] = (df["end"] - df["start"]).dt.days
    return df.drop_duplicates(["tag", "accn", "start", "end", "val"])


def _one(g: pd.DataFrame) -> float | None:
    """The single value in `g`, or None if there's none or the filing disagrees with itself."""
    v = g["val"].unique()
    return float(v[0]) if len(v) == 1 else None


def reported_quarters(df: pd.DataFrame) -> pd.DataFrame:
    """Each filing's own quarter, with the year-earlier quarter from the same filing."""
    q = df[df["days"].between(*QUARTER_DAYS)]
    out = []
    for (tag, accn), g in q.groupby(["tag", "accn"]):
        end = g["end"].max()
        now = g[g["end"] == end]
        before = g[(g["end"] - (end - YEAR)).abs() <= SLACK]
        cur, prior = _one(now), _one(before)
        if cur is None or prior is None or cur <= 0 or prior <= 0 or now["start"].nunique() != 1:
            continue
        out.append({"tag": tag, "start": now["start"].iloc[0], "end": end, "revenue": cur,
                    "revenue_prior": prior, "filed": g["filed"].min(), "how": "reported"})
    out = _typed(pd.DataFrame(out, columns=["tag", "start", "end", "revenue", "revenue_prior", "filed", "how"]))
    return out.sort_values("filed").drop_duplicates(["tag", "end"], keep="first")


def _typed(q: pd.DataFrame) -> pd.DataFrame:
    """Dates as dates and money as floats, even when the table is empty."""
    for c in ("start", "end", "filed"):
        q[c] = pd.to_datetime(q[c])
    for c in ("revenue", "revenue_prior"):
        q[c] = q[c].astype(float)
    return q


def derived_q4(df: pd.DataFrame, quarters: pd.DataFrame) -> pd.DataFrame:
    """Q4 = year minus Q1-Q3, for both this year and last, all under one tag."""
    a = df[(df["form"] == "10-K") & df["days"].between(*YEAR_DAYS)]
    out = []
    for (tag, accn), g in a.groupby(["tag", "accn"]):
        end = g["end"].max()
        now = g[g["end"] == end]
        cur_y, prior_y = _one(now), _one(g[(g["end"] - (end - YEAR)).abs() <= SLACK])
        if cur_y is None or prior_y is None or now["start"].nunique() != 1:
            continue
        start = now["start"].iloc[0]
        q = quarters[(quarters["tag"] == tag) & (quarters["start"] >= start - pd.Timedelta(days=3))
                     & (quarters["end"] < end)].sort_values("end")
        if ((quarters["tag"] == tag) & ((quarters["end"] - end).abs() <= pd.Timedelta(days=3))).any():
            continue  # Q4 was filed on its own; use that one
        if len(q) != 3 or not _back_to_back(start, q):
            continue
        q4_start = q["end"].iloc[-1] + pd.Timedelta(days=1)
        cur, prior = cur_y - q["revenue"].sum(), prior_y - q["revenue_prior"].sum()
        if not QUARTER_DAYS[0] <= (end - q4_start).days <= QUARTER_DAYS[1] or cur <= 0 or prior <= 0:
            continue
        out.append({"tag": tag, "start": q4_start, "end": end, "revenue": cur, "revenue_prior": prior,
                    "filed": g["filed"].min(), "how": "Q4 from annual"})
    return _typed(pd.DataFrame(out, columns=quarters.columns))


def _back_to_back(start, q: pd.DataFrame, slack: int = 3) -> bool:
    expect = start
    for s, e in zip(q["start"], q["end"]):
        if abs((s - expect).days) > slack:
            return False
        expect = e + pd.Timedelta(days=1)
    return True


def quarterly_growth(facts: dict) -> pd.DataFrame:
    """One row per fiscal quarter: revenue, a year earlier, growth, and the previous
    quarter's growth under the same tag (None if that isn't clean too)."""
    df = facts_frame(facts)
    if df.empty:
        return _typed(pd.DataFrame(columns=["tag", "start", "end", "revenue", "revenue_prior", "filed", "how",
                                            "growth", "growth_prev"]))
    q = reported_quarters(df)
    q4 = derived_q4(df, q)
    q = pd.concat([q, q4], ignore_index=True) if len(q4) else q.reset_index(drop=True)
    # A year-earlier figure must agree, within 2x, with what the company first reported for
    # that quarter. Catches tagging slips like thousands filed as dollars.
    # Same tag if that quarter was reported under it, otherwise the first-filed figure under any tag.
    agrees = []
    for r in q.itertuples():
        then = q[(q["end"] - (r.end - YEAR)).abs() <= SLACK].sort_values("filed")
        first = then.loc[then["tag"] == r.tag, "revenue"]
        first = first if len(first) else then["revenue"]
        agrees.append(first.empty or 0.5 <= r.revenue_prior / first.iloc[0] <= 2)
    disagreed = int(len(q) - sum(agrees))
    q = q[pd.Series(agrees, index=q.index, dtype=bool)].copy()
    q["growth"] = q["revenue"] / q["revenue_prior"] - 1
    q["rank"] = q["tag"].map({t: i for i, t in enumerate(TAGS)})
    # Several tags can cover the same quarter: keep the first in TAGS order.
    q = q.sort_values(["end", "rank"])
    best = q.drop_duplicates("end", keep="first").copy()
    prev = []
    for r in best.itertuples():
        same = q[(q["tag"] == r.tag) & ((q["end"] - (r.start - pd.Timedelta(days=1))).abs() <= pd.Timedelta(days=3))]
        prev.append(float(same["growth"].iloc[0]) if len(same) else None)
    best["growth_prev"] = prev
    best = best.drop(columns="rank").reset_index(drop=True)
    best.attrs["disagreed"] = disagreed
    return best


def match_reports(reports: pd.DataFrame, growth: pd.DataFrame, raw: pd.DataFrame | None) -> pd.DataFrame:
    """For each report (ticker's report_date), the latest clean quarter that ended in the
    95 days before it. `reason` says why there's none."""
    out = []
    for r in reports.itertuples():
        day = pd.Timestamp(r.report_date)
        window = lambda d: (d["end"] < day) & (d["end"] >= day - pd.Timedelta(days=MATCH_DAYS))  # noqa: E731
        hit = growth[window(growth)].sort_values("end")
        row = {"ticker": r.ticker, "report_date": r.report_date}
        if len(hit):
            h = hit.iloc[-1]
            row |= {"quarter_end": h["end"].strftime("%Y-%m-%d"), "tag": h["tag"], "how": h["how"],
                    "revenue": h["revenue"], "revenue_prior": h["revenue_prior"], "growth": h["growth"],
                    "growth_prev": None if pd.isna(h["growth_prev"]) else h["growth_prev"], "reason": None}
        elif raw is None or raw.empty:
            row["reason"] = "no revenue in SEC data"
        elif window(raw).any():
            row["reason"] = "revenue filed, but not clean"
        else:
            row["reason"] = "quarter not in SEC data"
        out.append(row)
    return pd.DataFrame(out)


def build_revenue(engine, facts: dict[str, dict]) -> dict:
    """Match every stored report to clean SEC revenue and store it. Returns what was dropped and why."""
    from .db import RevenueGrowth, upsert

    reports = pd.read_sql("select ticker, report_date from events", engine)
    parts, disagreed = [], 0
    for t, g in reports.groupby("ticker"):
        f = facts.get(t)
        raw = facts_frame(f) if f else None
        growth = quarterly_growth(f) if f else quarterly_growth({})
        disagreed += growth.attrs.get("disagreed", 0)
        parts.append(match_reports(g, growth, raw))
    m = pd.concat(parts, ignore_index=True)
    n = {"reports": len(m), "matched": int(m["reason"].isna().sum())}
    n |= {k: int(v) for k, v in m["reason"].value_counts().items()}
    ok = m[m["reason"].isna()].drop(columns="reason")
    n["q4_from_annual"] = int((ok["how"] == "Q4 from annual").sum())
    n["with_previous_quarter"] = int(ok["growth_prev"].notna().sum())
    n["quarters_failing_cross_check"] = disagreed
    rows = [{k: (None if pd.isna(v) else v) for k, v in r.items()} for r in ok.to_dict("records")]
    if rows:
        upsert(engine, RevenueGrowth, rows, ["ticker", "report_date"])
    return n
