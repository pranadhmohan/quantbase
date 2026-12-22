#!/bin/bash
# Monthly data update: add new earnings reports, re-check everything, publish only if the tests pass.
#
#   scripts/monthly_update.sh           run it, then commit and push site/data/ (GitHub republishes the site)
#   DRY_RUN=1 scripts/monthly_update.sh run it without touching git
#
# Raw data and the database stay on this computer in data/. Only site/data/ is committed.
# Put QUANTBASE_SEC_USER_AGENT="Your Name you@example.com" in a file named .env here (git ignores it);
# the SEC asks automated scripts for a contact.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p data/logs
LOG="data/logs/update-$(date +%Y-%m).log"
exec > >(tee -a "$LOG") 2>&1
echo "=== QuantBase monthly update, $(date) ==="

notify() { osascript -e "display notification \"$1\" with title \"QuantBase\"" >/dev/null 2>&1 || true; }
fail() { echo "FAILED: $1"; notify "Monthly update failed: $1. Log: $LOG"; exit 1; }
trap 'fail "unexpected error on line $LINENO"' ERR

[ -f .env ] && set -a && . ./.env && set +a
[ -n "${QUANTBASE_SEC_USER_AGENT:-}" ] || echo "note: QUANTBASE_SEC_USER_AGENT isn't set; the SEC asks for a contact"
PY=.venv/bin/python

if [ -z "${DRY_RUN:-}" ]; then
  git pull --ff-only --quiet || fail "git pull"
fi

# 1. New reports from Yahoo (yfinance). Reports from recent months are recalculated too,
#    so their 7- and 30-day moves fill in once enough trading days have passed.
$PY -m quantbase update || fail "update"
# 2. Revenue growth for the new reports. SEC files older than 25 days are fetched again,
#    since companies file new quarters.
$PY -m quantbase revenue --refresh-days 25 || fail "revenue"
# 3. The same checks as before publishing: no raw EPS on the site, and every fixed
#    sentence on the site still true. If one fails, nothing is published.
$PY -m pytest -q tests || fail "tests (a sentence on the site may no longer match the data)"

if [ -n "${DRY_RUN:-}" ]; then
  echo "dry run: not committing"; git status --short site/data 2>/dev/null || true; exit 0
fi
git add site/data
if git diff --cached --quiet; then
  echo "no new data this month"; notify "Monthly update: no new reports."; exit 0
fi
git commit --quiet -m "Monthly data update $(date +%Y-%m)" || fail "git commit"
git push --quiet || fail "git push"
echo "published"
notify "Monthly update published. GitHub is rebuilding the site."
