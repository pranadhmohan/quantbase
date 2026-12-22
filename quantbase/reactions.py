"""The core math: what did the stock do after the report?

The one rule that matters: measure from the last close BEFORE the news.

* Report out before 4pm New York time (pre-market or mid-session):
  base = previous trading day's close, day 1 = that same trading day.
* Report out at 4pm or later:
  base = that day's close, day 1 = the next trading day.
* Report on a weekend or holiday:
  base = last close before it, day 1 = the next trading day.

Measuring from the next *open* instead would skip the overnight jump, which is
where most of the reaction happens.

"Compared with the market" = stock return minus SPY return over the same dates.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import numpy as np

WINDOWS = (1, 3, 7, 30)  # trading days after the report
PATH_BEFORE, PATH_AFTER = 5, 30
MARKET_CLOSE_HOUR = 16


@dataclass(frozen=True)
class Prices:
    """One ticker's daily history, oldest first."""

    dates: np.ndarray  # datetime64[D]
    open: np.ndarray  # same adjustment as close
    close: np.ndarray  # split- and dividend-adjusted
    volume: np.ndarray


@dataclass(frozen=True)
class Reaction:
    base_date: np.datetime64
    day1_date: np.datetime64
    gap: float | None  # base close -> day 1 open
    raw: dict[int, float | None]
    vs_market: dict[int, float | None]
    path: list[float | None] = field(default_factory=list)  # vs market, day -5..+30
    volume_peak_on_day1: bool | None = None


def surprise_pct(actual: float | None, estimate: float | None) -> float | None:
    """(actual - estimate) / |estimate| * 100. None if it can't be computed."""
    if actual is None or estimate is None or actual != actual or estimate != estimate:
        return None
    if estimate == 0:
        return None
    return (actual - estimate) / abs(estimate) * 100


def classify(actual: float, estimate: float, surprise: float | None) -> str:
    """'beat', 'miss' or 'met'.

    Old figures are split-adjusted and rounded to a cent, so a real 20% beat can
    show up as $0.01 vs $0.01. When the rounded numbers tie, the provider's
    unrounded surprise decides; under 1% either way counts as 'met'.
    """
    diff = round(actual - estimate, 6)
    if diff == 0 and surprise is not None and surprise == surprise and abs(surprise) >= 1:
        diff = surprise
    return "beat" if diff > 0 else "miss" if diff < 0 else "met"


def timing_of(reported_at: datetime) -> str:
    """'before' the open, 'during' the session, or 'after' the close (NY time)."""
    if reported_at.hour >= MARKET_CLOSE_HOUR:
        return "after"
    minutes = reported_at.hour * 60 + reported_at.minute
    return "before" if minutes < 9 * 60 + 30 else "during"


def day1_index(dates: np.ndarray, reported_at: datetime) -> int | None:
    """Index of the first session that could react. None if outside the data."""
    day = np.datetime64(reported_at.date(), "D")
    side = "right" if timing_of(reported_at) == "after" else "left"
    i = int(np.searchsorted(dates, day, side=side))
    return i if 0 < i < len(dates) else None


def compute_reaction(
    stock: Prices, market: Prices, reported_at: datetime, max_gap_days: int = 7
) -> Reaction | None:
    """Return the reaction, or None if prices don't cover the report."""
    i = day1_index(stock.dates, reported_at)
    if i is None:
        return None
    base = i - 1
    if (stock.dates[i] - stock.dates[base]).astype(int) > max_gap_days:
        return None  # hole in the price data: refuse to guess

    def ratio(p: Prices, date, base_date) -> float | None:
        a, b = np.searchsorted(p.dates, date), np.searchsorted(p.dates, base_date)
        if a >= len(p.dates) or p.dates[a] != date or p.dates[b] != base_date:
            return None
        return float(p.close[a] / p.close[b] - 1)

    def moves(offset: int) -> tuple[float | None, float | None]:
        j = base + offset
        if not 0 <= j < len(stock.dates):
            return None, None
        own = float(stock.close[j] / stock.close[base] - 1)
        mkt = ratio(market, stock.dates[j], stock.dates[base])
        return own, None if mkt is None else own - mkt

    pairs = {w: moves(w) for w in WINDOWS}
    open_ = stock.open[i]
    near = stock.volume[i - 1 : i + 2]
    return Reaction(
        base_date=stock.dates[base],
        day1_date=stock.dates[i],
        gap=float(open_ / stock.close[base] - 1) if np.isfinite(open_) else None,
        raw={w: p[0] for w, p in pairs.items()},
        vs_market={w: p[1] for w, p in pairs.items()},
        path=[moves(k)[1] for k in range(-PATH_BEFORE, PATH_AFTER + 1)],
        volume_peak_on_day1=(
            bool(near.argmax() == 1) if len(near) == 3 and np.isfinite(near).all() else None
        ),
    )
