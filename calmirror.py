#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CalMirror — одностороннее зеркало календаря на macOS.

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
    raw = os.environ.get(name, "")
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return default


# Имя исходного календаря — ровно как он подписан в приложении «Календарь».
SRC_CALENDAR = os.environ.get("CALMIRROR_SRC", "Календарь")

# Имя целевого календаря. Должен быть создан вручную в аккаунте iCloud.
DST_CALENDAR = os.environ.get("CALMIRROR_DST", "Calendar_Name")

# Окно синхронизации в днях.
DAYS_BACK = env_int("CALMIRROR_DAYS_BACK", 30)
DAYS_AHEAD = env_int("CALMIRROR_DAYS_AHEAD", 30)

# Что копировать: "full" — всё (описание, место, участники, ссылка),
# "light" — только название, время и ссылка, "busy" — только блоки занятости.
DETAIL = os.environ.get("CALMIRROR_DETAIL", "full")

# Не удалять копии, если источник вернул ноль событий (защита от обрыва VPN).
GUARD_EMPTY_SOURCE = os.environ.get("CALMIRROR_GUARD_EMPTY", "1") == "1"

MARKER = "⟦calmirror⟧"
MARKER_RE = re.compile(re.escape(MARKER) + r"\s+([0-9a-f]{16})\s+([0-9a-f]{16})")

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
    title = event.title() or "(без названия)"
    url_str = url_string(event)

    if DETAIL == "busy":
        return ("Занято", None, "", "")
    if DETAIL == "light":
        return (title, None, "", url_str)

    location = event.location() or None
    chunks = []
    notes = event.notes()
    if notes:
        chunks.append(notes.strip())
    people = participants_block(event)
    if people:
        chunks.append(people)
    return (title, location, "\n\n".join(chunks), url_str)


def calc_fp(title, location, notes, url_str, start_ts, end_ts, all_day):
    return short_hash(
        title or "",
        location or "",
        (notes or "").strip(),
        url_str or "",
        str(start_ts),
        str(end_ts),
        "1" if all_day else "0",
    )


def source_key(event):
    """Стабильный ключ конкретного вхождения (учитывает повторяющиеся серии)."""
    ext = event.calendarItemExternalIdentifier() or event.eventIdentifier() or ""
    return short_hash(str(ext), str(nsdate_to_ts(event.startDate())))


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


def drifted(dst_event, src_event, title):
    """Правил ли кто-то копию вручную (например, с телефона)."""
    if (dst_event.title() or "") != (title or ""):
        return True
    if src_event.isAllDay() or dst_event.isAllDay():
        return False  # EventKit нормализует даты суточных событий
    if nsdate_to_ts(dst_event.startDate()) != nsdate_to_ts(src_event.startDate()):
        return True
    if nsdate_to_ts(dst_event.endDate()) != nsdate_to_ts(src_event.endDate()):
        return True
    return False


def apply_payload(dst_event, src_event, title, location, notes, url_str, key, fp, cal):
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


# ------------------------------------------------------------------------ main


def main():
    if SRC_CALENDAR.strip() == DST_CALENDAR.strip():
        die(
            "исходный и целевой календари названы одинаково («%s»). "
            "Переименуйте целевой — иначе скрипт сотрёт исходный." % SRC_CALENDAR
        )

    store = EventKit.EKEventStore.alloc().init()
    if not request_access(store):
        die(
            "нет доступа к календарям. Разрешите его в «Системные настройки → "
            "Конфиденциальность и безопасность → Календари» для CalMirror."
        )

    calendars = store.calendarsForEntityType_(EK_ENTITY_EVENT) or []
    by_title = {}
    for c in calendars:
        by_title.setdefault(c.title(), []).append(c)

    available = ", ".join(sorted(by_title)) or "(ни одного)"

    if SRC_CALENDAR not in by_title:
        skip(
            "исходный календарь «%s» сейчас недоступен — вероятно, нет VPN "
            "или аккаунт отключён. Доступные: %s" % (SRC_CALENDAR, available)
        )
    if DST_CALENDAR not in by_title:
        die(
            "целевой календарь «%s» не найден. Создайте его в приложении "
            "«Календарь» в аккаунте iCloud. Доступные: %s"
            % (DST_CALENDAR, available)
        )

    src_cals = by_title[SRC_CALENDAR]
    dst_cals = by_title[DST_CALENDAR]
    if len(src_cals) > 1:
        die(
            "календарей с именем «%s» несколько (в разных аккаунтах) — "
            "переименуйте лишние, иначе в iCloud утекут чужие события"
            % SRC_CALENDAR
        )
    if len(dst_cals) > 1:
        die("календарей с именем «%s» несколько — переименуйте лишние" % DST_CALENDAR)

    src_cal = src_cals[0]
    dst_cal = dst_cals[0]
    if src_cal.calendarIdentifier() == dst_cal.calendarIdentifier():
        die("источник и приёмник — один и тот же календарь")
    if not dst_cal.allowsContentModifications():
        die("целевой календарь «%s» доступен только для чтения" % DST_CALENDAR)

    start = NSDate.dateWithTimeIntervalSinceNow_(-DAYS_BACK * 86400)
    end = NSDate.dateWithTimeIntervalSinceNow_(DAYS_AHEAD * 86400)

    src_pred = store.predicateForEventsWithStartDate_endDate_calendars_(
        start, end, [src_cal]
    )
    src_events = list(store.eventsMatchingPredicate_(src_pred) or [])

    dst_pred = store.predicateForEventsWithStartDate_endDate_calendars_(
        start, end, [dst_cal]
    )
    dst_events = list(store.eventsMatchingPredicate_(dst_pred) or [])

    log(
        "источник «%s»: %d событий; приёмник «%s»: %d событий"
        % (SRC_CALENDAR, len(src_events), DST_CALENDAR, len(dst_events))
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

    created = updated = skipped = failed = 0
    seen = set()

    for ev in src_events:
        if ev.status() == EK_STATUS_CANCELED:
            continue
        key = source_key(ev)
        if key in seen:
            continue
        seen.add(key)

        title, location, notes, url_str = build_payload(ev)
        fp = calc_fp(
            title,
            location,
            notes,
            url_str,
            nsdate_to_ts(ev.startDate()),
            nsdate_to_ts(ev.endDate()),
            ev.isAllDay(),
        )

        if key in existing:
            dst_ev, old_fp = existing[key]
            if old_fp == fp and not drifted(dst_ev, ev, title):
                skipped += 1
                continue
            is_new = False
        else:
            dst_ev = EventKit.EKEvent.eventWithEventStore_(store)
            is_new = True

        apply_payload(dst_ev, ev, title, location, notes, url_str, key, fp, dst_cal)
        ok, err = store.saveEvent_span_commit_error_(
            dst_ev, EK_SPAN_THIS_EVENT, False, None
        )
        if ok:
            created += 1 if is_new else 0
            updated += 0 if is_new else 1
        else:
            failed += 1
            log("не удалось сохранить «%s»: %s" % (title, err))

    removed = 0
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

    for dst_ev in orphans:
        span = EK_SPAN_FUTURE_EVENTS if dst_ev.hasRecurrenceRules() else EK_SPAN_THIS_EVENT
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
        "готово: создано %d, обновлено %d, без изменений %d, удалено %d, ошибок %d"
        % (created, updated, skipped, removed, failed)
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
