#!/bin/bash
# Run scripts/monthly_update.sh on this Mac at 16:20 (local time) on the 3rd of every month. If that
# month's update hasn't succeeded yet, try again at 16:20 on the 4th, then the 5th, through the 10th.
# Once one succeeds, the update writes data/state/done-YYYY-MM and the remaining tries that month skip.
#
#   scripts/install_schedule.sh            turn the schedule on (replaces any earlier schedule)
#   scripts/install_schedule.sh --remove   turn it off
#
# If the Mac is asleep at 16:20, that day's try runs when it wakes. If it's shut down, that day is
# skipped and the next day tries again.
set -euo pipefail
LABEL=com.quantbase.monthly-update
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DIR="$(cd "$(dirname "$0")/.." && pwd)"

if [ "${1:-}" = "--remove" ]; then
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"; echo "monthly update turned off"; exit 0
fi

case "$DIR" in
  "$HOME/Downloads"*|"$HOME/Desktop"*|"$HOME/Documents"*)
    echo "This project is in $DIR."
    echo "macOS blocks scheduled jobs from reading Downloads, Desktop and Documents, so the update would fail."
    echo "Move the project first, for example:  mv \"$DIR\" ~/quantbase  then run this again from there."
    exit 1;;
esac

mkdir -p "$HOME/Library/LaunchAgents" "$DIR/data/logs"
TRIES=""
for day in 3 4 5 6 7 8 9 10; do
  TRIES+="    <dict><key>Day</key><integer>$day</integer><key>Hour</key><integer>16</integer><key>Minute</key><integer>20</integer></dict>
"
done
cat > "$PLIST" <<PLISTEOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>$DIR/scripts/monthly_update.sh</string></array>
  <key>StartCalendarInterval</key><array>
$TRIES  </array>
  <key>StandardOutPath</key><string>$DIR/data/logs/launchd.log</string>
  <key>StandardErrorPath</key><string>$DIR/data/logs/launchd.log</string>
</dict></plist>
PLISTEOF
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "monthly update turned on: 16:20 on the 3rd of each month, retrying daily through the 10th until one succeeds. Logs: $DIR/data/logs/"
echo "Run it now with:  launchctl kickstart gui/$(id -u)/$LABEL"
