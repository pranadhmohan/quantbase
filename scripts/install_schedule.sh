#!/bin/bash
# Run scripts/monthly_update.sh on this Mac on the 3rd of every month at 9:00.
#
#   scripts/install_schedule.sh            turn the schedule on
#   scripts/install_schedule.sh --remove   turn it off
#
# If the Mac is asleep at that time, it runs when the Mac wakes. If it's shut down, that month is
# skipped until you run scripts/monthly_update.sh yourself.
set -euo pipefail
LABEL=com.quantbase.monthly-update
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DIR="$(cd "$(dirname "$0")/.." && pwd)"

if [ "${1:-}" = "--remove" ]; then
  launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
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
cat > "$PLIST" <<PLISTEOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>/bin/bash</string><string>$DIR/scripts/monthly_update.sh</string></array>
  <key>StartCalendarInterval</key><dict><key>Day</key><integer>3</integer><key>Hour</key><integer>9</integer><key>Minute</key><integer>0</integer></dict>
  <key>StandardOutPath</key><string>$DIR/data/logs/launchd.log</string>
  <key>StandardErrorPath</key><string>$DIR/data/logs/launchd.log</string>
</dict></plist>
PLISTEOF
launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "monthly update turned on: the 3rd of each month at 9:00. Logs: $DIR/data/logs/"
echo "Run it now with:  launchctl kickstart gui/$(id -u)/$LABEL"
