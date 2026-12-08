#!/usr/bin/env python3
"""Menu bar приложение для Zercal: статус последней синхронизации,
кнопка принудительного запуска, смена интервала автозапуска и переключение
языка интерфейса (Русский / English).

Не трогает логику самой синхронизации — только показывает статус
(читает ~/Library/Logs/Zercal.log) и запускает тот же исполняемый
файл, что и launchd (~/Applications/Zercal.app/.../applet), чтобы
не создавать новый процесс, для которого macOS попросит отдельное
разрешение на доступ к календарям.
"""
import os
import re
import subprocess
import threading
from pathlib import Path

import rumps
from AppKit import (
    NSApplication,
    NSApplicationActivationPolicyAccessory,
    NSAttributedString,
    NSBitmapImageRep,
    NSFont,
    NSFontAttributeName,
    NSImage,
    NSLineBreakByWordWrapping,
    NSMutableParagraphStyle,
    NSParagraphStyleAttributeName,
)
from Foundation import NSLocale, NSMakeSize


def set_multiline_title(menu_item, text: str):
    """Обычный menu_item.title у NSMenuItem не переносит строки даже с
    embedded '\\n' — переносы просто пропадают. Нужен attributedTitle
    с явным paragraph style."""
    style = NSMutableParagraphStyle.alloc().init()
    style.setLineBreakMode_(NSLineBreakByWordWrapping)
    attrs = {
        NSFontAttributeName: NSFont.menuFontOfSize_(0),
        NSParagraphStyleAttributeName: style,
    }
    attr_string = NSAttributedString.alloc().initWithString_attributes_(text, attrs)
    menu_item._menuitem.setAttributedTitle_(attr_string)


NSPNGFileType = 4  # AppKit.NSBitmapImageFileType.PNG — стабильное значение


def emoji_icon(emoji: str, size: int = 128) -> NSImage:
    """Рисует эмодзи в NSImage — чтобы у незабандленного скрипта была
    приличная цветная иконка приложения в диалогах и алертах."""
    image = NSImage.alloc().initWithSize_(NSMakeSize(size, size))
    image.lockFocus()
    font = NSFont.systemFontOfSize_(size * 0.8)
    attrs = {NSFontAttributeName: font}
    attr_string = NSAttributedString.alloc().initWithString_attributes_(emoji, attrs)
    text_size = attr_string.size()
    x = (size - text_size.width) / 2
    y = (size - text_size.height) / 2
    attr_string.drawAtPoint_((x, y))
    image.unlockFocus()
    return image


def prepare_custom_dialog_icon(src: Path, dst: Path, size: int = 256) -> bool:
    """Готовит иконку для диалогов из пользовательского PNG (тот же
    рисунок, что стоит на самом .app в Finder) — через sips, проще, чем
    гонять через NSImage, и не тянет за собой лишние зависимости."""
    if not src.exists():
        return False
    try:
        subprocess.run(
            ["sips", "-z", str(size), str(size), str(src), "--out", str(dst)],
            check=True, capture_output=True, text=True,
        )
    except Exception:
        return False
    return dst.exists()


def write_emoji_png(emoji: str, path: Path, size: int = 128) -> bool:
    """Сохраняет emoji_icon() в PNG на диск — чтобы явно подставлять
    иконку в диалоги rumps.Window/rumps.alert (icon_path нужен путь к
    файлу, а не готовый NSImage). Запасной вариант, если пользовательской
    иконки нет."""
    image = emoji_icon(emoji, size)
    rep = NSBitmapImageRep.imageRepWithData_(image.TIFFRepresentation())
    png_data = rep.representationUsingType_properties_(NSPNGFileType, {})
    if png_data is None:
        return False
    return bool(png_data.writeToFile_atomically_(str(path), True))


def sf_symbol_png(symbol_name: str, path: Path, size: int = 18) -> bool:
    """Сохраняет системный символ (SF Symbols) в PNG на диск — для
    иконки в строке меню в том же чёрно-белом контурном стиле, что и
    у соседних системных значков (rumps грузит иконку строки меню
    только из файла).

    Рисует через lockFocus/unlockFocus (как emoji_icon), а не через
    TIFFRepresentation() напрямую — у векторного представления symbol-иконки
    TIFFRepresentation() игнорирует последующий setSize_ и отдаёт код
    в исходном мелком размере, отсюда размытие на Retina."""
    symbol = NSImage.imageWithSystemSymbolName_accessibilityDescription_(symbol_name, None)
    if symbol is None:
        return False
    image = NSImage.alloc().initWithSize_(NSMakeSize(size, size))
    image.lockFocus()
    symbol.drawInRect_(((0, 0), (size, size)))
    image.unlockFocus()
    rep = NSBitmapImageRep.imageRepWithData_(image.TIFFRepresentation())
    png_data = rep.representationUsingType_properties_(NSPNGFileType, {})
    if png_data is None:
        return False
    return bool(png_data.writeToFile_atomically_(str(path), True))


