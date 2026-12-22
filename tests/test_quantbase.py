import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quantbase.build import build, match_sec
from quantbase.db import open_db
from quantbase.reactions import Prices, classify, compute_reaction, surprise_pct, timing_of
from quantbase.sources import DataSource

# Mon 5 Jan 2026 onward, weekdays only
DATES = np.arange("2026-01-05", "2026-04-01", dtype="datetime64[D]")
DATES = DATES[np.is_busday(DATES)]
N = len(DATES)


def flat(level=100.0):
    return np.full(N, level)


def stock_that_gaps(day: int):
    """100 until `day`, opens there at 90, closes at 91 and stays."""
    close, open_ = flat(), flat()
    close[day:], open_[day:] = 91, 91
    open_[day] = 90
    vol = flat(1000.0)
    vol[day] = 9000
    return Prices(DATES, open_, close, vol)


MARKET = Prices(DATES, flat(), flat(), flat())


def test_overnight_drop_is_counted():
    # The bug in the first version: measured from the open this looks like +1.1%.
    r = compute_reaction(stock_that_gaps(3), MARKET, datetime(2026, 1, 7, 16, 5))  # Wed after close
    assert r.day1_date == np.datetime64("2026-01-08")
    assert r.raw[1] == pytest.approx(-0.09)
    assert r.gap == pytest.approx(-0.10)
    assert r.volume_peak_on_day1


def test_before_open_uses_same_day_and_prior_close():
    r = compute_reaction(stock_that_gaps(3), MARKET, datetime(2026, 1, 8, 7, 0))
    assert (str(r.base_date), str(r.day1_date)) == ("2026-01-07", "2026-01-08")
    assert r.raw[1] == pytest.approx(-0.09)


def test_friday_night_and_weekend_go_to_monday():
    s = stock_that_gaps(5)
    for at in (datetime(2026, 1, 9, 17), datetime(2026, 1, 10, 8)):
        r = compute_reaction(s, MARKET, at)
        assert (str(r.base_date), str(r.day1_date)) == ("2026-01-09", "2026-01-12")


def test_market_move_is_subtracted():
    m = flat()
    m[3:] = 102
    r = compute_reaction(stock_that_gaps(3), Prices(DATES, m, m, flat()), datetime(2026, 1, 8, 7))
    assert r.vs_market[1] == pytest.approx(-0.11)


def test_path_is_zero_at_base_and_matches_windows():
    r = compute_reaction(stock_that_gaps(10), MARKET, datetime(2026, 1, 19, 7))
    assert len(r.path) == 36 and r.path[5] == 0
    assert r.path[6] == pytest.approx(r.vs_market[1])
    assert r.path[35] == pytest.approx(r.vs_market[30])


def test_not_enough_future_prices_is_none_not_zero():
    r = compute_reaction(stock_that_gaps(N - 2), MARKET, datetime.combine(DATES[N - 2].astype(object), datetime.min.time()))
    assert r.raw[1] is not None and r.raw[30] is None


def test_outside_price_history_or_hole_is_none():
    assert compute_reaction(MARKET, MARKET, datetime(2027, 1, 1)) is None
    keep = np.r_[0:3, 20:N]
    holey = Prices(DATES[keep], flat()[keep], flat()[keep], flat()[keep])
    assert compute_reaction(holey, MARKET, datetime(2026, 1, 12, 7)) is None


def test_timing():
    assert timing_of(datetime(2026, 1, 5, 9, 29)) == "before"
    assert timing_of(datetime(2026, 1, 5, 9, 30)) == "during"
    assert timing_of(datetime(2026, 1, 5, 16, 0)) == "after"


@pytest.mark.parametrize("a,e,want", [(1.1, 1.0, 10), (-0.25, -0.5, 50), (1, 0, None), (None, 1, None), (float("nan"), 1, None)])
def test_surprise(a, e, want):
    got = surprise_pct(a, e)
    assert got is None if want is None else got == pytest.approx(want)


class Fake(DataSource):
    def earnings(self, tickers, start, end):
        return pd.DataFrame(
            {
                "ticker": ["AAA"] * 3,
                "reported_at": [datetime(2026, 1, 8, 7), datetime(2026, 1, 20, 7), datetime(2026, 2, 5, 7)],
                "eps_estimate": [1.0, 1.0, 1.0],
                "eps_actual": [0.9, np.nan, 1.2],
            }
        )

    def prices(self, tickers, start):
        return {"AAA": stock_that_gaps(3), "SPY": MARKET}


