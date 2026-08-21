# -*- coding: utf-8 -*-
"""Проверка логики calmirror.py без Exchange и без доступа к календарям.

Настоящие objc/Foundation/EventKit подменяются модулями из tests/stubs,
поэтому проверки запускаются любым python3 из корня проекта:

    python3 -m unittest
"""
import os
import re
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
# Подмена должна стоять раньше системных путей — и раньше PyObjC, если он установлен.
sys.path.insert(0, os.path.join(HERE, "stubs"))
if ROOT not in sys.path:
    sys.path.insert(1, ROOT)
# Настройки из окружения разработчика не должны влиять на проверку.
for _name in [k for k in os.environ if k.startswith("CALMIRROR_")]:
    del os.environ[_name]

import EventKit as EK  # noqa: E402  (подменный)
from Foundation import NSDate, NSURL  # noqa: E402  (подменный)
import calmirror as cm  # noqa: E402

NOW = time.time()
HOUR = 3600


def at(hours):
    """NSDate через столько часов от момента запуска проверок."""
    return NSDate(NOW + hours * HOUR)


EXCHANGE = EK.EKSource("Exchange", 1)
ICLOUD = EK.EKSource("iCloud", 2)
LOCAL = EK.EKSource("На моём Mac", 0)
ME_ACCEPTED = EK.EKParticipant("Я", status=2, current=True)
ME_DECLINED = EK.EKParticipant("Я", status=3, current=True)
TEAMS = "https://teams.microsoft.com/l/meetup-join/abc"

SUMMARY_RE = re.compile(
    r"создано (\d+), обновлено (\d+), без изменений (\d+), удалено (\d+), "
    r"отклонённых пропущено (\d+), ошибок (\d+)"
)
COUNTERS = ("created", "updated", "skipped", "removed", "declined", "failed")


class Base(unittest.TestCase):
    """Общее: перехват лога, сохранение и восстановление настроек модуля."""

    SETTINGS = ("DETAIL", "ALARMS", "SKIP_DECLINED", "SRC_ACCOUNT", "DST_ACCOUNT", "DAYS_BACK", "DAYS_AHEAD")

    def setUp(self):
        self.logs = []
        self._log = cm.log
        cm.log = self.logs.append
        self._saved = {name: getattr(cm, name) for name in self.SETTINGS}

    def tearDown(self):
        cm.log = self._log
        for name, value in self._saved.items():
            setattr(cm, name, value)
        EK.CURRENT_STORE = None

    def run_main(self, store):
        """Прогон main() на подменном хранилище: счётчики итоговой строки либо код выхода."""
        EK.CURRENT_STORE = store
        del self.logs[:]
        try:
            cm.main()
        except SystemExit as exc:
            return {"exit": exc.code}
        match = SUMMARY_RE.search(self.logs[-1])
        self.assertIsNotNone(match, self.logs)
        return dict(zip(COUNTERS, map(int, match.groups())))

    def assertExits(self, fn, code):
        """fn должна завершиться sys.exit(code); возвращает последнюю строку лога."""
        with self.assertRaises(SystemExit) as ctx:
            fn()
        self.assertEqual(ctx.exception.code, code, self.logs[-1:])
        return self.logs[-1] if self.logs else ""