APPSUP = Path.home() / "Library/Application Support/Zercal"
LOG = Path.home() / "Library/Logs/Zercal.log"
LANG_FILE = APPSUP / "lang.txt"
SYNC_PLIST = Path.home() / "Library/LaunchAgents/com.zercal.sync.plist"
SYNC_PLIST_DISABLED = APPSUP / "com.zercal.sync.plist.disabled"
SYNC_BIN = Path.home() / "Applications/Zercal.app/Contents/MacOS/applet"
SYNC_LABEL = "com.zercal.sync"
PLISTBUDDY = "/usr/libexec/PlistBuddy"
DIALOG_ICON = APPSUP / "dialog_icon.png"
CUSTOM_ICON_SRC = APPSUP / "icon.png"

SUPPORTED_LANGS = ("ru", "en")

STRINGS = {
    "ru": {
        "status_loading": "Загрузка статуса…",
        "interval_fmt": "Интервал: {mins} мин",
        "interval_unknown": "Интервал: неизвестен",
        "sync_now": "Синхронизировать",
        "syncing": "Синхронизация…",
        "change_interval": "Изменить интервал…",
        "autostart": "Автозапуск",
        "language": "Язык",
        "logs": "Логи",
        "quit": "Выход",
        "log_missing": "лог ещё не создан",
        "log_read_error": "не удалось прочитать лог: {err}",
        "log_empty": "лог пуст",
        "done_prefix": "готово: ",
        "done_no_changes": "изменений нет",
        "launch_error": "Ошибка запуска",
        "sync_completed": "Синхронизация завершена",
        "interval_prompt": "Интервал синхронизации, в минутах:",
        "save": "Сохранить",
        "cancel": "Отмена",
        "interval_invalid": "Введите целое число минут, не меньше 1",
        "interval_change_failed": "Не удалось изменить интервал: {err}",
        "autostart_change_failed": "Не удалось изменить автозапуск: {err}",
        "autostart_on_title": "Автозапуск включён",
        "autostart_off_title": "Автозапуск выключен",
        "autostart_on_body": "Синхронизация будет запускаться при входе в систему",
        "autostart_off_body": "Синхронизация не будет запускаться сама — только вручную",
        "plist_missing_both": "не найден ни рабочий, ни отложенный plist задания",
        "plist_missing": "не найден plist задания синхронизации",
    },
    "en": {
        "status_loading": "Loading status…",
        "interval_fmt": "Interval: {mins} min",
        "interval_unknown": "Interval: unknown",
        "sync_now": "Sync Now",
        "syncing": "Syncing…",
        "change_interval": "Change Interval…",
        "autostart": "Autostart",
        "language": "Language",
        "logs": "Logs",
        "quit": "Quit",
        "log_missing": "log not created yet",
        "log_read_error": "failed to read log: {err}",
        "log_empty": "log is empty",
        "done_prefix": "done: ",
        "done_no_changes": "no changes",
        "launch_error": "Launch error",
        "sync_completed": "Sync completed",
        "interval_prompt": "Sync interval, in minutes:",
        "save": "Save",
        "cancel": "Cancel",
        "interval_invalid": "Enter a whole number of minutes, at least 1",
        "interval_change_failed": "Failed to change interval: {err}",
        "autostart_change_failed": "Failed to change autostart: {err}",
        "autostart_on_title": "Autostart enabled",
        "autostart_off_title": "Autostart disabled",
        "autostart_on_body": "Sync will run automatically on schedule",
        "autostart_off_body": "Automatic sync is off — manual runs only",
        "plist_missing_both": "neither active nor disabled sync plist was found",
        "plist_missing": "sync job plist was not found",
    },
}

LOG_LINE_RE = re.compile(r"^\[(?P<ts>[^\]]+)\]\s+(?P<rest>.*)$")