def test_build_twice_no_duplicates_and_counts_drops(tmp_path):
    engine = open_db(tmp_path / "t.db")
    co = pd.DataFrame([{"ticker": "AAA", "name": "Aaa", "sector": "Tech"}])
    sec = pd.DataFrame({"ticker": ["AAA", "AAA"], "sec_date": pd.to_datetime(["2026-01-08", "2026-02-12"])})
    for _ in range(2):
        n = build(engine, Fake(), co, sec, "2026-01-01", "2026-12-31")
    assert n == {"found": 3, "missing_eps": 1, "date_conflict": 1, "no_prices": 0, "stored": 1}
    df = pd.read_sql("select * from events", engine)
    assert len(df) == 1 and df.raw_1[0] == pytest.approx(-0.09)


def test_update_export_keeps_build_drop_counts(tmp_path, monkeypatch):
    import quantbase.export as ex

    monkeypatch.setattr(ex, "load", lambda engine: pd.DataFrame(columns=["ticker"]))
    monkeypatch.setattr(ex, "all_patterns", lambda df: {})
    monkeypatch.setattr(ex, "DEPARTED_DB", tmp_path / "none.db")
    ex.export(None, {"date_conflict": 442}, tmp_path, kind="build")
    ex.export(None, {"stored": 12}, tmp_path, kind="update")
    ex.export(None, None, tmp_path, kind="export")
    p = json.loads((tmp_path / "patterns.json").read_text())
    assert p["build"] == {"date_conflict": 442} and p["update"] == {"stored": 12}


def test_sec_match_keeps_order():
    ev = pd.DataFrame({"ticker": ["B", "A"], "reported_at": pd.to_datetime(["2026-03-02 07:00", "2026-01-05 16:05"])})
    sec = pd.DataFrame({"ticker": ["A", "B"], "sec_date": pd.to_datetime(["2026-01-06", "2026-03-02"])})
    assert match_sec(ev, sec).tolist() == [0, 1]


@pytest.mark.parametrize("a,e,s,want", [
    (1.1, 1.0, 10, "beat"), (0.9, 1.0, -10, "miss"), (0.1 + 0.2, 0.3, 0, "met"),
    (0.01, 0.01, 22.0, "beat"),  # rounding hid a real beat
    (2.0, 2.0, 0.2, "met"),  # a fraction of a cent is not a beat
    (1.0, 1.0, None, "met"),
])
def test_classify(a, e, s, want):
    assert classify(a, e, s) == want


# companies.json event row: [date, timing, raw 1/3/7/30, vs market 1/3/7/30, result]
ROW = 11


def no_raw_eps(companies, eps_values=()):
    """Every event row holds only date, timing, our computed moves and the result: no estimate,
    actual EPS or surprise %. Those are Yahoo's figures and must never be republished."""
    for c in companies:
        assert set(c) == {"t", "n", "s", "e"}, f"{c.get('t')}: unexpected fields {set(c)}"
        for e in c["e"]:
            assert len(e) == ROW, f"{c['t']} {e[0]}: {len(e)} fields, expected {ROW}"
            assert e[1] in ("b", "d", "a") and e[-1] in ("beat", "miss", "met")
            assert all(v is None or isinstance(v, (int, float)) for v in e[2:-1])
            assert not set(e[2:-1]) & set(eps_values), f"{c['t']} {e[0]}: an EPS figure leaked"


def test_companies_json_has_no_estimate_or_actual_eps(tmp_path, monkeypatch):
    import quantbase.export as ex

    engine = open_db(tmp_path / "t.db")
    co = pd.DataFrame([{"ticker": "AAA", "name": "Aaa", "sector": "Tech"}])
    sec = pd.DataFrame({"ticker": ["AAA"], "sec_date": pd.to_datetime(["2026-01-08"])})
    build(engine, Fake(), co, sec, "2026-01-01", "2026-12-31")
    monkeypatch.setattr(ex, "all_patterns", lambda df: {})
    monkeypatch.setattr(ex, "DEPARTED_DB", tmp_path / "none.db")
    ex.export(engine, None, tmp_path, kind="export")
    out = json.loads((tmp_path / "companies.json").read_text())
    assert out and out[0]["e"]
    no_raw_eps(out, eps_values=(1.0, 0.9, 1.2))  # Fake's estimate and actuals
    text = (tmp_path / "companies.json").read_text()
    assert "eps" not in text.lower() and "estimate" not in text.lower()


