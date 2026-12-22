"""Five questions about every report in the database.

Each function takes the events table and returns plain dicts, always with the
sample size. Returns are "compared with the market" (stock minus SPY) unless
the name says raw. Ranges are 95% bootstrap intervals that resample whole
calendar weeks, because reports in the same week share news and aren't
independent.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

BUCKETS = [  # label, result, smallest and largest surprise size in %
    ("Missed by over 10%", "miss", 10, np.inf),
    ("Missed by up to 10%", "miss", -1, 10),
    ("Matched", "met", -1, np.inf),
    ("Beat by up to 5%", "beat", -1, 5),
    ("Beat by 5 to 10%", "beat", 5, 10),
    ("Beat by 10 to 20%", "beat", 10, 20),
    ("Beat by over 20%", "beat", 20, np.inf),
]


def prepare(df: pd.DataFrame) -> pd.DataFrame:
    return df.assign(week=pd.to_datetime(df["report_date"]).dt.strftime("%G-%V"))


def mean_ci(df: pd.DataFrame, col: str, draws: int = 2000, seed: int = 7) -> dict:
    """Mean with a week-clustered bootstrap 95% interval."""
    d = df[[col, "week"]].dropna()
    g = d.groupby("week")[col].agg(["sum", "size"]).to_numpy(float)
    pick = np.random.default_rng(seed).integers(0, len(g), (draws, len(g)))
    s = g[pick].sum(axis=1)
    lo, hi = np.percentile(s[:, 0] / s[:, 1], [2.5, 97.5])
    return {"mean": float(d[col].mean()), "lo": float(lo), "hi": float(hi), "n": len(d)}


def by_result(df):
    out = {}
    for r, g in df.groupby("result"):
        out[r] = mean_ci(g, "mkt_1") | {"rose": float((g["raw_1"] > 0).mean())}
    return out


def surprise_size(df):
    """Q1. Do bigger surprises mean bigger moves?"""
    d = df.dropna(subset=["surprise_pct"])
    size = d["surprise_pct"].abs()
    rows = [
        {"label": label} | mean_ci(d[(d.result == r) & (size > lo) & (size <= hi)], "mkt_1")
        for label, r, lo, hi in BUCKETS
    ]
    rho = spearmanr(d["surprise_pct"], d["mkt_1"]).statistic
    beats = d[d["result"] == "beat"]
    return {
        "rows": rows, "rank_corr": float(rho), "n": len(d),
        "rank_corr_beats": float(spearmanr(beats.surprise_pct, beats.mkt_1).statistic),
    }


def sectors(df):
    """Q2. Which sectors move the most? Typical (median) size, either direction."""
    rows = [
        {
            "sector": s, "typical": float(g["mkt_1"].abs().median()),
            "big": float((g["mkt_1"].abs() > 0.10).mean()), "n": len(g),
        }
        for s, g in df.groupby("sector")
    ]
    return sorted(rows, key=lambda r: -r["typical"])


def consistent(df, min_reports: int = 30, top: int = 12):
    """Q3. Who beats most often, and did it help the stock on the day?"""
    g = df.groupby(["ticker", "name"]).agg(
        n=("result", "size"), beats=("result", lambda r: int((r == "beat").sum())),
        avg_day1=("mkt_1", "mean"),
    ).reset_index()
    g = g[g["n"] >= min_reports]
    g["rate"] = g["beats"] / g["n"]
    best = g.sort_values(["rate", "n"], ascending=False).head(top)
    return {
        "rows": best.to_dict("records"), "companies": len(g), "perfect": int((g["rate"] == 1).sum()),
        "rank_corr": float(spearmanr(g["rate"], g["avg_day1"]).statistic),
        "top_avg_day1": float(best["avg_day1"].mean()),
    }


def good_news_falls(df):
    """Q4. How often does the stock go the 'wrong' way? Uses the raw move."""
    beat, miss = df[df.result == "beat"], df[df.result == "miss"]
    return {
        "beat_fell": float((beat["raw_1"] < 0).mean()), "beats": len(beat),
        "miss_rose": float((miss["raw_1"] > 0).mean()), "misses": len(miss),
    }


def stick_or_reverse(df):
    """Q5. After day 1, does the stock keep going or turn back by day 7 / 30?"""
    d = df.dropna(subset=["mkt_1", "mkt_7", "mkt_30"]).copy()
    d["later_7"] = d["mkt_7"] - d["mkt_1"]
    d["later_30"] = d["mkt_30"] - d["mkt_1"]
    sign = np.sign(d["mkt_1"])
    d["follow_7"], d["follow_30"] = d["later_7"] * sign, d["later_30"] * sign
    big = d[d["mkt_1"].abs() >= 0.05]
    return {
        "reversed_7": float((d["follow_7"] < 0).mean()), "n": len(d),
        "reversed_7_big": float((big["follow_7"] < 0).mean()), "n_big": len(big),
        "follow_7": mean_ci(d, "follow_7"), "follow_30": mean_ci(d, "follow_30"),
        "after_beat_30": mean_ci(d[d.result == "beat"], "later_30"),
        "after_miss_30": mean_ci(d[d.result == "miss"], "later_30"),
    }


def paths(df):
    """Average path vs the market, day -5 to +30, re-based to the last close before."""
    out = {"days": list(range(-5, 31))}
    for r in ("beat", "miss"):
        m = np.array(df.loc[df.result == r, "path"].tolist(), dtype=float)
        out[r] = np.nanmean(m, axis=0).round(5).tolist()
        out[f"n_{r}"] = len(m)  # reports averaged, shown beside the chart
    return out


def open_vs_close(df):
    """Why the base price matters: how much of the move is gone by the open?"""
    big = df[df["raw_1"].abs() >= 0.05].dropna(subset=["gap"])
    after_open = (1 + big["raw_1"]) / (1 + big["gap"]) - 1
    return {
        "n": len(big),
        "share_overnight": float((big["gap"] * np.sign(big["raw_1"])).sum() / big["raw_1"].abs().sum()),
        "wrong_sign_from_open": float((np.sign(after_open) != np.sign(big["raw_1"])).mean()),
    }


def thoughts(df):
    """Figures beside the "What I think is going on" answers on the Big patterns page."""
    miss = df[(df.result == "miss")].dropna(subset=["surprise_pct", "mkt_1"])
    usd = miss["eps_estimate"] - miss["eps_actual"]  # how far short, in dollars per share
    size = miss["surprise_pct"].abs()
    cents = [("Up to 2 cents", -np.inf, 0.02), ("2 to 10 cents", 0.02, 0.10), ("Over 10 cents", 0.10, np.inf)]
    d = df.dropna(subset=["mkt_1", "mkt_30"])
    return {
        "beat_share": float((df.result == "beat").mean()), "n": len(df),
        "miss_big": mean_ci(miss[size > 10], "mkt_1"), "miss_small": mean_ci(miss[size <= 10], "mkt_1"),
        "miss_by_usd": [{"label": lab} | mean_ci(miss[(usd > lo) & (usd <= hi)], "mkt_1") for lab, lo, hi in cents],
        "same_side_30": float((np.sign(d["mkt_30"]) == np.sign(d["mkt_1"])).mean()), "n_30": len(d),
        "always_beat": mean_ci(df[df.ticker.isin(beaters(df, 1.0))], "mkt_1"),
        "reward_over_time": reward_over_time(df),
    }


def beaters(df, min_rate: float, min_reports: int = 30) -> list[str]:
    """Companies with at least `min_reports` reports that beat in at least `min_rate` of them.
    Picked using the whole period, so later years help decide who is in the group."""
    g = df.groupby("ticker")["result"].agg(n="size", rate=lambda r: (r == "beat").mean())
    return g[(g["n"] >= min_reports) & (g["rate"] >= min_rate)].index.tolist()


def change_ci(early: pd.DataFrame, late: pd.DataFrame, col: str = "mkt_1", draws: int = 2000, seed: int = 7) -> dict:
    """Late mean minus early mean, with a 95% range that resamples whole weeks in each period."""
    rng = np.random.default_rng(seed)
    sums = []
    for d in (early, late):
        g = d.dropna(subset=[col]).groupby("week")[col].agg(["sum", "size"]).to_numpy(float)
        s = g[rng.integers(0, len(g), (draws, len(g)))].sum(axis=1)
        sums.append(s[:, 0] / s[:, 1])
    lo, hi = np.percentile(sums[1] - sums[0], [2.5, 97.5])
    return {"change": float(late[col].mean() - early[col].mean()), "lo": float(lo), "hi": float(hi),
            "early": float(early[col].mean()), "late": float(late[col].mean()),
            "n_early": int(early[col].notna().sum()), "n_late": int(late[col].notna().sum())}


def reward_over_time(df, split: str = "2021"):
    """Opinion test: for companies that keep beating, did the first-day reaction shrink over time?
    Size is |move| relative to all stocks in the same period; reward is the average move."""
    df = df.assign(abs_1=df["mkt_1"].abs())
    early, late = df[df.report_date < split], df[df.report_date >= split]
    out = {"early_years": f"{df.report_date.min()[:4]}-{int(split) - 1}", "late_years": f"{split}-{df.report_date.max()[:4]}"}
    for name, rate in (("always", 1.0), ("often", 0.9)):
        t = beaters(df, rate)
        e, l = early[early.ticker.isin(t)], late[late.ticker.isin(t)]
        out[name] = {"companies": len(t), "reward": change_ci(e, l),
                     "size_early": float(e.abs_1.mean() / early.abs_1.mean()),
                     "size_late": float(l.abs_1.mean() / late.abs_1.mean())}
    out["all_beats"] = {"reward": change_ci(early[early.result == "beat"], late[late.result == "beat"])}
    return out


def revenue_test(df):
    """Hypothesis #3: do beats fall when revenue growth slows? Revenue is the actual figure from
    SEC filings (no estimates exist for free), so this tests slowing growth, not a revenue miss."""
    if "rev_growth" not in df or df["rev_growth"].notna().sum() == 0:
        return None
    d = df.dropna(subset=["rev_growth", "rev_growth_prev", "mkt_1", "raw_1"]).copy()
    d["fell"] = (d["raw_1"] < 0).astype(float)
    d["slowed"] = d["rev_growth"] < d["rev_growth_prev"]
    beats = d[d.result == "beat"]

    def groups(g):
        return {name: {"fell": mean_ci(x, "fell"), "move": mean_ci(x, "mkt_1")}
                for name, x in (("slowed", g[g.slowed]), ("sped_up", g[~g.slowed]))}

    size = beats["surprise_pct"].abs()
    slowed, sped = beats[beats.slowed], beats[~beats.slowed]
    # Beats that fell "because of" slowing growth: how many fewer would have fallen if slowed
    # beats fell as often as sped-up ones, as a share of all beats that fell.
    extra = (slowed["fell"].mean() - sped["fell"].mean()) * len(slowed)
    return {
        "explained": {"extra_falls": float(extra), "beats_fell": int(beats["fell"].sum()),
                      "share": float(extra / beats["fell"].sum())},
        "halves": {name: groups(g[g.result == "beat"]) for name, g in
                   ((f"{d.report_date.min()[:4]}-2020", d[d.report_date < "2021"]),
                    (f"2021-{d.report_date.max()[:4]}", d[d.report_date >= "2021"]))},
        "matched": int(df["rev_growth"].notna().sum()), "events": len(df), "n": len(d),
        "beats": groups(beats),
        "small_beats": groups(beats[size <= 5]), "big_beats": groups(beats[size > 5]),
        "misses": groups(d[d.result == "miss"]),
        "shrinking": {"fell": mean_ci(beats[beats.rev_growth < 0], "fell"),
                      "move": mean_ci(beats[beats.rev_growth < 0], "mkt_1")},
        "slowed_share": {"fell": float(beats.loc[beats.fell == 1, "slowed"].mean()),
                         "rose": float(beats.loc[beats.fell == 0, "slowed"].mean())},
        "q4_from_annual": int((df["rev_how"] == "Q4 from annual").sum()),
    }


def worked_example(df, ticker: str = "FISV", day: str = "2025-10-29"):
    """The How it works page's opening case: the move from the open vs from the prior close."""
    row = df[(df.ticker == ticker) & (df.report_date == day)].dropna(subset=["gap", "raw_1"])
    if row.empty:
        return None
    r = row.iloc[0]
    return {
        "ticker": ticker, "name": r["name"], "date": day, "timing": r["timing"],
        "from_close": float(r["raw_1"]), "from_open": float((1 + r["raw_1"]) / (1 + r["gap"]) - 1),
    }


