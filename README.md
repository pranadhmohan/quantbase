# QuantBase

What S&P 500 stocks did after their earnings reports, from 2016 on. The site states the current counts.

The website has three pages:

- **Company lookup**: every report for one company, and the stock's move after it
- **Big patterns**: what's true across all of them
- **How it works**: the method, the checks and the limits

## Run it

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m quantbase serve      # open http://localhost:8000
```

The site works right away, because its data files are included. To rebuild from raw data (downloads about 250 MB once):

```bash
python -m quantbase build
python -m pytest
```

`python -m quantbase revenue` matches each report to its quarter's revenue growth from SEC filings (actual revenue, not estimates). `python -m quantbase departed` measures companies that left the S&P 500 while they were members, in a separate database (`data/departed.db`), so the site can compare results with and without them. Both ask the SEC for data: set `QUANTBASE_SEC_USER_AGENT` to your name and email first, as the SEC asks.

`python -m quantbase update` adds reports from 2026 onward through yfinance. Run `build` first, and run the tests afterward. Check a few new reports by hand against another source after each run.

## How it fits together

| File | Job |
|---|---|
| `quantbase/sources.py` | Gets companies, earnings, prices and SEC dates |
| `quantbase/reactions.py` | The math: starting price, moves, beat or miss |
| `quantbase/build.py`, `db.py` | Raw data into a SQLite database |
| `quantbase/revenue.py` | Quarterly revenue growth from SEC filings |
| `quantbase/departed.py` | Companies that left the S&P 500, measured apart |
| `quantbase/analysis.py` | The five questions, with ranges and sample sizes |
| `quantbase/export.py` | Database into the two files the site reads |
| `site/` | The website: plain HTML, CSS and JavaScript |

## The rule that matters most

Moves are measured from the **last close before the news**. The first version measured from the next open, which skipped about two thirds of the average big move.

## Before you make it public

The estimates and nearly all prices originally come from Yahoo Finance, whose terms bar redistributing its data. So the site publishes only results worked out here: `site/data/companies.json` holds, for each report, the date, the timing, the computed moves and beat/missed/matched, and never the EPS estimate, the actual EPS or the surprise %. A test fails if those come back. Companies that left the index appear only as group averages, and some of their prices come from Tiingo, which needs a licence for redistribution. Names and sectors come from Wikipedia's "List of S&P 500 companies" under CC BY-SA 4.0. The fonts (Inter, Space Grotesk, SIL Open Font License) are served from `site/fonts/`, so visitors' browsers don't contact Google. This is a summary of the sources' terms, not legal advice.

Not investment advice.

## Publishing

Only `site/` is published. `.github/workflows/pages.yml` runs the tests on every push to `main` and, if they pass, publishes `site/` to GitHub Pages. The tests include the check that `site/data/companies.json` holds no EPS estimates or actuals. Everything under `data/` (raw downloads, `quantbase.db`, `departed.db`, backups, the SEC cache) is kept out of the repository by `.gitignore`. To update the site by hand, run `python -m quantbase update`, then `python -m quantbase revenue --refresh-days 25`, check that the tests pass, and commit the changed `site/data/` files.

### Monthly update

`scripts/monthly_update.sh` does that in one go: it adds new reports from Yahoo (recent reports get their 7- and 30-day moves filled in), refreshes SEC revenue files older than 25 days, runs the tests, and commits and pushes only `site/data/` if they pass. If a test fails, for example because new data makes a sentence on the site untrue, nothing is published and macOS shows a notification. Logs go to `data/logs/`. `DRY_RUN=1 scripts/monthly_update.sh` runs it without touching git, and never counts as that month's update. Before a real run pulls, it resets `site/data/` to the last commit, so files changed by a dry run or a failed try don't get in the way; the run rebuilds them anyway. If a try commits but the push fails, the next try pushes that commit.

`scripts/install_schedule.sh` runs it on this Mac at 16:20 local time on the 3rd of every month (`--remove` turns it off). If that month's update hasn't succeeded, because the Mac was off or the update failed, it tries again at 16:20 each day through the 10th. A try succeeds when the push goes through, or when a full run finds nothing new to publish; then it writes `data/state/done-YYYY-MM` and the remaining tries that month skip (`FORCE=1` runs it anyway). macOS notifies you when it succeeds and when a try fails, and if the try on the 10th fails, that the month's update was missed. If the Mac is asleep at 16:20, that day's try runs when it wakes. macOS blocks scheduled jobs from reading Downloads, Desktop and Documents, so keep the project somewhere else, such as `~/quantbase`. Put `QUANTBASE_SEC_USER_AGENT="Your Name you@example.com"` in a `.env` file in the project folder; git ignores it.

The monthly update doesn't follow changes to the index: the company list is the S&P 500 as of the first build (`data/raw/companies.csv`). A company that later leaves stays on the site, and one that joins isn't added. To refresh the list, rebuild from scratch: move `data/quantbase.db` and `data/raw/companies.csv` aside, then run `build`, `update`, `revenue`, `departed` and the tests.

## Licence

- **Code** (the `quantbase/` package, `tests/`, and the site's HTML, CSS and JavaScript): MIT licence, copyright 2026 Pranadh Mohan. See `LICENSE`.
- **Company names and sectors** in `site/data/companies.json` come from Wikipedia's [List of S&P 500 companies](https://en.wikipedia.org/wiki/List_of_S%26P_500_companies), through [datasets/s-and-p-500-companies](https://github.com/datasets/s-and-p-500-companies), and are shared under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). If you reuse them, credit Wikipedia and share your version under the same licence.
- **Fonts** in `site/fonts/` (Inter, Space Grotesk) are under the SIL Open Font License; the licence texts are alongside them.
- The MIT licence doesn't cover data from other sources. The figures in `site/data/` were worked out from prices and earnings estimates that originally come from Yahoo Finance (and, for some companies that left the index, Tiingo), and from SEC EDGAR filings. Those sources' own terms still apply.