# Формат строки жёстко зашит в zercal.py (см. "готово: создано %d, ...").
DONE_LINE_RE = re.compile(
    r"^готово: создано (\d+), обновлено (\d+), без изменений (\d+), удалено (\d+), "
    r"отклонённых пропущено (\d+), ошибок (\d+)$"
)
DONE_LABELS_BY_LANG = {
    "ru": ["создано", "обновлено", "без изменений", "удалено", "отклонённых пропущено", "ошибок"],
    "en": ["created", "updated", "unchanged", "removed", "declined skipped", "errors"],
}
DONE_LABELS = DONE_LABELS_BY_LANG["ru"]

_LOG_EN_RULES = (
    (
        re.compile(r"^пропуск: источник пуст.*$"),
        lambda _m: "skipped: source is empty while copies exist — likely no VPN. Nothing changed.",
    ),
    (
        re.compile(r"^пропуск: исходный календарь «(.+?)».*$"),
        lambda m: f"skipped: source calendar “{m.group(1)}” is unavailable — likely no VPN",
    ),
    (
        re.compile(r"^пропуск:\s*(.*)$"),
        lambda m: f"skipped: {m.group(1)}",
    ),
    (
        re.compile(r"^ОШИБКА: нет доступа к календарям\..*$"),
        lambda _m: "ERROR: no access to Calendars (check System Settings → Privacy & Security → Calendars)",
    ),
    (
        re.compile(r"^ОШИБКА: целевой календарь «(.+?)» не найден\..*$"),
        lambda m: f"ERROR: destination calendar “{m.group(1)}” not found",
    ),
    (
        re.compile(r"^ОШИБКА: целевой календарь «(.+?)» найден, но не в аккаунте «(.+?)».*$"),
        lambda m: f"ERROR: destination calendar “{m.group(1)}” is not in account “{m.group(2)}”",
    ),
    (
        re.compile(r"^ОШИБКА: целевой календарь «(.+?)» лежит «На моём Mac».*$"),
        lambda m: f"ERROR: destination calendar “{m.group(1)}” is under “On My Mac” (must be in iCloud)",
    ),
    (
        re.compile(r"^ОШИБКА:\s*(.*)$"),
        lambda m: f"ERROR: {m.group(1)}",
    ),
    (
        re.compile(r"^необработанная ошибка:\s*(.*)$"),
        lambda m: f"unhandled error: {m.group(1)}",
    ),
)


def detect_default_lang() -> str:
    """Определяет язык по умолчанию из системных настроек macOS."""
    try:
        langs = list(NSLocale.preferredLanguages() or [])
        if langs and str(langs[0]).lower().startswith("ru"):
            return "ru"
    except Exception:
        pass
    return "en"


def load_lang(path: Path = None) -> str:
    target = LANG_FILE if path is None else path
    try:
        if target.exists():
            saved = target.read_text(encoding="utf-8").strip().lower()
            if saved in SUPPORTED_LANGS:
                return saved
    except OSError:
        pass
    return detect_default_lang()


def save_lang(lang: str, path: Path = None) -> None:
    if lang not in SUPPORTED_LANGS:
        raise ValueError(f"Unsupported language: {lang}")
    target = LANG_FILE if path is None else path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(lang + "\n", encoding="utf-8")


def translate_log_status(rest: str) -> str:
    """Переводит типовые строки статуса из Zercal.log на английский."""
    for pattern, formatter in _LOG_EN_RULES:
        m = pattern.match(rest)
        if m:
            return formatter(m)
    return rest


def format_done_line(rest: str, lang: str = "ru") -> str:
    """Прячет из строки результата категории с нулевым значением —
    оставляет только то, что реально произошло — и переводит на выбранный язык."""
    if lang not in SUPPORTED_LANGS:
        lang = "ru"
    m = DONE_LINE_RE.match(rest)
    if m:
        labels = DONE_LABELS_BY_LANG[lang]
        parts = [f"{label} {val}" for label, val in zip(labels, m.groups()) if int(val) > 0]
        body = ", ".join(parts) if parts else STRINGS[lang]["done_no_changes"]
        return STRINGS[lang]["done_prefix"] + body
    if lang == "en":
        return translate_log_status(rest)
    return rest


