#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Zercal — одностороннее зеркало календаря на macOS.

Копирует события из исходного календаря (например, корпоративный Exchange,
доступный только через VPN) в целевой календарь iCloud, который затем
уезжает на Android через CalDAV-клиент (Sync for iCloud / DAVx5).

Синхронизация односторонняя: источник -> приёмник.
Скрипт идемпотентен: повторный запуск не плодит дубликаты, изменяет только
то, что реально поменялось, и удаляет копии исчезнувших событий.
"""

import hashlib
import os
import re
import sys
import time
import datetime

# ---------------------------------------------------------------- конфигурация


def env_int(name, default):
    """Целое из окружения: пусто — значение по умолчанию, не число — None
    (проверяется в check_config, чтобы опечатка не прошла молча)."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return None


# Имя исходного календаря — ровно как он подписан в приложении «Календарь».
SRC_CALENDAR = os.environ.get("ZERCAL_SRC", "Календарь")

# Аккаунт исходного календаря. Пусто — любой аккаунт типа Exchange. Имя
# аккаунта (как в «Календаре») задают, если корпоративный календарь не Exchange
# или аккаунтов Exchange несколько.
SRC_ACCOUNT = os.environ.get("ZERCAL_SRC_ACCOUNT", "").strip()

# Имя целевого календаря. Должен быть создан вручную в аккаунте iCloud.
DST_CALENDAR = os.environ.get("ZERCAL_DST", "Calendar_Name")

# Аккаунт целевого календаря: только из него события уедут на телефон.
DST_ACCOUNT = os.environ.get("ZERCAL_DST_ACCOUNT", "").strip() or "iCloud"

# Окно синхронизации в днях.
DAYS_BACK = env_int("ZERCAL_DAYS_BACK", 30)
DAYS_AHEAD = env_int("ZERCAL_DAYS_AHEAD", 30)

# Что копировать: "full" — всё (описание, место, участники, ссылка),
# "light" — только название, время и ссылка, "busy" — только блоки занятости.
DETAIL = os.environ.get("ZERCAL_DETAIL", "full").strip().lower()
DETAIL_MODES = ("full", "light", "busy")

# Напоминания у копий: "source" — как у исходного события, "off" — без
# напоминаний, число — одно напоминание за столько минут до начала.
ALARMS = os.environ.get("ZERCAL_ALARMS", "source").strip().lower()

# Не копировать встречи, которые пользователь отклонил.
SKIP_DECLINED = os.environ.get("ZERCAL_SKIP_DECLINED", "1") == "1"

# Не удалять копии, если источник вернул ноль событий (защита от обрыва VPN).
GUARD_EMPTY_SOURCE = os.environ.get("ZERCAL_GUARD_EMPTY", "1") == "1"

# Копии ищем дальше в будущее, чем окно источника: легитимных копий за окном
# не бывает, а утащенная на телефоне вперёд копия так исправится сразу.
# (EventKit ограничивает одну выборку четырьмя годами.)
DST_LOOKAHEAD_DAYS = 3 * 365

MARKER = "⟦zercal⟧"
MARKER_RE = re.compile(re.escape(MARKER) + r"\s+([0-9a-f]{16})\s+([0-9a-f]{16})")

# Ссылка на подключение: Outlook кладёт её в текст приглашения, а не в поле URL.
URL_RE = re.compile(r"https?://[^\s<>\"'()\[\]]+")
# Ссылки на конференции предпочитаем любым другим ссылкам в тексте.
MEETING_HOSTS = (
    "teams.microsoft.com", "teams.live.com", "zoom.us", "meet.google.com",
    "telemost.yandex", "jazz.sber", "salutejazz", "ktalk.ru", "webex.com",
    "mts-link.ru", "trueconf", "vk.com/call",
)

# ------------------------------------------------------------- вспомогательное


def log(msg):
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print("[%s] %s" % (stamp, msg), flush=True)


def die(msg, code=1):
    """Настоящая ошибка конфигурации — требует вмешательства человека."""
    log("ОШИБКА: " + msg)
    sys.exit(code)


def skip(msg):
    """Временная помеха (нет VPN, календарь не подключён) — молча выходим."""
    log("пропуск: " + msg)
    sys.exit(0)


try:
    import objc  # noqa: F401
    from Foundation import NSDate, NSRunLoop, NSDefaultRunLoopMode, NSURL
    import EventKit
