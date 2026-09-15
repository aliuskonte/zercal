#!/bin/bash
# Полное удаление Zercal. Скопированные события в календаре «Calendar_Name» остаются —
# при желании удалите сам календарь в приложении «Календарь».
set -uo pipefail

LABEL="com.zercal.sync"
MENUBAR_LABEL="com.zercal.menubar"
LOG="$HOME/Library/Logs/Zercal.log"

launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true
launchctl bootout "gui/$UID/$MENUBAR_LABEL" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LABEL.plist"
rm -f "$HOME/Library/LaunchAgents/$MENUBAR_LABEL.plist"
# Если приложение переименовали после установки — поменять имя и здесь.
rm -rf "$HOME/Applications/Zercal.app"
rm -rf "$HOME/Library/Application Support/Zercal"
# Сбрасываем выданное разрешение на календари, чтобы оно не висело в настройках.
tccutil reset Calendar com.zercal.app >/dev/null 2>&1 || true

echo "Zercal удалён."
if [ -f "$LOG" ]; then
  echo "Лог оставлен: $LOG — удалить: rm \"$LOG\""
fi
exit 0