def test_published_site_has_no_raw_yahoo_figures():
    f = Path("site/data/companies.json")
    if not f.exists():
        pytest.skip("run `python -m quantbase build` first")
    no_raw_eps(json.loads(f.read_text()))
    keys = []
    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                keys.append(k.lower()); walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(json.loads(Path("site/data/patterns.json").read_text()))
    raw = ("eps_estimate", "eps_actual", "estimate", "actual", "surprise_pct", "median_usd")  # counts like missing_eps are fine
    assert not [k for k in keys if k in raw or k.endswith(raw)]
    site = Path("site/app.js").read_text() + Path("site/index.html").read_text()
    assert "fonts.googleapis" not in site and "fonts.gstatic" not in site


def test_site_headlines_still_true():
    """The site's headings are fixed text. This fails if new data makes one false."""
    f = Path("site/data/patterns.json")
    if not f.exists():
        pytest.skip("run `python -m quantbase build` first")
    p = json.loads(f.read_text())
    size = {r["label"]: r for r in p["surprise_size"]["rows"]}
    assert size["Beat by up to 5%"]["hi"] < 0 < size["Beat by 5 to 10%"]["lo"]
    assert p["good_news_falls"]["beat_fell"] > 1 / 3
    days = p["paths"]["days"]
    d1, d30 = days.index(1), days.index(30)
    for r in ("beat", "miss"):
        assert abs(p["paths"][r][d1]) > 0.6 * abs(p["paths"][r][d30])
    assert p["sectors"][0]["sector"] == "Information Technology"
    assert p["sectors"][-1]["sector"] == "Utilities"
    assert p["consistent"]["rows"][0]["rate"] == 1
    assert p["open_vs_close"]["share_overnight"] > 0.5
    ex = p["example"]  # How it works: "It reported before the open ... Looks like nothing happened."
    assert ex["timing"] == "before"
    assert abs(ex["from_open"]) < 0.03 and ex["from_close"] < -0.2


def test_what_i_think_claims_still_true():
    """Pranadh's "What I think is going on" section states these in fixed words. Fails if new data
    makes one false, so the words can be revisited rather than left standing."""
    f = Path("site/data/patterns.json")
    if not f.exists():
        pytest.skip("run `python -m quantbase build` first")
    p = json.loads(f.read_text())
    t, rows = p["thoughts"], {r["label"]: r for r in p["surprise_size"]["rows"]}
    # 1. "Most companies beat the estimate, about three in four reports": about three in four reports
    # beat, and most companies beat in over half their reports. "A small beat isn't impressive anymore".
    assert 0.7 <= t["beat_share"] <= 0.8
    companies = json.loads(Path("site/data/companies.json").read_text())
    beat_rates = [sum(e[-1] == "beat" for e in c["e"]) / len(c["e"]) for c in companies if c["e"]]
    assert sum(r > 0.5 for r in beat_rates) > len(beat_rates) / 2
    assert rows["Beat by up to 5%"]["mean"] < 0 < rows["Beat by over 20%"]["lo"]
    # 2. "Does the size of a miss matter?" The heading only asks. The figures beside it say "Measured in
    # dollars instead of percent, bigger misses did hurt more", so by percent small and big misses must
    # both fall with overlapping ranges, and "Even a small miss can raise concerns" needs small misses to fall
    big, small = t["miss_big"], t["miss_small"]
    assert big["hi"] < 0 and small["hi"] < 0
    assert big["lo"] <= small["hi"] and small["lo"] <= big["hi"]
    # "Even a miss of a couple cents hurts, but in dollars, bigger misses hurt more": the smallest
    # dollar misses (up to 2 cents) average below zero, with the whole range below zero; each bigger
    # group falls further, and the two ends' ranges don't overlap
    c2, c10, cbig = t["miss_by_usd"]
    assert c2["label"] == "Up to 2 cents"
    assert c2["mean"] < 0 and c2["hi"] < 0
    assert c2["mean"] > c10["mean"] > cbig["mean"] and cbig["hi"] < c2["lo"]
    # 3. "some beats still fall": a large share, not a rare case
    assert p["good_news_falls"]["beat_fell"] > 0.25
    # 3, "Partly supported" by revenue growth: beats with slowing growth fall more often (ranges
    # apart), within small and big beats and in both periods, yet that explains only part of it.
    r = p["revenue"]
    assert r["matched"] / r["events"] > 0.8
    for g in (r["beats"], r["small_beats"], r["big_beats"], *r["halves"].values()):
        assert g["slowed"]["fell"]["mean"] > g["sped_up"]["fell"]["mean"]
    assert r["beats"]["slowed"]["fell"]["lo"] > r["beats"]["sped_up"]["fell"]["hi"]
    assert 0.05 < r["explained"]["share"] < 0.2  # "only part of it", about a tenth
    # 4. "the day 1 move mostly sticks", and beats drift up a little by day 30
    assert t["same_side_30"] > 0.6
    assert abs(p["stick_or_reverse"]["follow_30"]["mean"]) < 0.01
    assert p["stick_or_reverse"]["after_beat_30"]["lo"] > 0
    # 5. "companies that consistently beat": the group exists and is shown
    assert t["always_beat"]["n"] >= 30 * p["consistent"]["perfect"] > 0
    # 5, opinion test: "Not in size" and "What shrank was the reward" (more than for all beats)
    o = t["reward_over_time"]
    assert o["often"]["size_late"] >= 0.95 * o["often"]["size_early"]
    assert o["often"]["reward"]["hi"] < 0
    assert o["often"]["reward"]["change"] < o["all_beats"]["reward"]["change"]