class PureFunctionsTest(Base):
    """Функции без побочных эффектов: метка, ссылка, содержимое копии, ключи, выбор календарей."""

    def test_marker_roundtrip(self):
        body = "Тело\nс ⟦calmirror⟧ 0123456789abcdef 0123456789abcdef похожим текстом"
        notes = cm.compose_notes(body, "a" * 16, "b" * 16)
        self.assertEqual(cm.parse_marker(notes), ("a" * 16, "b" * 16))  # берётся последняя метка
        self.assertIsNone(cm.parse_marker("без метки"))
        self.assertIsNone(cm.parse_marker(None))
        self.assertEqual(cm.compose_notes("", "a" * 16, "b" * 16), "⟦calmirror⟧ %s %s" % ("a" * 16, "b" * 16))

    def test_link_extraction(self):
        ev = EK.EKEvent(URL=NSURL("https://example.com/x"), notes="https://teams.microsoft.com/l/zzz")
        self.assertEqual(cm.find_link(ev), "https://example.com/x")  # поле URL важнее текста
        ev = EK.EKEvent(notes="Подробнее: https://aka.ms/JoinTeamsMeeting. Подключиться: %s." % TEAMS)
        self.assertEqual(cm.find_link(ev), TEAMS)  # конференц-ссылка важнее первой попавшейся
        ev = EK.EKEvent(location="Zoom: https://zoom.us/j/123?pwd=x", notes="Повестка: https://wiki.local/page")
        self.assertEqual(cm.find_link(ev), "https://zoom.us/j/123?pwd=x")
        ev = EK.EKEvent(notes="Только текст, см. <https://wiki.local/page>")
        self.assertEqual(cm.find_link(ev), "https://wiki.local/page")  # иначе — первая любая
        self.assertEqual(cm.find_link(EK.EKEvent(notes="без ссылок")), "")

    def test_payload_modes(self):
        ev = EK.EKEvent(
            title="  Встреча  ", location=" Переговорка ", notes="Текст https://zoom.us/j/1",
            organizer=EK.EKParticipant("Иван"),
            attendees=[EK.EKParticipant(None, url=NSURL("mailto:p@x.ru")), ME_ACCEPTED],
        )
        cm.DETAIL = "full"
        title, location, notes, url = cm.build_payload(ev)
        self.assertEqual((title, location, url), ("Встреча", "Переговорка", "https://zoom.us/j/1"))
        self.assertTrue(notes.startswith("Текст"))
        self.assertIn("Организатор: Иван", notes)
        self.assertIn("Участники: p@x.ru, Я", notes)
        cm.DETAIL = "light"  # ссылка и в описании: поле URL на Android не видно
        self.assertEqual(cm.build_payload(ev), ("Встреча", None, "https://zoom.us/j/1", "https://zoom.us/j/1"))
        cm.DETAIL = "busy"
        self.assertEqual(cm.build_payload(ev), ("Занято", None, "", ""))
        cm.DETAIL = "full"
        self.assertEqual(cm.build_payload(EK.EKEvent(title="   "))[0], "(без названия)")

    def test_alarm_offsets(self):
        ev = EK.EKEvent(
            startDate=at(1),
            alarms=[EK.EKAlarm(offset=-900.0), EK.EKAlarm(absolute=at(0)), EK.EKAlarm(offset=-900.0)],
        )
        cm.ALARMS = "source"
        self.assertEqual(cm.alarm_offsets(ev), [-3600, -900])  # абсолютное переводится в смещение, дубли схлопываются
        cm.ALARMS = "off"
        self.assertEqual(cm.alarm_offsets(ev), [])
        cm.ALARMS = "15"
        self.assertEqual(cm.alarm_offsets(ev), [-900])
        cm.ALARMS = "source"
        self.assertEqual(cm.alarm_offsets(EK.EKEvent(startDate=at(1), alarms=None)), [])

    def test_keys_stable_and_legacy(self):
        plain = EK.EKEvent(ext="UID-1", startDate=at(1))
        self.assertEqual(cm.source_key(plain), cm.short_hash("UID-1"))
        self.assertNotEqual(cm.legacy_key(plain), cm.source_key(plain))
        moved = EK.EKEvent(ext="UID-1", startDate=at(2))
        self.assertEqual(cm.source_key(moved), cm.source_key(plain))  # перенос ключ не меняет
        occurrence = EK.EKEvent(ext="UID-R", recurring=True, startDate=at(24), occurrenceDate=at(24))
        self.assertEqual(cm.source_key(occurrence), cm.legacy_key(occurrence))  # обычное вхождение: как раньше
        detached = EK.EKEvent(ext="UID-R", recurring=True, detached=True, startDate=at(26), occurrenceDate=at(24))
        self.assertEqual(cm.source_key(detached), cm.source_key(occurrence))  # перенесённое вхождение
        self.assertNotEqual(cm.source_key(detached), cm.legacy_key(detached))
        no_ext = EK.EKEvent(ext=None, startDate=at(1))
        self.assertEqual(cm.source_key(no_ext), cm.short_hash(no_ext.eventIdentifier()))

    def test_config_validation(self):
        cm.DETAIL = "minimal"
        self.assertIn("CALMIRROR_DETAIL", self.assertExits(cm.check_config, 1))
        cm.DETAIL = "busy"
        cm.DAYS_BACK = None
        self.assertIn("DAYS", self.assertExits(cm.check_config, 1))
        cm.DAYS_BACK = -1
        self.assertExits(cm.check_config, 1)
        cm.DAYS_BACK = 30
        cm.ALARMS = "soon"
        self.assertIn("CALMIRROR_ALARMS", self.assertExits(cm.check_config, 1))
        cm.ALARMS = "source"
        cm.check_config()  # значения по умолчанию проходят

    def test_env_int(self):
        self.addCleanup(os.environ.pop, "CALMIRROR_NOPE", None)
        self.assertEqual(cm.env_int("CALMIRROR_NOPE", 7), 7)
        os.environ["CALMIRROR_NOPE"] = " 12 "
        self.assertEqual(cm.env_int("CALMIRROR_NOPE", 7), 12)
        os.environ["CALMIRROR_NOPE"] = "abc"
        self.assertIsNone(cm.env_int("CALMIRROR_NOPE", 7))  # мусор не превращается молча в значение по умолчанию

    def test_pick_source(self):
        work = EK.EKCalendar("Календарь", EXCHANGE)
        personal = EK.EKCalendar("Календарь", ICLOUD)
        target = EK.EKCalendar("Calendar_Name", ICLOUD)
        self.assertIs(cm.pick_source([work, personal, target]), work)  # одноимённый личный не мешает
        message = self.assertExits(lambda: cm.pick_source([personal, target]), 0)  # Exchange скрыт: пропуск
        self.assertTrue(message.startswith("пропуск"))
        self.assertIn("CALMIRROR_SRC_ACCOUNT", message)
        self.assertIn("iCloud", message)
        second = EK.EKCalendar("Календарь", EK.EKSource("Exchange 2", 1))
        self.assertExits(lambda: cm.pick_source([work, second]), 1)  # два Exchange — нужен аккаунт
        cm.SRC_ACCOUNT = "exchange"  # имя аккаунта, без учёта регистра
        self.assertIs(cm.pick_source([work, personal]), work)
        cm.SRC_ACCOUNT = "iCloud"
        self.assertIs(cm.pick_source([work, personal]), personal)

    def test_pick_destination(self):
        work = EK.EKCalendar("Календарь", EXCHANGE)
        target = EK.EKCalendar("Calendar_Name", ICLOUD)
        local = EK.EKCalendar("Calendar_Name", LOCAL)
        self.assertIs(cm.pick_destination([work, target, local]), target)
        self.assertIn("На моём Mac", self.assertExits(lambda: cm.pick_destination([work, local]), 1))
        self.assertIn("не найден", self.assertExits(lambda: cm.pick_destination([work]), 1))
        self.assertExits(lambda: cm.pick_destination([target, EK.EKCalendar("Calendar_Name", ICLOUD)]), 1)

    def test_drifted(self):
        src = EK.EKEvent(title="A", location="X", startDate=at(1), endDate=at(2))
        dst = EK.EKEvent(title="A", location="X", startDate=at(1), endDate=at(2))
        self.assertIsNone(cm.drifted(dst, src, "A", "X"))
        dst.setTitle_("A (перенесли)")
        self.assertEqual(cm.drifted(dst, src, "A", "X"), "тему")
        dst.setTitle_("A ")  # пробелы по краям — не правка
        dst.setLocation_(None)
        self.assertEqual(cm.drifted(dst, src, "A", "X"), "место")
        dst.setLocation_("X")
        dst.setStartDate_(at(1.5))
        self.assertEqual(cm.drifted(dst, src, "A", "X"), "время")
        dst.setAllDay_(True)
        self.assertIsNone(cm.drifted(dst, src, "A", "X"))  # у суточных время не сверяется

    def test_declined_and_availability(self):
        self.assertFalse(cm.declined_by_me(EK.EKEvent(attendees=[EK.EKParticipant("Кто-то", status=3), ME_ACCEPTED])))
        self.assertTrue(cm.declined_by_me(EK.EKEvent(attendees=[ME_DECLINED])))
        self.assertFalse(cm.declined_by_me(EK.EKEvent(attendees=None)))
        cal = EK.EKCalendar("Calendar_Name", ICLOUD, avail_mask=0b0011)  # занят и свободен
        self.assertIsNone(cm.pick_availability(EK.EKEvent(availability=-1), cal))
        self.assertEqual(cm.pick_availability(EK.EKEvent(availability=1), cal), 1)
        self.assertIsNone(cm.pick_availability(EK.EKEvent(availability=2), cal))  # «под вопросом» не поддержан
        self.assertIsNone(cm.pick_availability(EK.EKEvent(availability=0), EK.EKCalendar("x", ICLOUD, avail_mask=0)))


