"""Database -> the two JSON files the website reads."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from .analysis import all_patterns
from .db import open_db
from .departed import DB_PATH as DEPARTED_PATH, comparison

SITE_DATA = Path("site/data")
DEPARTED_DB = Path(DEPARTED_PATH)


def load(engine) -> pd.DataFrame:
    df = pd.read_sql(
        "select e.*, c.name, c.sector, r.growth as rev_growth, r.growth_prev as rev_growth_prev, r.how as rev_how "
        "from events e join companies c using (ticker) "
        "left join revenue_growth r using (ticker, report_date) "
        "order by e.ticker, e.report_date", engine,
    )
    df["path"] = df["path"].map(json.loads)
    return df


def _pct(v):
    return None if pd.isna(v) else round(float(v) * 100, 2)


def export(engine, counts: dict | None = None, out: Path = SITE_DATA, kind: str = "build") -> dict:
    """`counts` are the drop counts of the run that just finished, stored under `kind`
    ("build" or "update"). The other run's counts are kept from the last export."""
    out.mkdir(parents=True, exist_ok=True)
    df = load(engine)
    patterns = all_patterns(df)
    old = out / "patterns.json"
    previous = json.loads(old.read_text()) if old.exists() else {}
    if DEPARTED_DB.exists():  # companies that left the index, kept in their own database
        patterns["departed"] = comparison(df, load(open_db(DEPARTED_DB)))
    for k in ("build", "update", "revenue", "departed"):  # drop counts of each kind of run, kept between runs
        key = f"{k}_counts" if k in ("revenue", "departed") else k  # those names hold analyses
        c = counts if (k == kind and counts) else previous.get(key)
        if c:
            patterns[key] = c
    if "update" in patterns and patterns["update"].get("from") and len(df):
        # Yahoo only returns each company's latest reports, so one run's count can fall short of
        # what's stored. The site states how many reports in the data came from those runs.
        patterns["update"] = {**patterns["update"], "in_data": int((df["report_date"] >= patterns["update"]["from"]).sum())}
    (out / "patterns.json").write_text(json.dumps(patterns, indent=1, allow_nan=False))
    # One company per line. Event = [date, timing, raw 1/3/7/30, vs market 1/3/7/30, result]
    # with moves in percent. No estimate, actual EPS or surprise %: those are Yahoo's figures,
    # whose terms bar republishing them (see README). Only results computed here go out.
    cols = ["raw_1", "raw_3", "raw_7", "raw_30", "mkt_1", "mkt_3", "mkt_7", "mkt_30"]
    lines = []
    for t, g in df.groupby("ticker"):
        ev = [
            [r.report_date, r.timing[0]] + [_pct(getattr(r, c)) for c in cols] + [r.result]
            for r in g.itertuples()
        ]
        rec = {"t": t, "n": g["name"].iloc[0], "s": g["sector"].iloc[0], "e": ev}
        lines.append(json.dumps(rec, separators=(",", ":"), allow_nan=False))
    (out / "companies.json").write_text("[\n" + ",\n".join(lines) + "\n]\n")
    return patterns
