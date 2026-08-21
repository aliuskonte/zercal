#!/bin/bash
# CalMirror — установка зеркала календаря Exchange -> iCloud на macOS.
# Запуск:  bash install.sh
# Повторный запуск с другими CALMIRROR_* просто обновляет настройки (сеть не нужна).
set -euo pipefail

trim() { local s="$1"; s="${s#"${s%%[![:space:]]*}"}"; printf '%s' "${s%"${s##*[![:space:]]}"}"; }
lower() { printf '%s' "$1" | tr '[:upper:]' '[:lower:]'; }
fail() { echo "ОШИБКА: $*" >&2; exit 1; }

SRC_CALENDAR="${CALMIRROR_SRC:-Календарь}"
SRC_ACCOUNT="${CALMIRROR_SRC_ACCOUNT:-}"
DST_CALENDAR="${CALMIRROR_DST:-Calendar_Name}"
DST_ACCOUNT="${CALMIRROR_DST_ACCOUNT:-iCloud}"
DAYS_BACK="$(trim "${CALMIRROR_DAYS_BACK:-30}")"
DAYS_AHEAD="$(trim "${CALMIRROR_DAYS_AHEAD:-30}")"
DETAIL="$(lower "$(trim "${CALMIRROR_DETAIL:-full}")")"
ALARMS="$(lower "$(trim "${CALMIRROR_ALARMS:-source}")")"
SKIP_DECLINED="${CALMIRROR_SKIP_DECLINED:-1}"
GUARD_EMPTY="${CALMIRROR_GUARD_EMPTY:-1}"
INTERVAL="$(trim "${CALMIRROR_INTERVAL:-900}")"
REBUILD_APP="${CALMIRROR_REBUILD:-0}"

# Проверяем настройки здесь, чтобы опечатка была видна сразу в терминале,
# а не через 15 минут в логе.
case "$DETAIL" in
  full|light|busy) ;;
  *) fail "CALMIRROR_DETAIL=«${DETAIL}» не поддерживается; допустимо: full, light, busy" ;;
esac
[[ "$DAYS_BACK" =~ ^[0-9]+$ && "$DAYS_AHEAD" =~ ^[0-9]+$ ]] \
  || fail "CALMIRROR_DAYS_BACK и CALMIRROR_DAYS_AHEAD — целые числа не меньше нуля"
[[ "$INTERVAL" =~ ^[0-9]+$ && "$INTERVAL" -ge 60 ]] \
  || fail "CALMIRROR_INTERVAL — целое число секунд, не меньше 60"
[[ "$ALARMS" == source || "$ALARMS" == off || "$ALARMS" =~ ^[0-9]+$ ]] \
  || fail "CALMIRROR_ALARMS=«${ALARMS}» не поддерживается; допустимо: source, off или число минут"
[ "$SRC_CALENDAR" != "$DST_CALENDAR" ] \
  || fail "исходный и целевой календари названы одинаково («${SRC_CALENDAR}»)"

APPSUP="$HOME/Library/Application Support/CalMirror"
VENV="$APPSUP/venv"
PY="$VENV/bin/python3"
APPDIR="$HOME/Applications"
APP="$APPDIR/CalMirror.app"
PLIST="$HOME/Library/LaunchAgents/com.calmirror.sync.plist"
LOG="$HOME/Library/Logs/CalMirror.log"
LABEL="com.calmirror.sync"

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Безопасная подстановка значения в одинарные кавычки shell.
shq() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }

# Python на маке даёт пакет Command Line Tools; без него /usr/bin/python3 —
# заглушка, которая лишь предлагает их установить.
xcode-select -p >/dev/null 2>&1 \
  || fail "нужны Command Line Tools: выполните  xcode-select --install  и запустите установку снова"

echo "==> Каталоги"
mkdir -p "$APPSUP" "$APPDIR" "$HOME/Library/LaunchAgents" "$(dirname "$LOG")"

echo "==> Копирую скрипт"
cp "$HERE/calmirror.py" "$APPSUP/calmirror.py"

# Окружение пересоздаём, только если его нет или оно сломано (например, после
# обновления Command Line Tools); PyObjC ставим, только если он не импортируется.
if ! "$PY" -c 'import sys' >/dev/null 2>&1; then
  echo "==> Создаю окружение Python"
  rm -rf "$VENV"
  /usr/bin/python3 -m venv "$VENV"
fi
if "$PY" -c 'import objc, Foundation, EventKit' >/dev/null 2>&1; then
  echo "==> PyObjC уже установлен"
else
  echo "==> Ставлю PyObjC (нужен интернет)"
  "$PY" -m pip install --quiet "pyobjc-core" "pyobjc-framework-Cocoa" "pyobjc-framework-EventKit"
fi

