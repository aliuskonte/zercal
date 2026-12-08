#!/bin/bash
set -uo pipefail

LABEL="com.zercal.sync"
MENUBAR_LABEL="com.zercal.menubar"
LOG="$HOME/Library/Logs/Zercal.log"

launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true
launchctl bootout "gui/$UID/$MENUBAR_LABEL" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
rm -f "$HOME/Library/LaunchAgents/$MENUBAR_LABEL.plist"
rm -rf "$HOME/Applications/Zercal.app"
rm -rf "$HOME/Library/Application Support/Zercal"
tccutil reset Calendar com.zercal.app >/dev/null 2>&1 || true

echo "Zercal removed."
if [ -f "$LOG" ]; then
  echo "Log kept: $LOG — delete with: rm \"$LOG\""
fi
exit 0