# ---------- revenue from SEC filings ----------
from quantbase.revenue import match_reports, quarterly_growth  # noqa: E402


def facts(*rows):
    """rows: (tag, start, end, value, filing id, form, filed)"""
    out = {}
    for tag, start, end, val, accn, form, filed in rows:
        out.setdefault(tag, {"units": {"USD": []}})["units"]["USD"].append(
            {"start": start, "end": end, "val": val, "accn": accn, "form": form, "filed": filed})
    return out


def year_of_filings(tag="Revenues", q4_tag=None, skip_q2=False):
    """Fiscal year Jan-Dec 2025: three 10-Qs (each with last year's quarter) and a 10-K with only annual totals."""
    rows = []
    for i, (s, e, ps, pe) in enumerate([("2025-01-01", "2025-03-31", "2024-01-01", "2024-03-31"),
                                        ("2025-04-01", "2025-06-30", "2024-04-01", "2024-06-30"),
                                        ("2025-07-01", "2025-09-30", "2024-07-01", "2024-09-30")]):
        if skip_q2 and i == 1:
            continue
        rows += [(tag, s, e, 100.0, f"q{i}", "10-Q", e), (tag, ps, pe, 90.0, f"q{i}", "10-Q", e)]
    t = q4_tag or tag
    rows += [(t, "2025-01-01", "2025-12-31", 420.0, "k", "10-K", "2026-02-10"),
             (t, "2024-01-01", "2024-12-31", 360.0, "k", "10-K", "2026-02-10")]
    return facts(*rows)


def test_q4_is_the_year_minus_three_quarters():
    g = quarterly_growth(year_of_filings())
    q4 = g[g["end"] == "2025-12-31"].iloc[0]
    assert q4["how"] == "Q4 from annual"
    assert (q4["revenue"], q4["revenue_prior"]) == (120.0, 90.0)
    assert q4["growth"] == pytest.approx(120 / 90 - 1)
    assert q4["growth_prev"] == pytest.approx(100 / 90 - 1)  # Q3, same tag


def test_q4_not_derived_across_labels_or_gaps():
    assert "2025-12-31" not in quarterly_growth(year_of_filings(q4_tag="SalesRevenueNet"))["end"].astype(str).tolist()
    assert "2025-12-31" not in quarterly_growth(year_of_filings(skip_q2=True))["end"].astype(str).tolist()


def test_growth_uses_the_year_earlier_figure_from_the_same_filing():
    f = facts(("Revenues", "2025-01-01", "2025-03-31", 100.0, "a", "10-Q", "2025-04-30"),
              ("Revenues", "2024-01-01", "2024-03-31", 80.0, "a", "10-Q", "2025-04-30"),   # restated basis
              ("Revenues", "2024-01-01", "2024-03-31", 50.0, "old", "10-Q", "2024-04-30"))  # as first filed
    g = quarterly_growth(f)
    assert g[g["end"] == "2025-03-31"]["growth"].iloc[0] == pytest.approx(0.25)


