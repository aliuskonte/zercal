#!/bin/bash
set -euo pipefail

APPSUP="$HOME/Library/Application Support/Zercal"
VENV="$APPSUP/venv"
PY="$VENV/bin/python3"
PLIST="$HOME/Library/LaunchAgents/com.zercal.menubar.plist"
LABEL="com.zercal.menubar"

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

fail() { echo "ERROR: $1" >&2; exit 1; }

[ -x "$PY" ] || fail "Zercal environment not found ($PY) — run install.sh first"
[ -f "$HOME/Applications/Zercal.app/Contents/MacOS/applet" ] \
  || fail "~/Applications/Zercal.app not found — run install.sh first"

echo "==> Installing rumps (internet required on first run)"
"$PY" -c 'import rumps' >/dev/null 2>&1 || "$PY" -m pip install --quiet rumps

echo "==> Copying menubar.py"
cp "$HERE/menubar.py" "$APPSUP/menubar.py"
if [ -f "$HERE/icon.png" ]; then
  cp "$HERE/icon.png" "$APPSUP/icon.png"
fi

echo "==> Configuring LaunchAgent for menu bar"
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
echo "Done. The Zercal icon should now appear in the menu bar."
echo "Menu bar app log (not sync log): ~/Library/Logs/Zercal.menubar.log"
echo "Restart manually: launchctl kickstart -k gui/$UID_N/$LABEL"
echo "Remove:           launchctl bootout gui/$UID_N/$LABEL && rm '$PLIST'"
