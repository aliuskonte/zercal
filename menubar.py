#!/usr/bin/env python3
"""Menu bar приложение для Zercal: статус последней синхронизации,
кнопка принудительного запуска и смена интервала автозапуска.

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
from Foundation import NSMakeSize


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
SYNC_PLIST = Path.home() / "Library/LaunchAgents/com.zercal.sync.plist"
SYNC_PLIST_DISABLED = APPSUP / "com.zercal.sync.plist.disabled"
SYNC_BIN = Path.home() / "Applications/Zercal.app/Contents/MacOS/applet"
SYNC_LABEL = "com.zercal.sync"
PLISTBUDDY = "/usr/libexec/PlistBuddy"
DIALOG_ICON = APPSUP / "dialog_icon.png"
CUSTOM_ICON_SRC = APPSUP / "icon.png"

LOG_LINE_RE = re.compile(r"^\[(?P<ts>[^\]]+)\]\s+(?P<rest>.*)$")

# Формат строки жёстко зашит в zercal.py (см. "готово: создано %d, ...").
DONE_LINE_RE = re.compile(
    r"^готово: создано (\d+), обновлено (\d+), без изменений (\d+), удалено (\d+), "
    r"отклонённых пропущено (\d+), ошибок (\d+)$"
)
DONE_LABELS = ["создано", "обновлено", "без изменений", "удалено", "отклонённых пропущено", "ошибок"]


def format_done_line(rest: str) -> str:
    """Прячет из строки результата категории с нулевым значением —
    оставляет только то, что реально произошло."""
    m = DONE_LINE_RE.match(rest)
    if not m:
        return rest
    parts = [f"{label} {val}" for label, val in zip(DONE_LABELS, m.groups()) if int(val) > 0]
    return "готово: " + (", ".join(parts) if parts else "изменений нет")


def read_last_status():
    if not LOG.exists():
        return "—", "лог ещё не создан"
    try:
        lines = LOG.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    except OSError as e:
        return "—", f"не удалось прочитать лог: {e}"
    if not lines:
        return "—", "лог пуст"
    for line in reversed(lines):
        m = LOG_LINE_RE.match(line)
        if not m:
            continue
        rest = m.group("rest")
        if "готово:" in rest or "пропуск" in rest or "ошиб" in rest:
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


def set_autostart(enabled: bool):
    uid = os.getuid()
    # bootout может упасть, если задание сейчас не загружено — это не ошибка
    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{SYNC_LABEL}"], capture_output=True)
    if enabled:
        if not SYNC_PLIST.exists() and SYNC_PLIST_DISABLED.exists():
            SYNC_PLIST_DISABLED.rename(SYNC_PLIST)
        if not SYNC_PLIST.exists():
            raise FileNotFoundError("не найден ни рабочий, ни отложенный plist задания")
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


def write_interval_seconds(seconds: int):
    path = current_sync_plist_path()
    if path is None:
        raise FileNotFoundError("не найден plist задания синхронизации")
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
            quit_button="Выход",
        )
        self.status_item = rumps.MenuItem("Загрузка статуса…")
        self.interval_item = rumps.MenuItem("Интервал: …")
        self.sync_item = rumps.MenuItem("Синхронизировать", callback=self.sync_now)
        self.autostart_item = rumps.MenuItem(
            "Автозапуск", callback=self.toggle_autostart
        )
        self.menu = [
            self.status_item,
            self.interval_item,
            None,
            self.sync_item,
            rumps.MenuItem("Изменить интервал…", callback=self.change_interval),
            self.autostart_item,
            None,
            rumps.MenuItem("Логи", callback=self.open_log),
        ]
        self.refresh(None)
        self.timer = rumps.Timer(self.refresh, 30)
        self.timer.start()

    def refresh(self, _sender):
        ts, rest = read_last_status()
        set_multiline_title(self.status_item, f"{ts}\n{format_done_line(rest)}")
        seconds = read_interval_seconds()
        self.interval_item.title = (
            f"Интервал: {seconds // 60} мин" if seconds else "Интервал: неизвестен"
        )
        self.autostart_item.state = autostart_enabled()

    def sync_now(self, sender):
        sender.title = "Синхронизация…"
        sender.set_callback(None)

        def worker():
            try:
                subprocess.run([str(SYNC_BIN)], timeout=180, capture_output=True)
            except Exception as e:
                rumps.notification("Zercal", "Ошибка запуска", str(e))
            self.refresh(None)
            sender.title = "Синхронизировать"
            sender.set_callback(self.sync_now)
            ts, rest = read_last_status()
            rumps.notification("Zercal", "Синхронизация завершена", f"{ts} — {format_done_line(rest)}")

        threading.Thread(target=worker, daemon=True).start()

    def change_interval(self, _sender):
        current = read_interval_seconds() or 900
        window = rumps.Window(
            message="Интервал синхронизации, в минутах:",
            title="Zercal",
            default_text=str(current // 60),
            ok="Сохранить",
            cancel="Отмена",
            dimensions=(120, 24),
        )
        window.icon = str(DIALOG_ICON)
        resp = window.run()
        if not resp.clicked:
            return
        text = resp.text.strip()
        if not text.isdigit() or int(text) < 1:
            rumps.alert("Zercal", "Введите целое число минут, не меньше 1", icon_path=str(DIALOG_ICON))
            return
        try:
            write_interval_seconds(int(text) * 60)
        except subprocess.CalledProcessError as e:
            rumps.alert("Zercal", f"Не удалось изменить интервал: {e.stderr or e}", icon_path=str(DIALOG_ICON))
            return
        self.refresh(None)

    def toggle_autostart(self, sender):
        new_state = not bool(sender.state)
        try:
            set_autostart(new_state)
        except Exception as e:
            rumps.alert("Zercal", f"Не удалось изменить автозапуск: {e}", icon_path=str(DIALOG_ICON))
            return
        self.refresh(None)
        rumps.notification(
            "Zercal",
            "Автозапуск включён" if new_state else "Автозапуск выключен",
            "Синхронизация будет запускаться при входе в систему"
            if new_state else "Синхронизация не будет запускаться сама — только вручную",
        )

    def open_log(self, _sender):
        subprocess.run(["open", str(LOG)])


if __name__ == "__main__":
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    app.setApplicationIconImage_(emoji_icon("📅"))
    ZercalMenuBar().run()