def test_filing_that_disagrees_with_itself_is_dropped():
    f = facts(("Revenues", "2025-01-01", "2025-03-31", 100.0, "a", "10-Q", "2025-04-30"),
              ("Revenues", "2025-01-01", "2025-03-31", 105.0, "a", "10-Q", "2025-04-30"),
              ("Revenues", "2024-01-01", "2024-03-31", 80.0, "a", "10-Q", "2025-04-30"))
    assert quarterly_growth(f).empty


def test_reports_without_clean_revenue_are_dropped_with_a_reason():
    from quantbase.revenue import facts_frame

    f = year_of_filings(q4_tag="SalesRevenueNet")
    reports = pd.DataFrame({"ticker": "AAA", "report_date": ["2025-04-24", "2026-01-29", "2026-09-01"]})
    m = match_reports(reports, quarterly_growth(f), facts_frame(f)).set_index("report_date")
    assert m.loc["2025-04-24", "growth"] == pytest.approx(100 / 90 - 1) and pd.isna(m.loc["2025-04-24", "reason"])
    assert m.loc["2026-01-29", "reason"] == "revenue filed, but not clean"  # Q4 labels didn't match
    assert m.loc["2026-09-01", "reason"] == "quarter not in SEC data"


def test_company_with_only_annual_revenue_gives_no_quarters_and_no_crash():
    f = facts(("Revenues", "2025-01-01", "2025-12-31", 420.0, "k", "10-K", "2026-02-10"),
              ("Revenues", "2024-01-01", "2024-12-31", 360.0, "k", "10-K", "2026-02-10"))
    assert quarterly_growth(f).empty


def test_year_earlier_figure_must_match_what_was_first_reported():
    def two_years(prior_in_new_filing):
        return facts(("Revenues", "2024-01-01", "2024-03-31", 50.0, "old", "10-Q", "2024-04-30"),
                     ("Revenues", "2023-01-01", "2023-03-31", 40.0, "old", "10-Q", "2024-04-30"),
                     ("Revenues", "2025-01-01", "2025-03-31", 60.0, "new", "10-Q", "2025-04-30"),
                     ("Revenues", "2024-01-01", "2024-03-31", prior_in_new_filing, "new", "10-Q", "2025-04-30"))
    ends = lambda g: g["end"].astype(str).tolist()  # noqa: E731
    assert "2025-03-31" not in ends(quarterly_growth(two_years(0.05)))  # filed in thousands by mistake
    assert "2025-03-31" in ends(quarterly_growth(two_years(48.0)))  # a small restatement is fine


def test_cross_check_falls_back_to_another_label():
    f = facts(("Revenues", "2024-01-01", "2024-03-31", 50.0, "old", "10-Q", "2024-04-30"),
              ("Revenues", "2023-01-01", "2023-03-31", 40.0, "old", "10-Q", "2024-04-30"),
              ("SalesRevenueNet", "2025-01-01", "2025-03-31", 60.0, "new", "10-Q", "2025-04-30"),
              ("SalesRevenueNet", "2024-01-01", "2024-03-31", 0.05, "new", "10-Q", "2025-04-30"))
    assert "2025-03-31" not in quarterly_growth(f)["end"].astype(str).tolist()


# ---------- companies that left the S&P 500 ----------
from quantbase.departed import WhileMember, coverage, departures, words  # noqa: E402


def test_company_names_compare_on_their_distinctive_words():
    assert words("Priceline.com Inc") == words("PRICELINE GROUP INC.")
    assert words("Under Armour (Class A)") == words("Under Armour")
    assert words("Raytheon Company") < words("RAYTHEON TECHNOLOGIES CORP")