def read_last_status(lang: str = "ru"):
    if lang not in SUPPORTED_LANGS:
        lang = "ru"
    if not LOG.exists():
        return "—", STRINGS[lang]["log_missing"]
    try:
        lines = LOG.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    except OSError as e:
        return "—", STRINGS[lang]["log_read_error"].format(err=e)
    if not lines:
        return "—", STRINGS[lang]["log_empty"]
    for line in reversed(lines):
        m = LOG_LINE_RE.match(line)
        if not m:
            continue
        rest = m.group("rest")
        lowered = rest.lower()
        if "готово:" in lowered or "пропуск" in lowered or "ошиб" in lowered:
            return m.group("ts"), rest
    m = LOG_LINE_RE.match(lines[-1])
    if m:
        return m.group("ts"), m.group("rest")
    return "—", lines[-1]


def current_sync_plist_path():
    """Путь к plist задания синхронизации — рабочий (если автозапуск
    включён) или отложенный в сторону (если выключен)."""
    if SYNC_PLIST.exists():
        return SYNC_PLIST
    if SYNC_PLIST_DISABLED.exists():
        return SYNC_PLIST_DISABLED
    return None


def autostart_enabled() -> bool:
    return SYNC_PLIST.exists()


def set_autostart(enabled: bool, lang: str = "ru"):
    if lang not in SUPPORTED_LANGS:
        lang = "ru"
    uid = os.getuid()
    # bootout может упасть, если задание сейчас не загружено — это не ошибка
    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{SYNC_LABEL}"], capture_output=True)
    if enabled:
        if not SYNC_PLIST.exists() and SYNC_PLIST_DISABLED.exists():
            SYNC_PLIST_DISABLED.rename(SYNC_PLIST)
        if not SYNC_PLIST.exists():
            raise FileNotFoundError(STRINGS[lang]["plist_missing_both"])
        subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(SYNC_PLIST)], check=True,
                        capture_output=True, text=True)
    else:
        if SYNC_PLIST.exists():
            SYNC_PLIST.rename(SYNC_PLIST_DISABLED)


def read_interval_seconds():
    path = current_sync_plist_path()
    if path is None:
        return None
    try:
        out = subprocess.run(
            [PLISTBUDDY, "-c", "Print :StartInterval", str(path)],
            capture_output=True, text=True, check=True,
        )
        return int(out.stdout.strip())
    except Exception:
        return None


def write_interval_seconds(seconds: int, lang: str = "ru"):
    if lang not in SUPPORTED_LANGS:
        lang = "ru"
    path = current_sync_plist_path()
    if path is None:
        raise FileNotFoundError(STRINGS[lang]["plist_missing"])
    subprocess.run(
        [PLISTBUDDY, "-c", f"Set :StartInterval {seconds}", str(path)],
        check=True, capture_output=True, text=True,
    )
    if path == SYNC_PLIST:
        uid = os.getuid()
        subprocess.run(["launchctl", "bootout", f"gui/{uid}/{SYNC_LABEL}"], capture_output=True)
        subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(SYNC_PLIST)], check=True,
                        capture_output=True, text=True)