class MirrorRunTest(Base):
    """Сквозной прогон main() на подменном хранилище."""

    def setUp(self):
        super().setUp()
        cm.DETAIL, cm.ALARMS, cm.SKIP_DECLINED = "full", "source", True
        self.src_cal = EK.EKCalendar("Календарь", EXCHANGE)
        self.personal_cal = EK.EKCalendar("Календарь", ICLOUD)
        self.dst_cal = EK.EKCalendar("Calendar_Name", ICLOUD)
        s = self.src_cal
        self.src = {
            "A": EK.EKEvent(
                calendar=s, ext="A", title="Встреча A", location="Переговорка", startDate=at(1), endDate=at(2),
                notes="Повестка. Подключиться: " + TEAMS, alarms=[EK.EKAlarm(offset=-900.0)], availability=0,
                attendees=[ME_ACCEPTED], organizer=EK.EKParticipant("Иван"),
            ),
            "B": EK.EKEvent(calendar=s, ext="B", recurring=True, title="Стендап",
                            startDate=at(24), endDate=at(24.5), occurrenceDate=at(24)),
            "C": EK.EKEvent(calendar=s, ext="C", title="Отменённая", startDate=at(3), endDate=at(4), status=3),
            "D": EK.EKEvent(calendar=s, ext="D", title="Отклонённая мной", startDate=at(5), endDate=at(6),
                            attendees=[ME_DECLINED]),
            "E": EK.EKEvent(calendar=s, ext="E", title="Старая копия", startDate=at(7), endDate=at(8)),
            "F": EK.EKEvent(calendar=s, ext="F", title="Задвоенная", startDate=at(9), endDate=at(10)),
        }
        self.personal = EK.EKEvent(calendar=self.personal_cal, ext="P", title="Личное", startDate=at(1), endDate=at(2))

        def copy(key, title, start, end, fp="0" * 16, ext=None, recurring=False):
            return EK.EKEvent(calendar=self.dst_cal, ext=ext, recurring=recurring, title=title,
                              startDate=start, endDate=end, notes=cm.compose_notes("", key, fp) if key else None)

        self.dst = {
            # копия, созданная прежней версией скрипта (ключ по времени начала)
            "E_legacy": copy(cm.legacy_key(self.src["E"]), "Старая копия", at(7), at(8)),
            # две копии одного события — вторая лишняя
            "F1": copy(cm.source_key(self.src["F"]), "Задвоенная", at(9), at(10)),
            "F2": copy(cm.source_key(self.src["F"]), "Задвоенная", at(9), at(10)),
            # копия события, которого в источнике больше нет
            "stale": copy("d" * 16, "Исчезнувшая", at(11), at(12)),
            # событие без метки — создано вручную
            "orphan": copy(None, "Ручное событие", at(13), at(14)),
            # копию встречи A утащили на телефоне далеко вперёд
            "far": copy(cm.source_key(self.src["A"]), "Встреча A", at(24 * 200), at(24 * 200 + 1)),
            # чужая повторяющаяся серия (два вхождения)
            "X1": copy(None, "Чужая серия", at(15), at(16), ext="X", recurring=True),
            "X2": copy(None, "Чужая серия", at(15 + 24), at(16 + 24), ext="X", recurring=True),
        }
        self.store = EK.FakeStore(
            [self.src_cal, self.personal_cal, self.dst_cal],
            list(self.src.values()) + [self.personal] + list(self.dst.values()),
        )

    def copies(self):
        return [e for e in self.store.events if e.calendar() is self.dst_cal]

    def titled(self, title):
        return [e for e in self.copies() if e.title() == title]

    def test_first_run(self):
        result = self.run_main(self.store)
        # B — новая; A подхватила утащенную копию, E — копию со старым ключом, F — первую из двух
        self.assertEqual((result["created"], result["updated"], result["declined"], result["failed"]), (1, 3, 1, 0))
        # удалены: исчезнувшая, ручное, вторая копия F, чужая серия (один раз целиком)
        self.assertEqual(result["removed"], 4)
        self.assertEqual(len(self.copies()), 4)
        self.assertTrue(self.store.committed)
        for title in ("Отменённая", "Отклонённая мной", "Личное", "Чужая серия", "Исчезнувшая", "Ручное событие"):
            self.assertFalse(self.titled(title), title)
        self.assertIn(self.personal, self.store.events)  # личный календарь не тронут

        (a,) = self.titled("Встреча A")
        self.assertIs(a, self.dst["far"])
        self.assertIs(a.startDate(), self.src["A"].startDate())  # вернули на место
        self.assertEqual(a.URL().absoluteString(), TEAMS)
        self.assertIn("Организатор: Иван", a.notes())
        self.assertEqual(cm.parse_marker(a.notes())[0], cm.source_key(self.src["A"]))
        self.assertEqual([x.relativeOffset() for x in a.alarms()], [-900.0])
        self.assertEqual(a.availability(), 0)

        (e,) = self.titled("Старая копия")
        self.assertIs(e, self.dst["E_legacy"])
        self.assertEqual(cm.parse_marker(e.notes())[0], cm.source_key(self.src["E"]))  # метка перепривязана

        (f,) = self.titled("Задвоенная")
        self.assertIs(f, self.dst["F1"])

    def test_second_run_changes_nothing(self):
        self.run_main(self.store)
        result = self.run_main(self.store)
        self.assertEqual((result["created"], result["updated"], result["skipped"], result["removed"]), (0, 0, 4, 0))

    def test_moved_event_is_updated_not_recreated(self):
        self.run_main(self.store)
        (a,) = self.titled("Встреча A")
        self.src["A"].setStartDate_(at(2))
        self.src["A"].setEndDate_(at(3))
        result = self.run_main(self.store)
        self.assertEqual((result["created"], result["updated"], result["removed"]), (0, 1, 0))
        self.assertIs(self.titled("Встреча A")[0], a)
        self.assertIs(a.startDate(), self.src["A"].startDate())

    def test_moved_occurrence_is_updated(self):
        self.run_main(self.store)
        (b,) = self.titled("Стендап")
        self.src["B"].f.update(detached=True, startDate=at(26), endDate=at(26.5))  # одно повторение перенесли
        result = self.run_main(self.store)
        self.assertEqual((result["created"], result["updated"], result["removed"]), (0, 1, 0))
        self.assertIs(self.titled("Стендап")[0], b)

    def test_phone_edits_are_reverted(self):
        self.run_main(self.store)
        (a,) = self.titled("Встреча A")
        a.setTitle_("Встреча A (моя правка)")
        a.setLocation_("Дом")
        result = self.run_main(self.store)
        self.assertEqual(result["updated"], 1)
        self.assertEqual((a.title(), a.location()), ("Встреча A", "Переговорка"))
        self.assertTrue(any("правили вручную" in m for m in self.logs))

    def test_cancelled_event_copy_removed(self):
        self.run_main(self.store)
        self.src["A"].f["status"] = 3
        result = self.run_main(self.store)
        self.assertEqual(result["removed"], 1)
        self.assertFalse(self.titled("Встреча A"))

    def test_empty_source_is_guarded(self):
        self.run_main(self.store)
        for ev in self.src.values():
            self.store.events.remove(ev)
        result = self.run_main(self.store)
        self.assertEqual(result, {"exit": 0})
        self.assertIn("источник пуст", self.logs[-1])
        self.assertEqual(len(self.copies()), 4)

    def test_hidden_exchange_skips_and_ignores_personal(self):
        self.run_main(self.store)
        self.store.calendars.remove(self.src_cal)  # Exchange не виден, личный «Календарь» виден
        result = self.run_main(self.store)
        self.assertEqual(result, {"exit": 0})
        self.assertTrue(self.logs[-1].startswith("пропуск"))
        self.assertEqual(len(self.copies()), 4)
        self.assertFalse(self.titled("Личное"))

    def test_light_and_busy_modes(self):
        cm.DETAIL, cm.ALARMS = "light", "off"
        self.run_main(self.store)
        (a,) = self.titled("Встреча A")
        self.assertIsNone(a.location())
        self.assertIsNone(a.alarms())
        self.assertTrue(a.notes().startswith(TEAMS + "\n\n⟦calmirror⟧"))
        self.assertEqual(a.URL().absoluteString(), TEAMS)
        cm.DETAIL = "busy"
        self.run_main(self.store)
        self.assertEqual(a.title(), "Занято")
        self.assertIsNone(a.URL())
        self.assertEqual(len(self.titled("Занято")), 4)


if __name__ == "__main__":
    unittest.main()