def membership_and_today():
    d = pd.to_datetime
    members = pd.DataFrame({
        "ticker": ["FB", "META", "APC", "GL", "RTN", "UTX", "RTX"],
        "company": ["Facebook", "Meta", "Anadarko Petroleum", "Globe Life", "Raytheon Company", "United Technologies", "RTX"],
        "start_date": d(["2013-12-23", "2022-06-09", "1997-07-28", "2019-08-09", "1996-01-02", "1996-01-02", "2020-04-03"]),
        "end_date": d(["2022-06-09", None, "2019-08-09", None, "2020-04-06", "2020-04-03", None])})
    today = pd.DataFrame({"ticker": ["META", "GL", "RTX"], "name": ["Meta Platforms", "Globe Life", "RTX Corporation"],
                          "date_added": d(["2013-12-23", "1989-04-01", "1957-03-04"]), "cik": [1, 2, 3]})
    names = {1: ["Meta Platforms, Inc.", "FACEBOOK INC"], 2: ["Globe Life Inc.", "TORCHMARK CORP"],
             3: ["RTX Corp", "RAYTHEON TECHNOLOGIES CORP", "UNITED TECHNOLOGIES CORP"]}
    return members, today, names.get


def test_renames_are_not_departures_but_same_day_changes_can_be():
    left = departures(*membership_and_today()).set_index("ticker")["renamed_to"]
    assert left["FB"] == "META"  # Meta's former name was Facebook
    assert pd.isna(left["APC"])  # Globe Life started that day, but it was never Anadarko
    # Two old tickers can't both become RTX: only the exact name (United Technologies) counts.
    assert left["UTX"] == "RTX" and pd.isna(left["RTN"])


def test_only_reports_while_a_member_count_and_share_classes_count_once():
    left = pd.DataFrame({"ticker": ["UA", "UAA", "XX"], "company": ["Under Armour", "Under Armour (Class A)", "Gone Co"],
                         "start": pd.to_datetime(["2010-01-01", "2016-12-07", "2014-01-01"]),
                         "end": pd.to_datetime(["2016-12-31", "2016-12-31", "2016-06-30"])})
    dates = pd.to_datetime(["2015-10-01", "2016-02-01", "2016-05-01", "2016-08-01", "2017-02-01"])
    e = pd.DataFrame({"ticker": ["UA"] * 5 + ["UAA"] * 5, "report_date": list(dates) * 2,
                      "eps_estimate": 1.0, "eps_actual": 1.1})
    c = coverage(left, e).set_index("ticker")
    assert c.loc["UA", "reports"] == 3  # 2016 only: not before 2016, not after it left
    assert c.loc["UAA", "reports"] == 0 and not c.loc["UAA", "duplicate_class"]
    assert c.loc["XX", "reports"] == 0
    left.loc[1, "start"] = pd.Timestamp("2016-01-01")
    c = coverage(left, e).set_index("ticker")
    assert c["duplicate_class"].sum() == 1  # same company, both with reports: one is dropped


def test_departed_source_keeps_only_reports_while_a_member():
    class Files:
        def earnings(self, tickers, start, end):
            return pd.DataFrame({"ticker": ["XX", "XX"], "reported_at": pd.to_datetime(["2016-03-01 07:00", "2017-03-01 07:00"]),
                                 "eps_estimate": 1.0, "eps_actual": 1.1})
    s = WhileMember({"XX": (pd.Timestamp("2016-01-01"), pd.Timestamp("2016-06-30"))})
    s.files = Files()
    assert s.earnings(["XX"], "2016-01-01", "2100-01-01")["reported_at"].dt.year.tolist() == [2016]


def test_departed_claims_on_the_site_still_true():
    """What it can't tell you: those that left did worse, most of all after misses, and adding
    them moves the overall figures only a little."""
    f = Path("site/data/patterns.json")
    if not f.exists():
        pytest.skip("run `python -m quantbase build` first")
    p = json.loads(f.read_text())
    if "departed" not in p:
        pytest.skip("run `python -m quantbase departed` first")
    d, n = p["departed"], p["departed_counts"]
    assert n["no_estimates"] + n["with_estimates"] == n["departures"]
    assert d["departed"]["miss"]["hi"] < d["today"]["miss"]["lo"]  # worse after misses, ranges apart
    worse = [d["departed"][k]["mean"] < d["today"][k]["mean"] for k in ("beat", "miss", "small_beat", "big_beat", "drift")]
    assert all(worse)
    gaps = {k: d["departed"][k]["mean"] - d["today"][k]["mean"] for k in ("beat", "miss", "small_beat", "big_beat", "drift")}
    assert min(gaps, key=gaps.get) == "miss"  # "most of all after missing estimates"
    for k in ("beat", "miss", "small_beat", "big_beat", "drift"):  # "moves the overall figures only a little"
        a, b = d["today"][k]["mean"], d["with"][k]["mean"]
        assert abs(a - b) < 0.005 and (a > 0) == (b > 0)
    assert d["with"]["drift"]["lo"] > 0