except ImportError as exc:  # pragma: no cover
    die("не найден PyObjC (%s). Переустановите окружение: bash install.sh" % exc)


EK_ENTITY_EVENT = 0
EK_SPAN_THIS_EVENT = 0
EK_SPAN_FUTURE_EVENTS = 1
EK_STATUS_CANCELED = 3
EK_PARTICIPANT_DECLINED = 3
EK_SOURCE_LOCAL = 0
EK_SOURCE_EXCHANGE = 1


def check_config():
    """Опечатка в настройках должна останавливать скрипт, а не молча менять режим."""
    if DETAIL not in DETAIL_MODES:
        die(
            "ZERCAL_DETAIL=«%s» не поддерживается; допустимо: %s"
            % (DETAIL, ", ".join(DETAIL_MODES))
        )
    if DAYS_BACK is None or DAYS_AHEAD is None or DAYS_BACK < 0 or DAYS_AHEAD < 0:
        die("ZERCAL_DAYS_BACK и ZERCAL_DAYS_AHEAD — целые числа не меньше нуля")
    if ALARMS not in ("source", "off") and not ALARMS.isdigit():
        die(
            "ZERCAL_ALARMS=«%s» не поддерживается; допустимо: source, off "
            "или число минут до начала" % ALARMS
        )
    if SRC_CALENDAR.strip() == DST_CALENDAR.strip():
        die(
            "исходный и целевой календари названы одинаково («%s»). "
            "Переименуйте целевой — иначе скрипт сотрёт исходный." % SRC_CALENDAR
        )


def request_access(store):
    """Запрашивает доступ к календарям и ждёт ответа пользователя."""
    result = {}

    def handler(granted, error):
        result["granted"] = bool(granted)
        result["error"] = error

    if hasattr(store, "requestFullAccessToEventsWithCompletion_"):
        store.requestFullAccessToEventsWithCompletion_(handler)
    else:
        store.requestAccessToEntityType_completion_(EK_ENTITY_EVENT, handler)

    loop = NSRunLoop.currentRunLoop()
    deadline = time.time() + 90
    while "granted" not in result and time.time() < deadline:
        loop.runMode_beforeDate_(
            NSDefaultRunLoopMode, NSDate.dateWithTimeIntervalSinceNow_(0.1)
        )
    return result.get("granted", False)


