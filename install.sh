#!/bin/bash
set -euo pipefail

trim() { local s="$1"; s="${s#"${s%%[![:space:]]*}"}"; printf '%s' "${s%"${s##*[![:space:]]}"}"; }
lower() { printf '%s' "$1" | tr '[:upper:]' '[:lower:]'; }
fail() { echo "ERROR: $*" >&2; exit 1; }

SRC_CALENDAR="${ZERCAL_SRC:-Календарь}"
SRC_ACCOUNT="${ZERCAL_SRC_ACCOUNT:-}"
DST_CALENDAR="${ZERCAL_DST:-Calendar_Name}"
DST_ACCOUNT="${ZERCAL_DST_ACCOUNT:-iCloud}"
DAYS_BACK="$(trim "${ZERCAL_DAYS_BACK:-30}")"
DAYS_AHEAD="$(trim "${ZERCAL_DAYS_AHEAD:-30}")"
DETAIL="$(lower "$(trim "${ZERCAL_DETAIL:-full}")")"
ALARMS="$(lower "$(trim "${ZERCAL_ALARMS:-source}")")"
SKIP_DECLINED="${ZERCAL_SKIP_DECLINED:-1}"
GUARD_EMPTY="${ZERCAL_GUARD_EMPTY:-1}"
INTERVAL="$(trim "${ZERCAL_INTERVAL:-900}")"
REBUILD_APP="${ZERCAL_REBUILD:-0}"

case "$DETAIL" in
  full|light|busy) ;;
  *) fail "ZERCAL_DETAIL=\"${DETAIL}\" is not supported; valid values: full, light, busy" ;;
esac
[[ "$DAYS_BACK" =~ ^[0-9]+$ && "$DAYS_AHEAD" =~ ^[0-9]+$ ]] \
  || fail "ZERCAL_DAYS_BACK and ZERCAL_DAYS_AHEAD must be non-negative integers"
[[ "$INTERVAL" =~ ^[0-9]+$ && "$INTERVAL" -ge 60 ]] \
  || fail "ZERCAL_INTERVAL must be an integer number of seconds (at least 60)"
[[ "$ALARMS" == source || "$ALARMS" == off || "$ALARMS" =~ ^[0-9]+$ ]] \
  || fail "ZERCAL_ALARMS=\"${ALARMS}\" is not supported; valid values: source, off, or minutes"
[ "$SRC_CALENDAR" != "$DST_CALENDAR" ] \
  || fail "source and destination calendars have the same name (\"${SRC_CALENDAR}\")"

APPSUP="$HOME/Library/Application Support/Zercal"
VENV="$APPSUP/venv"
PY="$VENV/bin/python3"
APPDIR="$HOME/Applications"
APP="$APPDIR/Zercal.app"
PLIST="$HOME/Library/LaunchAgents/com.zercal.sync.plist"
LOG="$HOME/Library/Logs/Zercal.log"
LABEL="com.zercal.sync"

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

shq() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }

xcode-select -p >/dev/null 2>&1 \
  || fail "Command Line Tools required: run  xcode-select --install  and retry"

echo "==> Creating directories"
mkdir -p "$APPSUP" "$APPDIR" "$HOME/Library/LaunchAgents" "$(dirname "$LOG")"

echo "==> Copying script"
cp "$HERE/zercal.py" "$APPSUP/zercal.py"

if ! "$PY" -c 'import sys' >/dev/null 2>&1; then
  echo "==> Creating Python virtual environment"
  rm -rf "$VENV"
  /usr/bin/python3 -m venv "$VENV"
fi
if "$PY" -c 'import objc, Foundation, EventKit' >/dev/null 2>&1; then
  echo "==> PyObjC already installed"
else
  echo "==> Installing PyObjC (internet required)"
  "$PY" -m pip install --quiet "pyobjc-core" "pyobjc-framework-Cocoa" "pyobjc-framework-EventKit"
fi