echo "==> Пишу runner"
{
  echo '#!/bin/bash'
  echo 'export PYTHONIOENCODING=UTF-8'
  echo "export CALMIRROR_SRC=$(shq "$SRC_CALENDAR")"
  echo "export CALMIRROR_SRC_ACCOUNT=$(shq "$SRC_ACCOUNT")"
  echo "export CALMIRROR_DST=$(shq "$DST_CALENDAR")"
  echo "export CALMIRROR_DST_ACCOUNT=$(shq "$DST_ACCOUNT")"
  echo "export CALMIRROR_DAYS_BACK=$(shq "$DAYS_BACK")"
  echo "export CALMIRROR_DAYS_AHEAD=$(shq "$DAYS_AHEAD")"
  echo "export CALMIRROR_DETAIL=$(shq "$DETAIL")"
  echo "export CALMIRROR_ALARMS=$(shq "$ALARMS")"
  echo "export CALMIRROR_SKIP_DECLINED=$(shq "$SKIP_DECLINED")"
  echo "export CALMIRROR_GUARD_EMPTY=$(shq "$GUARD_EMPTY")"
  echo "LOG=$(shq "$LOG")"
  echo '# простая ротация: обрезаем лог больше 2 МБ'
  echo 'if [ -f "$LOG" ] && [ "$(stat -f%z "$LOG")" -gt 2097152 ]; then'
  echo '  tail -n 500 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"'
  echo 'fi'
  echo "exec $(shq "$PY") $(shq "$APPSUP/calmirror.py") >> \"\$LOG\" 2>&1"
} > "$APPSUP/run.sh"
chmod +x "$APPSUP/run.sh"

if [ "$REBUILD_APP" = "1" ] || [ ! -d "$APP" ]; then
  echo "==> Собираю CalMirror.app"
  rm -rf "$APP"
  TMPDIR_SCPT="$(mktemp -d)"
  TMPSCPT="$TMPDIR_SCPT/CalMirror.applescript"
  cat > "$TMPSCPT" <<EOF
on run
	try
		with timeout of 600 seconds
			do shell script quoted form of "$APPSUP/run.sh"
		end timeout
	on error
		-- ошибки уже записаны в лог; молчим, чтобы не блокировать агент диалогом
	end try
end run
EOF
  /usr/bin/osacompile -o "$APP" "$TMPSCPT"
  rm -rf "$TMPDIR_SCPT"

  PLB=/usr/libexec/PlistBuddy
  INFO="$APP/Contents/Info.plist"
  $PLB -c "Add :CFBundleIdentifier string com.calmirror.app" "$INFO" 2>/dev/null || \
    $PLB -c "Set :CFBundleIdentifier com.calmirror.app" "$INFO"
  $PLB -c "Add :CFBundleName string CalMirror" "$INFO" 2>/dev/null || true
  $PLB -c "Add :LSUIElement bool true" "$INFO" 2>/dev/null || true
  $PLB -c "Add :NSCalendarsUsageDescription string Синхронизация рабочего календаря в iCloud" "$INFO" 2>/dev/null || true
  $PLB -c "Add :NSCalendarsFullAccessUsageDescription string Синхронизация рабочего календаря в iCloud" "$INFO" 2>/dev/null || true
  /usr/bin/codesign --force --deep --sign - "$APP" >/dev/null 2>&1 || true
else
  echo "==> CalMirror.app уже собран — не трогаю (иначе слетит разрешение на календари)."
  echo "    Пересобрать принудительно: CALMIRROR_REBUILD=1 bash install.sh"
fi

echo "==> LaunchAgent, интервал ${INTERVAL} c"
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
  echo "ОШИБКА: не удалось загрузить агент автозапуска. Попробуйте вручную:" >&2
  echo "  launchctl bootstrap gui/\$UID \"$PLIST\"" >&2
  exit 1
fi

echo
echo "Готово."
echo "  Источник:  $SRC_CALENDAR (${SRC_ACCOUNT:-любой аккаунт Exchange})"
echo "  Приёмник:  $DST_CALENDAR (аккаунт $DST_ACCOUNT, должен существовать)"
echo "  Окно:      -$DAYS_BACK / +$DAYS_AHEAD дней, детализация: $DETAIL, напоминания: $ALARMS"
echo "  Запуск:    каждые $INTERVAL c"
echo "  Лог:       $LOG"
echo
echo "Первый запуск — если macOS спросит доступ к календарям, нажмите «Разрешить»."
lines_before="$( { wc -l < "$LOG" 2>/dev/null || echo 0; } | tr -d ' ')"
launchctl kickstart -k "gui/$UID/$LABEL" 2>/dev/null || true
# Ждём до 30 с, пока в логе не появится результат первого прогона.
for _ in $(seq 1 30); do
  sleep 1
  lines_now="$( { wc -l < "$LOG" 2>/dev/null || echo 0; } | tr -d ' ')"
  [ "${lines_now:-0}" -gt "${lines_before:-0}" ] && break
done
echo
if [ -s "$LOG" ]; then
  tail -n 20 "$LOG"
else
  echo "(лог пока пуст — подождите минуту и посмотрите $LOG)"
fi
