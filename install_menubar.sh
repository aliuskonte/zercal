#!/bin/bash
# Устанавливает menu bar-приложение поверх уже установленного Zercal
# (см. install.sh). Использует то же Python-окружение, тот же исполняемый
# файл ~/Applications/Zercal.app для запуска синхронизации (чтобы не
# запрашивать у macOS отдельное разрешение на доступ к календарям) и тот
# же лог.
set -euo pipefail

APPSUP="$HOME/Library/Application Support/Zercal"
VENV="$APPSUP/venv"
PY="$VENV/bin/python3"
PLIST="$HOME/Library/LaunchAgents/com.zercal.menubar.plist"
LABEL="com.zercal.menubar"

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

fail() { echo "Ошибка: $1" >&2; exit 1; }

[ -x "$PY" ] || fail "не найдено окружение Zercal ($PY) — сначала выполните install.sh"
[ -f "$HOME/Applications/Zercal.app/Contents/MacOS/applet" ] \
  || fail "не найден ~/Applications/Zercal.app — сначала выполните install.sh"

echo "==> Ставлю rumps (нужен интернет при первом разе)"
"$PY" -c 'import rumps' >/dev/null 2>&1 || "$PY" -m pip install --quiet rumps

echo "==> Копирую menubar.py"
cp "$HERE/menubar.py" "$APPSUP/menubar.py"
if [ -f "$HERE/icon.png" ]; then
  cp "$HERE/icon.png" "$APPSUP/icon.png"
fi

echo "==> LaunchAgent для menu bar"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>Label</key>
	<string>$LABEL</string>
	<key>ProgramArguments</key>
	<array>
		<string>$PY</string>
		<string>$APPSUP/menubar.py</string>
	</array>
	<key>RunAtLoad</key>
	<true/>
	<key>KeepAlive</key>
	<true/>
	<key>LimitLoadToSessionType</key>
	<string>Aqua</string>
	<key>StandardOutPath</key>
	<string>$HOME/Library/Logs/Zercal.menubar.log</string>
	<key>StandardErrorPath</key>
	<string>$HOME/Library/Logs/Zercal.menubar.log</string>
</dict>
</plist>
EOF

UID_N="$(id -u)"
launchctl bootout "gui/$UID_N/$LABEL" >/dev/null 2>&1 || true
launchctl bootstrap "gui/$UID_N" "$PLIST"

echo ""
echo "Готово. Значок Zercal должен появиться в строке меню."
echo "Лог самого приложения (не синхронизации): ~/Library/Logs/Zercal.menubar.log"
echo "Перезапустить вручную: launchctl kickstart -k gui/$UID_N/$LABEL"
echo "Удалить:               launchctl bootout gui/$UID_N/$LABEL && rm '$PLIST'"