def short_hash(*parts):
    raw = "|".join(p if p is not None else "" for p in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def nsdate_to_ts(d):
    if d is None:
        return 0
    return int(round(float(d.timeIntervalSince1970())))


def url_string(event):
    u = event.URL()
    return str(u.absoluteString()) if u else ""


# ------------------------------------------------------------ выбор календарей


def account_of(cal):
    """Название аккаунта, в котором лежит календарь (как в приложении «Календарь»)."""
    src = cal.source()
    return (src.title() or "") if src is not None else ""


def account_type(cal):
    src = cal.source()
    return int(src.sourceType()) if src is not None else -1


def describe(calendars):
    """Список календарей с аккаунтами для сообщений об ошибках."""
    items = sorted(
        "«%s» (%s)" % (c.title() or "?", account_of(c) or "?") for c in calendars
    )
    return ", ".join(items) or "(ни одного)"


def pick_source(calendars):
    """Исходный календарь берём только из нужного аккаунта: одноимённый личный
    календарь (например, в iCloud) не должен попасть в зеркало, даже когда
    Exchange временно не виден."""
    named = [c for c in calendars if (c.title() or "") == SRC_CALENDAR]
    if SRC_ACCOUNT:
        where = "в аккаунте «%s»" % SRC_ACCOUNT
        found = [c for c in named if account_of(c).casefold() == SRC_ACCOUNT.casefold()]
    else:
        where = "в аккаунте Exchange"
        found = [c for c in named if account_type(c) == EK_SOURCE_EXCHANGE]
    if not found:
        hint = ""
        if named:
            hint = (
                " Календарь с таким именем есть в других аккаунтах (%s) — если "
                "корпоративный календарь не Exchange, укажите ZERCAL_SRC_ACCOUNT."
                % ", ".join(sorted(set(account_of(c) or "?" for c in named)))
            )
        skip(
            "исходный календарь «%s» %s сейчас недоступен — вероятно, нет VPN "
            "или аккаунт отключён.%s Все календари: %s"
            % (SRC_CALENDAR, where, hint, describe(calendars))
        )
    if len(found) > 1:
        die(
            "календарей «%s» %s несколько — переименуйте лишние или укажите "
            "аккаунт точнее через ZERCAL_SRC_ACCOUNT" % (SRC_CALENDAR, where)
        )
    return found[0]


def pick_destination(calendars):
    """Целевой календарь — только из аккаунта, который синхронизируется с телефоном."""
    named = [c for c in calendars if (c.title() or "") == DST_CALENDAR]
    found = [c for c in named if account_of(c).casefold() == DST_ACCOUNT.casefold()]
    if not found:
        if named:
            die(
                "целевой календарь «%s» найден, но не в аккаунте «%s», а в: %s. "
                "Создайте его в iCloud (или укажите аккаунт через ZERCAL_DST_ACCOUNT)"
                % (
                    DST_CALENDAR,
                    DST_ACCOUNT,
                    ", ".join(sorted(set(account_of(c) or "?" for c in named))),
                )
            )
        die(
            "целевой календарь «%s» не найден. Создайте его в приложении "
            "«Календарь» в аккаунте «%s». Все календари: %s"
            % (DST_CALENDAR, DST_ACCOUNT, describe(calendars))
        )
    if len(found) > 1:
        die(
            "календарей «%s» в аккаунте «%s» несколько — переименуйте лишние"
            % (DST_CALENDAR, DST_ACCOUNT)
        )
    cal = found[0]
    if account_type(cal) == EK_SOURCE_LOCAL:
        die(
            "целевой календарь «%s» лежит «На моём Mac» — такие календари на телефон "
            "не попадают, создайте его в iCloud" % DST_CALENDAR
        )
    return cal


# ------------------------------------------------------------ содержимое копии


def find_link(event):
    """Ссылка на подключение: поле URL события, иначе первая подходящая ссылка
    из места или описания (Outlook кладёт ссылку на конференцию в текст)."""
    direct = url_string(event)
    if direct:
        return direct
    links = []
    for text in (event.location() or "", event.notes() or ""):
        links.extend(m.group(0).rstrip(".,;:!?") for m in URL_RE.finditer(text))
    for link in links:
        if any(host in link for host in MEETING_HOSTS):
            return link
    return links[0] if links else ""


def participants_block(event):
    lines = []
    org = event.organizer()
    if org is not None:
        name = org.name() or ""
        if name:
            lines.append("Организатор: %s" % name)
    attendees = event.attendees()
    if attendees:
        names = []
        for a in attendees:
            n = a.name()
            if not n:
                u = a.URL()
                n = str(u.absoluteString()) if u else ""
            n = (n or "").replace("mailto:", "")
            if n:
                names.append(n)
        if names:
            lines.append("Участники: " + ", ".join(names))
    return "\n".join(lines)


def build_payload(event):
    """Возвращает (title, location, notes, url) для копии события."""
    title = (event.title() or "").strip() or "(без названия)"

    if DETAIL == "busy":
        return ("Занято", None, "", "")
    link = find_link(event)
    if DETAIL == "light":
        # Ссылку кладём и в описание: поле URL на Android-календарях не видно.
        return (title, None, link, link)

    location = (event.location() or "").strip() or None
    chunks = []
    notes = event.notes()
    if notes:
        chunks.append(notes.strip())
    people = participants_block(event)
    if people:
        chunks.append(people)
    return (title, location, "\n\n".join(chunks), link)


def alarm_offsets(event):
    """Смещения напоминаний копии в секундах от начала (отрицательные — до начала)."""
    if ALARMS == "off":
        return []
    if ALARMS.isdigit():
        return [-int(ALARMS) * 60]
    start_ts = nsdate_to_ts(event.startDate())
    offsets = set()
    for alarm in event.alarms() or []:
        absolute = alarm.absoluteDate()
        if absolute is not None:
            offsets.add(nsdate_to_ts(absolute) - start_ts)
        else:
            offsets.add(int(round(float(alarm.relativeOffset()))))
    return sorted(offsets)


def pick_availability(event, cal):
    """Занятость (занят/свободен/под вопросом) для копии; None — календарь её не поддерживает."""
    avail = int(event.availability())
    if avail < 0:
        return None
    mask = int(cal.supportedEventAvailabilities())
    return avail if mask & (1 << avail) else None


def calc_fp(title, location, notes, url_str, start_ts, end_ts, all_day, alarms, avail):
    return short_hash(
        title or "",
        location or "",
        (notes or "").strip(),
        url_str or "",
        str(start_ts),
        str(end_ts),
        "1" if all_day else "0",
        ",".join(str(a) for a in alarms),
        "" if avail is None else str(avail),
    )


def event_uid(event):
    return str(event.calendarItemExternalIdentifier() or event.eventIdentifier() or "")


def source_key(event):
    """Стабильный ключ события: для обычного — его идентификатор, для вхождения
    повторяющейся серии — идентификатор плюс исходная дата вхождения. Перенос
    встречи ключ не меняет, поэтому на телефоне он выглядит как правка."""
    uid = event_uid(event)
    if event.hasRecurrenceRules() or event.isDetached():
        anchor = event.occurrenceDate() or event.startDate()
        return short_hash(uid, str(nsdate_to_ts(anchor)))
    return short_hash(uid)


def legacy_key(event):
    """Ключ прежних версий (идентификатор + время начала) — чтобы подхватить их копии."""
    return short_hash(event_uid(event), str(nsdate_to_ts(event.startDate())))


def compose_notes(notes, key, fp):
    body = (notes or "").strip()
    tag = "%s %s %s" % (MARKER, key, fp)
    return (body + "\n\n" + tag) if body else tag


def parse_marker(notes):
    """Берёт последний маркер — тело события могло содержать похожий текст."""
    if not notes:
        return None
    found = list(MARKER_RE.finditer(notes))
    if not found:
        return None
    m = found[-1]
    return m.group(1), m.group(2)


def drifted(dst_event, src_event, title, location):
    """Правил ли кто-то копию вручную (например, с телефона). Возвращает, что именно."""
    if (dst_event.title() or "").strip() != (title or ""):
        return "тему"
    if (dst_event.location() or "").strip() != (location or ""):
        return "место"
    if src_event.isAllDay() or dst_event.isAllDay():
        return None  # EventKit нормализует даты суточных событий
    if nsdate_to_ts(dst_event.startDate()) != nsdate_to_ts(src_event.startDate()):
        return "время"
    if nsdate_to_ts(dst_event.endDate()) != nsdate_to_ts(src_event.endDate()):
        return "время"
    return None


def declined_by_me(event):
    """Отклонил ли пользователь это приглашение."""
    for a in event.attendees() or []:
        if a.isCurrentUser() and int(a.participantStatus()) == EK_PARTICIPANT_DECLINED:
            return True
    return False


def apply_payload(
    dst_event, src_event, title, location, notes, url_str, alarms, avail, key, fp, cal
):
    dst_event.setCalendar_(cal)
    dst_event.setTitle_(title)
    dst_event.setAllDay_(src_event.isAllDay())
    dst_event.setStartDate_(src_event.startDate())
    dst_event.setEndDate_(src_event.endDate())
    tz = src_event.timeZone()
    if tz is not None:
        dst_event.setTimeZone_(tz)
    dst_event.setLocation_(location)
    dst_event.setNotes_(compose_notes(notes, key, fp))
    dst_event.setURL_(NSURL.URLWithString_(url_str) if url_str else None)
    dst_event.setAlarms_(
        [EventKit.EKAlarm.alarmWithRelativeOffset_(float(o)) for o in alarms] or None
    )
    if avail is not None:
        dst_event.setAvailability_(avail)


# ------------------------------------------------------------------------ main


def main():
    check_config()

    store = EventKit.EKEventStore.alloc().init()
    if not request_access(store):
        die(
            "нет доступа к календарям. Разрешите его в «Системные настройки → "
            "Конфиденциальность и безопасность → Календари» для этого приложения "
            "(в списке оно называется так же, как файл .app в Finder)."
        )

    calendars = list(store.calendarsForEntityType_(EK_ENTITY_EVENT) or [])
    src_cal = pick_source(calendars)
    dst_cal = pick_destination(calendars)
    if src_cal.calendarIdentifier() == dst_cal.calendarIdentifier():
        die("источник и приёмник — один и тот же календарь")
    if not dst_cal.allowsContentModifications():
        die("целевой календарь «%s» доступен только для чтения" % DST_CALENDAR)

    start = NSDate.dateWithTimeIntervalSinceNow_(-DAYS_BACK * 86400)
    end = NSDate.dateWithTimeIntervalSinceNow_(DAYS_AHEAD * 86400)
    dst_end = NSDate.dateWithTimeIntervalSinceNow_(
        max(DAYS_AHEAD, DST_LOOKAHEAD_DAYS) * 86400
    )

    src_pred = store.predicateForEventsWithStartDate_endDate_calendars_(
        start, end, [src_cal]
    )
    src_events = list(store.eventsMatchingPredicate_(src_pred) or [])

    dst_pred = store.predicateForEventsWithStartDate_endDate_calendars_(
        start, dst_end, [dst_cal]
    )
    dst_events = list(store.eventsMatchingPredicate_(dst_pred) or [])

    log(
        "источник «%s» (%s): %d событий; приёмник «%s» (%s): %d событий"
        % (
            SRC_CALENDAR, account_of(src_cal), len(src_events),
            DST_CALENDAR, account_of(dst_cal), len(dst_events),
        )
    )

    if not src_events and GUARD_EMPTY_SOURCE and dst_events:
        skip("источник пуст, а копии есть — вероятно, нет VPN. Ничего не трогаю.")

    existing = {}
    orphans = []
    for ev in dst_events:
        parsed = parse_marker(ev.notes())
        if parsed is None:
            orphans.append(ev)
            continue
        key, fp = parsed
        if key in existing:
            orphans.append(ev)  # дубликат
            continue
        existing[key] = (ev, fp)

    created = updated = skipped = removed = failed = declined = 0
    seen = set()

    for ev in src_events:
        if ev.status() == EK_STATUS_CANCELED:
            continue
        if SKIP_DECLINED and declined_by_me(ev):
            declined += 1
            continue
        key = source_key(ev)
        if key in seen:
            continue
        seen.add(key)

        title, location, notes, url_str = build_payload(ev)
        alarms = alarm_offsets(ev)
        avail = pick_availability(ev, dst_cal)
        fp = calc_fp(
            title,
            location,
            notes,
            url_str,
            nsdate_to_ts(ev.startDate()),
            nsdate_to_ts(ev.endDate()),
            ev.isAllDay(),
            alarms,
            avail,
        )

        entry = existing.get(key)
        if entry is None:
            # Копия, созданная прежней версией скрипта (ключ по времени начала):
            # перепривязываем её к новому ключу вместо удаления и пересоздания.
            old_key = legacy_key(ev)
            if old_key != key and old_key in existing:
                entry = (existing.pop(old_key)[0], None)
                existing[key] = entry

        if entry is not None:
            dst_ev, old_fp = entry
            why = drifted(dst_ev, ev, title, location)
            if old_fp == fp and why is None:
                skipped += 1
                continue
            if why:
                log("копию «%s» правили вручную (%s) — возвращаю значения из источника" % (title, why))
            is_new = False
        else:
            dst_ev = EventKit.EKEvent.eventWithEventStore_(store)
            is_new = True

        apply_payload(
            dst_ev, ev, title, location, notes, url_str, alarms, avail, key, fp, dst_cal
        )
        ok, err = store.saveEvent_span_commit_error_(
            dst_ev, EK_SPAN_THIS_EVENT, False, None
        )
        if ok:
            created += 1 if is_new else 0
            updated += 0 if is_new else 1
        else:
            failed += 1
            log("не удалось сохранить «%s»: %s" % (title, err))

    for key, (dst_ev, _fp) in existing.items():
        if key in seen:
            continue
        ok, err = store.removeEvent_span_commit_error_(
            dst_ev, EK_SPAN_THIS_EVENT, False, None
        )
        if ok:
            removed += 1
        else:
            failed += 1
            log("не удалось удалить копию: %s" % err)

    series_done = set()
    for dst_ev in orphans:
        span = EK_SPAN_THIS_EVENT
        if dst_ev.hasRecurrenceRules():
            # повторяющуюся серию удаляем один раз целиком, а не по вхождениям
            uid = event_uid(dst_ev)
            if uid in series_done:
                continue
            series_done.add(uid)
            span = EK_SPAN_FUTURE_EVENTS
        ok, err = store.removeEvent_span_commit_error_(dst_ev, span, False, None)
        if ok:
            removed += 1
        else:
            failed += 1
            log("не удалось удалить лишнее событие: %s" % err)

    ok, err = store.commit_(None)
    if not ok:
        die("не удалось сохранить изменения: %s" % err)

    log(
        "готово: создано %d, обновлено %d, без изменений %d, удалено %d, "
        "отклонённых пропущено %d, ошибок %d"
        % (created, updated, skipped, removed, declined, failed)
    )


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:  # pragma: no cover
        import traceback

        log("необработанная ошибка: %s" % exc)
        traceback.print_exc()
        sys.exit(1)
