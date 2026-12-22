#!/bin/bash
# Monthly data update: add new earnings reports, re-check everything, publish only if the tests pass.
#
#   scripts/monthly_update.sh             run it, then commit and push site/data/ (GitHub republishes the site)
#   DRY_RUN=1 scripts/monthly_update.sh   run it without touching git; never counts as this month's update
#   FORCE=1 scripts/monthly_update.sh     run even though this month's update already succeeded
#
# scripts/install_schedule.sh tries it at 16:20 on the 3rd to the 10th of each month. A try succeeds
# when the push goes through, or when a full run finds nothing new to publish. Then it writes
# data/state/done-YYYY-MM and the remaining tries that month skip. A failed try, or a day the Mac
# was off, leaves no marker, so the next day tries again.
#
# Raw data and the database stay on this computer in data/. Only site/data/ is committed.
# Put QUANTBASE_SEC_USER_AGENT="Your Name you@example.com" in a file named .env here (git ignores it);
# the SEC asks automated scripts for a contact.
set -euo pipefail
cd "$(dirname "$0")/.."

TODAY="${QUANTBASE_TODAY:-$(date +%Y-%m-%d)}"   # QUANTBASE_TODAY is only for the tests
MONTH="${TODAY:0:7}"; DAY=$((10#${TODAY:8:2}))
FIRST_TRY_DAY=3; LAST_TRY_DAY=10
DONE="data/state/done-$MONTH"
mkdir -p data/logs data/state
LOG="data/logs/update-$MONTH.log"
exec > >(tee -a "$LOG") 2>&1
echo "=== QuantBase monthly update, $(date)${DRY_RUN:+ (dry run)} ==="

notify() {
  if [ -n "${QUANTBASE_NOTIFY_LOG:-}" ]; then echo "$1" >> "$QUANTBASE_NOTIFY_LOG"; return; fi  # tests
  osascript -e "display notification \"$1\" with title \"QuantBase\"" >/dev/null 2>&1 || true
}
fail() {
  trap - ERR
  echo "FAILED: $1"
  if [ -n "${DRY_RUN:-}" ]; then
    notify "Dry run failed: $1. Log: $LOG"
  elif [ "$DAY" -ge "$LAST_TRY_DAY" ]; then
    notify "This month's update was missed. The last try failed: $1. Log: $LOG"
  else
    notify "Monthly update failed: $1. Next try: day $(( DAY < FIRST_TRY_DAY ? FIRST_TRY_DAY : DAY + 1 )) at 16:20. Log: $LOG"
  fi
  exit 1
}
trap 'fail "unexpected error on line $LINENO"' ERR

if [ -z "${DRY_RUN:-}" ] && [ -z "${FORCE:-}" ] && [ -f "$DONE" ]; then
  echo "already done for $MONTH ($(cat "$DONE")), skipping"; exit 0
fi

[ -f .env ] && set -a && . ./.env && set +a
[ -n "${QUANTBASE_SEC_USER_AGENT:-}" ] || echo "note: QUANTBASE_SEC_USER_AGENT isn't set; the SEC asks for a contact"
PY=.venv/bin/python

if [ -z "${DRY_RUN:-}" ]; then
  # site/data/ is rebuilt below, so leftovers from a dry run or a failed try are dropped rather than
  # left to block the pull. A commit from a try whose push failed is kept: --rebase puts it on top
  # of anything new on GitHub, and it's pushed below.
  git checkout HEAD -- site/data || fail "resetting site/data"
  git pull --rebase --autostash --quiet || fail "git pull"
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
  echo "dry run: not committing, and not counted as this month's update"
  git status --short site/data 2>/dev/null || true; exit 0
fi

git add site/data
if ! git diff --cached --quiet; then
  git commit --quiet -m "Monthly data update $MONTH" || fail "git commit"
fi
ahead=$(git rev-list --count '@{u}..HEAD') || fail "comparing with GitHub"
if [ "$ahead" -gt 0 ]; then
  git push --quiet || fail "git push"
  date "+%Y-%m-%d %H:%M published" > "$DONE"
  echo "published"
  notify "Monthly update published. GitHub is rebuilding the site."
else
  date "+%Y-%m-%d %H:%M nothing new" > "$DONE"
  echo "no new data this month"
  notify "Monthly update done: no new reports this month."
fi