class OldAndNewTickers(DataSource):
    """BK filed until its switch to BNY; BBT's history is also filed under TFC already."""
    rows = [("BK", "2024-01-12"), ("BK", "2024-04-16"), ("BK", "2026-07-01"),  # last one is after the switch
            ("BNY", "2025-07-15"),
            ("BBT", "2018-01-18"), ("TFC", "2018-01-18"), ("TFC", "2020-01-17")]

    def earnings(self, tickers, start, end):
        d = pd.DataFrame(self.rows, columns=["ticker", "day"])
        d = d[d["ticker"].isin(tickers)]
        return pd.DataFrame({"ticker": d["ticker"], "reported_at": pd.to_datetime(d["day"]) + pd.Timedelta(hours=7),
                             "eps_estimate": 1.0, "eps_actual": 1.1}).reset_index(drop=True)

    def prices(self, tickers, start):
        return {t: t for t in tickers}


def test_old_ticker_history_counts_for_the_new_ticker_once():
    from quantbase.sources import Renamed, relabel_sec

    moved = pd.DataFrame({"old": ["BK", "BBT"], "new": ["BNY", "TFC"],
                          "end": pd.to_datetime(["2026-05-21", "2019-12-09"])})
    src = Renamed(OldAndNewTickers(), moved)
    ev = src.earnings(["BNY", "TFC"], "2016-01-01", "2030-01-01")
    got = sorted(zip(ev["ticker"], ev["reported_at"].dt.strftime("%Y-%m-%d")))
    assert got == [("BNY", "2024-01-12"), ("BNY", "2024-04-16"), ("BNY", "2025-07-15"),  # BK's, then BNY's own
                   ("TFC", "2018-01-18"), ("TFC", "2020-01-17")]  # BBT's copy of 2018-01-18 not counted twice
    assert "BK" not in set(ev["ticker"]) and src.prices(["BNY"], "2016-01-01") == {"BNY": "BNY"}
    sec = relabel_sec(pd.DataFrame({"ticker": ["BK"], "sec_date": pd.to_datetime(["2024-01-12"])}), moved)
    assert set(sec["ticker"]) == {"BK", "BNY"}


def test_renamed_companies_keep_their_history_on_the_site():
    f = Path("site/data/companies.json")
    if not f.exists():
        pytest.skip("run `python -m quantbase build` first")
    n = {c["t"]: len(c["e"]) for c in json.loads(f.read_text())}
    assert n["BNY"] >= 30 and n["ECHO"] >= 30, "history under BK / SATS is missing"


def test_sec_revenue_cache_is_refreshed_only_when_old(tmp_path, monkeypatch):
    import os
    import time as _time

    import quantbase.sources as src

    monkeypatch.setattr(src, "RAW", tmp_path)
    monkeypatch.setattr(src, "ciks", lambda: {"AAA": 1, "BBB": 2})
    monkeypatch.setattr(src.time, "sleep", lambda s: None)
    calls = []

    class Reply:
        status_code, ok = 200, True
        def json(self):
            return {"facts": {"us-gaap": {"Revenues": {"new": True}}}}

    monkeypatch.setattr(src.requests, "get", lambda url, **k: calls.append(url) or Reply())
    folder = tmp_path / "sec_revenue"; folder.mkdir()
    (folder / "1.json").write_text('{"Revenues": {"old": true}}')
    (folder / "2.json").write_text('{"Revenues": {"old": true}}')
    month_ago = _time.time() - 40 * 86400
    os.utime(folder / "1.json", (month_ago, month_ago))  # AAA's file is 40 days old, BBB's is fresh

    assert src.sec_revenue_facts(["AAA", "BBB"])["AAA"] == {"Revenues": {"old": True}} and not calls
    got = src.sec_revenue_facts(["AAA", "BBB"], max_age_days=25)
    assert got["AAA"] == {"Revenues": {"new": True}} and got["BBB"] == {"Revenues": {"old": True}}
    assert len(calls) == 1
