import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, "stubs"))
if ROOT not in sys.path:
    sys.path.insert(1, ROOT)

from Foundation import NSLocale
import menubar


class MenuBarLanguageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self._orig = {
            "APPSUP": menubar.APPSUP,
            "LOG": menubar.LOG,
            "LANG_FILE": menubar.LANG_FILE,
            "DIALOG_ICON": menubar.DIALOG_ICON,
            "CUSTOM_ICON_SRC": menubar.CUSTOM_ICON_SRC,
            "read_interval_seconds": menubar.read_interval_seconds,
            "autostart_enabled": menubar.autostart_enabled,
            "PREFERRED": list(NSLocale.PREFERRED),
        }
        menubar.APPSUP = self.tmp_path
        menubar.LOG = self.tmp_path / "Zercal.log"
        menubar.LANG_FILE = self.tmp_path / "lang.txt"
        menubar.DIALOG_ICON = self.tmp_path / "dialog_icon.png"
        menubar.CUSTOM_ICON_SRC = self.tmp_path / "icon.png"
        menubar.read_interval_seconds = lambda: 900
        menubar.autostart_enabled = lambda: True

    def tearDown(self):
        NSLocale.PREFERRED = self._orig["PREFERRED"]
        for key in ("APPSUP", "LOG", "LANG_FILE", "DIALOG_ICON", "CUSTOM_ICON_SRC",
                    "read_interval_seconds", "autostart_enabled"):
            setattr(menubar, key, self._orig[key])
        self.tmp.cleanup()

    def test_detect_default_lang(self):
        NSLocale.PREFERRED = ["ru-RU", "en-US"]
        self.assertEqual(menubar.detect_default_lang(), "ru")
        NSLocale.PREFERRED = ["en-US", "ru-RU"]
        self.assertEqual(menubar.detect_default_lang(), "en")
        NSLocale.PREFERRED = []
        self.assertEqual(menubar.detect_default_lang(), "en")

    def test_save_and_load_lang(self):
        NSLocale.PREFERRED = ["ru-RU"]
        self.assertEqual(menubar.load_lang(), "ru")
        menubar.save_lang("en")
        self.assertEqual(menubar.LANG_FILE.read_text(encoding="utf-8").strip(), "en")
        self.assertEqual(menubar.load_lang(), "en")
        menubar.LANG_FILE.write_text("fr\n", encoding="utf-8")
        self.assertEqual(menubar.load_lang(), "ru")

    def test_format_done_line_ru_and_en(self):
        en_line = "done: created 2, updated 1, unchanged 5, removed 0, declined skipped 1, errors 0"
        self.assertEqual(
            menubar.format_done_line(en_line, "ru"),
            "готово: создано 2, обновлено 1, без изменений 5, отклонённых пропущено 1",
        )
        self.assertEqual(
            menubar.format_done_line(en_line, "en"),
            "done: created 2, updated 1, unchanged 5, declined skipped 1",
        )

        legacy_ru_line = "готово: создано 2, обновлено 1, без изменений 5, удалено 0, отклонённых пропущено 1, ошибок 0"
        self.assertEqual(
            menubar.format_done_line(legacy_ru_line, "en"),
            "done: created 2, updated 1, unchanged 5, declined skipped 1",
        )

        zero_line = "done: created 0, updated 0, unchanged 0, removed 0, declined skipped 0, errors 0"
        self.assertEqual(menubar.format_done_line(zero_line, "ru"), "готово: изменений нет")
        self.assertEqual(menubar.format_done_line(zero_line, "en"), "done: no changes")

    def test_translate_skip_and_error_lines(self):
        skip_empty = "skipped: source is empty while mirrored copies exist — likely no VPN. Leaving destination untouched."
        self.assertTrue(menubar.format_done_line(skip_empty, "ru").startswith("пропуск: источник пуст"))
        self.assertEqual(menubar.format_done_line(skip_empty, "en"), skip_empty)

        skip_cal = 'skipped: source calendar "Calendar" in Exchange account is currently unavailable — likely no VPN.'
        self.assertIn("исходный календарь «Calendar» недоступен", menubar.format_done_line(skip_cal, "ru"))

        err_access = "ERROR: no access to Calendars. Grant permission in System Settings."
        self.assertIn("нет доступа к календарям", menubar.format_done_line(err_access, "ru"))

        legacy_skip = "пропуск: источник пуст, а копии есть — вероятно, нет VPN. Ничего не трогаю."
        self.assertTrue(menubar.format_done_line(legacy_skip, "en").startswith("skipped: source is empty"))

    def test_live_language_switch_updates_all_menu_items(self):
        NSLocale.PREFERRED = ["ru-RU"]
        menubar.LOG.write_text(
            "[2026-12-08 20:00:00] done: created 1, updated 0, unchanged 3, removed 0, declined skipped 0, errors 0\n",
            encoding="utf-8",
        )
        app = menubar.ZercalMenuBar()

        self.assertEqual(app.lang, "ru")
        self.assertEqual(app.sync_item.title, "Синхронизировать")
        self.assertEqual(app.change_interval_item.title, "Изменить интервал…")
        self.assertEqual(app.autostart_item.title, "Автозапуск")
        self.assertEqual(app.lang_menu.title, "Язык")
        self.assertEqual(app.logs_item.title, "Логи")
        self.assertEqual(app.quit_button.title, "Выход")
        self.assertEqual(app.interval_item.title, "Интервал: 15 мин")
        self.assertTrue(app.lang_ru_item.state)
        self.assertFalse(app.lang_en_item.state)
        self.assertIn("готово: создано 1, без изменений 3", app.status_item._menuitem.attributed_title.text)

        app.select_en(None)
        self.assertEqual(app.lang, "en")
        self.assertEqual(menubar.LANG_FILE.read_text(encoding="utf-8").strip(), "en")
        self.assertEqual(app.sync_item.title, "Sync Now")
        self.assertEqual(app.change_interval_item.title, "Change Interval…")
        self.assertEqual(app.autostart_item.title, "Autostart")
        self.assertEqual(app.lang_menu.title, "Language")
        self.assertEqual(app.logs_item.title, "Logs")
        self.assertEqual(app.quit_button.title, "Quit")
        self.assertEqual(app.interval_item.title, "Interval: 15 min")
        self.assertFalse(app.lang_ru_item.state)
        self.assertTrue(app.lang_en_item.state)
        self.assertIn("done: created 1, unchanged 3", app.status_item._menuitem.attributed_title.text)

        app.select_ru(None)
        self.assertEqual(app.lang, "ru")
        self.assertEqual(menubar.LANG_FILE.read_text(encoding="utf-8").strip(), "ru")
        self.assertEqual(app.sync_item.title, "Синхронизировать")
        self.assertEqual(app.lang_menu.title, "Язык")
        self.assertEqual(app.quit_button.title, "Выход")
        self.assertTrue(app.lang_ru_item.state)
        self.assertFalse(app.lang_en_item.state)

if __name__ == "__main__":
    unittest.main()