def checks(df):
    """Do the headline numbers survive on the strictest data?"""
    strict = df[df["sec_gap_days"].eq(0) & df["volume_peak_on_day1"].eq(1)]
    by_half = {}
    halves = (("2016-2020", df[df.report_date < "2021"]),
              ("2021-2025", df[(df.report_date >= "2021") & (df.report_date < "2026")]))
    for name, g in halves:
        by_half[name] = {r: float(g.loc[g.result == r, "mkt_1"].mean()) for r in ("beat", "miss")}
    compared = df["sec_gap_days"].notna()
    return {
        "sec_compared": int(compared.sum()), "sec_unchecked": int((~compared).sum()),
        "sec_same_day": float((df.loc[compared, "sec_gap_days"] == 0).mean()),
        "volume_peak": float(df["volume_peak_on_day1"].mean()),
        "strict_n": len(strict),
        "strict": {r: float(strict.loc[strict.result == r, "mkt_1"].mean()) for r in ("beat", "miss")},
        "by_half": by_half,
    }


def all_patterns(df: pd.DataFrame) -> dict:
    df = prepare(df)
    return {
        "events": len(df), "companies": int(df.ticker.nunique()),
        "first": df.report_date.min(), "last": df.report_date.max(),
        "result_counts": {k: int(v) for k, v in df.result.value_counts().items()},
        "typical_move": float(df.raw_1.abs().median()),
        "by_result": by_result(df), "surprise_size": surprise_size(df), "sectors": sectors(df),
        "consistent": consistent(df), "good_news_falls": good_news_falls(df),
        "stick_or_reverse": stick_or_reverse(df), "paths": paths(df),
        "open_vs_close": open_vs_close(df), "example": worked_example(df), "thoughts": thoughts(df), "revenue": revenue_test(df), "checks": checks(df),
    }