echo "==> Writing runner"
{
  echo '#!/bin/bash'
  echo 'export PYTHONIOENCODING=UTF-8'
  echo "export ZERCAL_SRC=$(shq "$SRC_CALENDAR")"
  echo "export ZERCAL_SRC_ACCOUNT=$(shq "$SRC_ACCOUNT")"
  echo "export ZERCAL_DST=$(shq "$DST_CALENDAR")"
  echo "export ZERCAL_DST_ACCOUNT=$(shq "$DST_ACCOUNT")"
  echo "export ZERCAL_DAYS_BACK=$(shq "$DAYS_BACK")"
  echo "export ZERCAL_DAYS_AHEAD=$(shq "$DAYS_AHEAD")"
  echo "export ZERCAL_DETAIL=$(shq "$DETAIL")"
  echo "export ZERCAL_ALARMS=$(shq "$ALARMS")"
  echo "export ZERCAL_SKIP_DECLINED=$(shq "$SKIP_DECLINED")"
  echo "export ZERCAL_GUARD_EMPTY=$(shq "$GUARD_EMPTY")"
  echo "LOG=$(shq "$LOG")"
  echo 'if [ -f "$LOG" ] && [ "$(stat -f%z "$LOG")" -gt 2097152 ]; then'
  echo '  tail -n 500 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"'
  echo 'fi'
  echo "exec $(shq "$PY") $(shq "$APPSUP/zercal.py") >> \"\$LOG\" 2>&1"
} > "$APPSUP/run.sh"
chmod +x "$APPSUP/run.sh"

if [ "$REBUILD_APP" = "1" ] || [ ! -d "$APP" ]; then
  echo "==> Building Zercal.app"
  rm -rf "$APP"
  TMPDIR_SCPT="$(mktemp -d)"
  TMPSCPT="$TMPDIR_SCPT/Zercal.applescript"
  cat > "$TMPSCPT" <<EOF
on run
	try
		with timeout of 600 seconds
			do shell script quoted form of "$APPSUP/run.sh"
		end timeout
	on error
	end try
end run
EOF
  /usr/bin/osacompile -o "$APP" "$TMPSCPT"
  rm -rf "$TMPDIR_SCPT"

  PLB=/usr/libexec/PlistBuddy
  INFO="$APP/Contents/Info.plist"
  $PLB -c "Add :CFBundleIdentifier string com.zercal.app" "$INFO" 2>/dev/null || \
    $PLB -c "Set :CFBundleIdentifier com.zercal.app" "$INFO"
  $PLB -c "Add :CFBundleName string Zercal" "$INFO" 2>/dev/null || true
  $PLB -c "Add :LSUIElement bool true" "$INFO" 2>/dev/null || true
  $PLB -c "Add :NSCalendarsUsageDescription string Sync work calendar to iCloud" "$INFO" 2>/dev/null || true
  $PLB -c "Add :NSCalendarsFullAccessUsageDescription string Sync work calendar to iCloud" "$INFO" 2>/dev/null || true
  /usr/bin/codesign --force --deep --sign - "$APP" >/dev/null 2>&1 || true
else
  echo "==> Zercal.app already built — keeping it intact (rebuilding resets Calendar permissions)."
  echo "    Force rebuild: ZERCAL_REBUILD=1 bash install.sh"
fi

echo "==> Configuring LaunchAgent, interval ${INTERVAL}s"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>Label</key>
	<string>$LABEL</string>
	<key>ProgramArguments</key>
	<array>
		<string>$APP/Contents/MacOS/applet</string>
	</array>
	<key>StartInterval</key>
	<integer>$INTERVAL</integer>
	<key>RunAtLoad</key>
	<true/>
	<key>ProcessType</key>
	<string>Background</string>
</dict>
</plist>
EOF

launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true
loaded=0
for attempt in 1 2 3; do
  if launchctl bootstrap "gui/$UID" "$PLIST" 2>/dev/null; then
    loaded=1
    break
  fi
  sleep 2
done
if [ "$loaded" != 1 ]; then
  echo "ERROR: failed to load LaunchAgent. Try manually:" >&2
  echo "  launchctl bootstrap gui/\$UID \"$PLIST\"" >&2
  exit 1
fi

echo
echo "Done."
echo "  Source:      $SRC_CALENDAR (${SRC_ACCOUNT:-any Exchange account})"
echo "  Destination: $DST_CALENDAR (account $DST_ACCOUNT, must exist)"
echo "  Window:      -$DAYS_BACK / +$DAYS_AHEAD days, detail: $DETAIL, alarms: $ALARMS"
echo "  Schedule:    every ${INTERVAL}s"
echo "  Log:         $LOG"
echo
echo "First run — if macOS asks for Calendar access, click Allow."
lines_before="$( { wc -l < "$LOG" 2>/dev/null || echo 0; } | tr -d ' ')"
launchctl kickstart -k "gui/$UID/$LABEL" 2>/dev/null || true
for _ in $(seq 1 30); do
  sleep 1
  lines_now="$( { wc -l < "$LOG" 2>/dev/null || echo 0; } | tr -d ' ')"
  [ "${lines_now:-0}" -gt "${lines_before:-0}" ] && break
done
echo
if [ -s "$LOG" ]; then
  tail -n 20 "$LOG"
else
  echo "(log is empty so far — wait a minute and check $LOG)"
fi
