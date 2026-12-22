"""python -m quantbase build    rebuild everything from the free bulk files
python -m quantbase update   add newer reports from Yahoo through yfinance
python -m quantbase revenue  match each report to revenue growth from SEC filings
python -m quantbase departed measure companies that left the S&P 500, kept apart (data/departed.db)
python -m quantbase export   re-run the analysis and rewrite the site's data
python -m quantbase serve    open the site at http://localhost:8000 (--port to change)
"""
import argparse
import functools
import http.server
from datetime import date

from . import sources
from .build import build
from .db import open_db
from .export import export


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", choices=["build", "update", "revenue", "departed", "export", "serve"])
    p.add_argument("--start", default=None)
    p.add_argument("--end", default=None)
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--refresh-days", type=float, default=None,
                   help="revenue: re-download SEC files older than this many days")
    a = p.parse_args()
    if a.command == "serve":
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory="site")
        print(f"http://localhost:{a.port}")
        http.server.ThreadingHTTPServer(("127.0.0.1", a.port), handler).serve_forever()
    engine, counts = open_db(), None
    if a.command == "build":
        from .departed import renames

        moved = renames()  # history under an old ticker counts for the new one (BK -> BNY)
        counts = build(engine, sources.Renamed(sources.PublicFiles(), moved), sources.companies(),
                       sources.relabel_sec(sources.sec_dates(), moved), a.start or "2016-01-01", a.end or "2025-12-31")
    elif a.command == "update":
        counts = build(engine, sources.YahooLive(), sources.companies(), None,
                       a.start or "2026-01-01", a.end or date.today().isoformat())
    elif a.command == "revenue":
        from .revenue import build_revenue

        tickers = [t for (t,) in engine.connect().exec_driver_sql("select distinct ticker from events")]
        counts = build_revenue(engine, sources.sec_revenue_facts(tickers, a.refresh_days))
    elif a.command == "departed":
        from .departed import DB_PATH, build_departed

        counts = build_departed(open_db(DB_PATH))
    if counts and a.command in ("build", "update"):
        counts["from"] = a.start or ("2016-01-01" if a.command == "build" else "2026-01-01")
    if counts:
        print(counts)
    r = export(engine, counts, kind=a.command)
    print(f"site data written: {r['events']:,} reports, {r['companies']} companies")


if __name__ == "__main__":
    main()
