#!/bin/bash
# Полное удаление CalMirror. Скопированные события в календаре «Calendar_Name» остаются —
# при желании удалите сам календарь в приложении «Календарь».
set -uo pipefail

LABEL="com.calmirror.sync"
launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/com.calmirror.sync.plist"
rm -rf "$HOME/Applications/CalMirror.app"
rm -rf "$HOME/Library/Application Support/CalMirror"
echo "CalMirror удалён. Лог остался: $HOME/Library/Logs/CalMirror.log"