class ZercalMenuBar(rumps.App):
    def __init__(self):
        self.lang = load_lang()
        self.is_syncing = False
        icon_path = APPSUP / "menubar_icon.png"
        # rumps всегда показывает иконку строки меню с логическим размером
        # 20×20 точек (см. rumps._nsimage_from_file) — файл рендерим в разы
        # крупнее, иначе на Retina-экране получится размыто.
        has_icon = sf_symbol_png("calendar", icon_path, size=160)
        if not prepare_custom_dialog_icon(CUSTOM_ICON_SRC, DIALOG_ICON):
            write_emoji_png("📅", DIALOG_ICON)
        super().__init__(
            "Zercal",
            title=None if has_icon else "📅",
            icon=str(icon_path) if has_icon else None,
            template=True,
            quit_button=self.t("quit"),
        )
        self.status_item = rumps.MenuItem(self.t("status_loading"))
        self.interval_item = rumps.MenuItem(self.t("interval_unknown"))
        self.sync_item = rumps.MenuItem(self.t("sync_now"), callback=self.sync_now)
        self.change_interval_item = rumps.MenuItem(
            self.t("change_interval"), callback=self.change_interval
        )
        self.autostart_item = rumps.MenuItem(
            self.t("autostart"), callback=self.toggle_autostart
        )
        self.lang_menu = rumps.MenuItem(self.t("language"))
        self.lang_ru_item = rumps.MenuItem("Русский", callback=self.select_ru)
        self.lang_en_item = rumps.MenuItem("English", callback=self.select_en)
        self.lang_menu.add(self.lang_ru_item)
        self.lang_menu.add(self.lang_en_item)
        self.logs_item = rumps.MenuItem(self.t("logs"), callback=self.open_log)

        self.menu = [
            self.status_item,
            self.interval_item,
            None,
            self.sync_item,
            self.change_interval_item,
            self.autostart_item,
            self.lang_menu,
            None,
            self.logs_item,
        ]
        self.apply_language()
        self.timer = rumps.Timer(self.refresh, 30)
        self.timer.start()

    def t(self, key: str, **kwargs) -> str:
        return STRINGS[self.lang][key].format(**kwargs)

    def select_ru(self, _sender):
        self.set_language("ru")

    def select_en(self, _sender):
        self.set_language("en")

    def set_language(self, lang: str):
        if lang not in SUPPORTED_LANGS:
            return
        self.lang = lang
        save_lang(lang)
        self.apply_language()

    def apply_language(self):
        self.sync_item.title = self.t("syncing") if self.is_syncing else self.t("sync_now")
        self.change_interval_item.title = self.t("change_interval")
        self.autostart_item.title = self.t("autostart")
        self.lang_menu.title = self.t("language")
        self.logs_item.title = self.t("logs")
        if self.quit_button is not None:
            self.quit_button.title = self.t("quit")
        self.lang_ru_item.state = (self.lang == "ru")
        self.lang_en_item.state = (self.lang == "en")
        self.refresh(None)

    def refresh(self, _sender):
        ts, rest = read_last_status(self.lang)
        set_multiline_title(self.status_item, f"{ts}\n{format_done_line(rest, self.lang)}")
        seconds = read_interval_seconds()
        self.interval_item.title = (
            self.t("interval_fmt", mins=seconds // 60)
            if seconds
            else self.t("interval_unknown")
        )
        self.autostart_item.state = autostart_enabled()

    def sync_now(self, sender):
        self.is_syncing = True
        sender.title = self.t("syncing")
        sender.set_callback(None)

        def worker():
            try:
                subprocess.run([str(SYNC_BIN)], timeout=180, capture_output=True)
            except Exception as e:
                rumps.notification("Zercal", self.t("launch_error"), str(e))
            finally:
                self.is_syncing = False
                sender.title = self.t("sync_now")
                sender.set_callback(self.sync_now)
            self.refresh(None)
            ts, rest = read_last_status(self.lang)
            rumps.notification(
                "Zercal",
                self.t("sync_completed"),
                f"{ts} — {format_done_line(rest, self.lang)}",
            )

        threading.Thread(target=worker, daemon=True).start()

    def change_interval(self, _sender):
        current = read_interval_seconds() or 900
        window = rumps.Window(
            message=self.t("interval_prompt"),
            title="Zercal",
            default_text=str(current // 60),
            ok=self.t("save"),
            cancel=self.t("cancel"),
            dimensions=(120, 24),
        )
        window.icon = str(DIALOG_ICON)
        resp = window.run()
        if not resp.clicked:
            return
        text = resp.text.strip()
        if not text.isdigit() or int(text) < 1:
            rumps.alert("Zercal", self.t("interval_invalid"), icon_path=str(DIALOG_ICON))
            return
        try:
            write_interval_seconds(int(text) * 60, self.lang)
        except Exception as e:
            err = getattr(e, "stderr", None) or e
            rumps.alert(
                "Zercal",
                self.t("interval_change_failed", err=err),
                icon_path=str(DIALOG_ICON),
            )
            return
        self.refresh(None)

    def toggle_autostart(self, sender):
        new_state = not bool(sender.state)
        try:
            set_autostart(new_state, self.lang)
        except Exception as e:
            rumps.alert(
                "Zercal",
                self.t("autostart_change_failed", err=e),
                icon_path=str(DIALOG_ICON),
            )
            return
        self.refresh(None)
        rumps.notification(
            "Zercal",
            self.t("autostart_on_title" if new_state else "autostart_off_title"),
            self.t("autostart_on_body" if new_state else "autostart_off_body"),
        )

    def open_log(self, _sender):
        subprocess.run(["open", str(LOG)])


if __name__ == "__main__":
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    app.setApplicationIconImage_(emoji_icon("📅"))
    ZercalMenuBar().run()
