#!/bin/bash
# Полное удаление CalMirror. Скопированные события в календаре «Calendar_Name» остаются —
# при желании удалите сам календарь в приложении «Календарь».
set -uo pipefail

LABEL="com.calmirror.sync"
LOG="$HOME/Library/Logs/CalMirror.log"

launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
rm -rf "$HOME/Applications/CalMirror.app"
rm -rf "$HOME/Library/Application Support/CalMirror"
# Сбрасываем выданное разрешение на календари, чтобы оно не висело в настройках.
tccutil reset Calendars com.calmirror.app >/dev/null 2>&1 || true

echo "CalMirror удалён."
if [ -f "$LOG" ]; then
  echo "Лог оставлен: $LOG — удалить: rm \"$LOG\""
fi
exit 0
