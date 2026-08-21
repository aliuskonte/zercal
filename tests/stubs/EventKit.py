# -*- coding: utf-8 -*-
"""Подменный EventKit для проверок без доступа к календарям.

Повторяет ту часть интерфейса PyObjC, которой пользуется calmirror.py:
хранилище, календари с аккаунтами, события с геттерами и сеттерами, участники,
напоминания. Это не эмуляция EventKit, а стенд для проверки логики выбора
календарей и сравнения событий.
"""
import itertools

_ids = itertools.count(1)

# Проверка кладёт сюда своё хранилище; EKEventStore.alloc().init() вернёт его.
CURRENT_STORE = None


class _Alloc:
    def init(self):
        return CURRENT_STORE


class EKEventStore:
    @classmethod
    def alloc(cls):
        return _Alloc()


class EKSource:
    """Аккаунт: название и тип (0 — локальный, 1 — Exchange, 2 — CalDAV/iCloud)."""

    def __init__(self, title, source_type):
        self._title = title
        self._type = source_type

    def title(self):
        return self._title

    def sourceType(self):
        return self._type


class EKCalendar:
    def __init__(self, title, source, writable=True, avail_mask=0b1111):
        self._title = title
        self._source = source
        self._writable = writable
        self._mask = avail_mask
        self._id = "cal-%d" % next(_ids)

    def title(self):
        return self._title

    def source(self):
        return self._source

    def calendarIdentifier(self):
        return self._id

    def allowsContentModifications(self):
        return self._writable

    def supportedEventAvailabilities(self):
        return self._mask

    def __repr__(self):
        return "Cal(%s/%s)" % (self._title, self._source.title())


class EKParticipant:
    def __init__(self, name, status=1, current=False, url=None):
        self._name = name
        self._status = status
        self._current = current
        self._url = url

    def name(self):
        return self._name

    def URL(self):
        return self._url

    def isCurrentUser(self):
        return self._current

    def participantStatus(self):
        return self._status


class EKAlarm:
    def __init__(self, offset=None, absolute=None):
        self._offset = offset
        self._absolute = absolute

    @classmethod
    def alarmWithRelativeOffset_(cls, offset):
        return cls(offset=offset)

    @classmethod
    def alarmWithAbsoluteDate_(cls, date):
        return cls(absolute=date)

    def relativeOffset(self):
        return self._offset if self._offset is not None else 0.0

    def absoluteDate(self):
        return self._absolute


class EKEvent:
    """Событие: все поля в словаре f, геттеры/сеттеры — как у PyObjC."""

    def __init__(self, store=None, **fields):
        self._store = store
        self._id = "ev-%d" % next(_ids)
        self.f = dict(
            title=None, location=None, notes=None, URL=None, startDate=None,
            endDate=None, allDay=False, timeZone=None, calendar=None, alarms=None,
            availability=-1, status=0, attendees=None, organizer=None, ext=None,
            recurring=False, detached=False, occurrenceDate=None,
        )
        self.f.update(fields)

    @classmethod
    def eventWithEventStore_(cls, store):
        return cls(store)

    def title(self): return self.f["title"]
    def location(self): return self.f["location"]
    def notes(self): return self.f["notes"]
    def URL(self): return self.f["URL"]
    def startDate(self): return self.f["startDate"]
    def endDate(self): return self.f["endDate"]
    def isAllDay(self): return self.f["allDay"]
    def timeZone(self): return self.f["timeZone"]
    def calendar(self): return self.f["calendar"]
    def alarms(self): return self.f["alarms"]
    def availability(self): return self.f["availability"]
    def status(self): return self.f["status"]
    def attendees(self): return self.f["attendees"]
    def organizer(self): return self.f["organizer"]
    def calendarItemExternalIdentifier(self): return self.f["ext"]
    def eventIdentifier(self): return self._id
    def hasRecurrenceRules(self): return self.f["recurring"]
    def isDetached(self): return self.f["detached"]
    def occurrenceDate(self): return self.f["occurrenceDate"]

    def setCalendar_(self, v): self.f["calendar"] = v
    def setTitle_(self, v): self.f["title"] = v
    def setAllDay_(self, v): self.f["allDay"] = v
    def setStartDate_(self, v): self.f["startDate"] = v
    def setEndDate_(self, v): self.f["endDate"] = v
    def setTimeZone_(self, v): self.f["timeZone"] = v
    def setLocation_(self, v): self.f["location"] = v
    def setNotes_(self, v): self.f["notes"] = v
    def setURL_(self, v): self.f["URL"] = v
    def setAlarms_(self, v): self.f["alarms"] = v
    def setAvailability_(self, v): self.f["availability"] = v

    def __repr__(self):
        return "Ev(%s @%s)" % (self.f["title"], self.f["calendar"])


class FakeStore:
    """Хранилище: календари и события; выборка по окну и календарю, сохранение, удаление."""

    def __init__(self, calendars, events):
        self.calendars = list(calendars)
        self.events = list(events)
        self.saved = []
        self.removed = []
        self.committed = False

    def requestFullAccessToEventsWithCompletion_(self, handler):
        handler(True, None)

    def calendarsForEntityType_(self, entity_type):
        return list(self.calendars)

    def predicateForEventsWithStartDate_endDate_calendars_(self, start, end, calendars):
        return (start.timeIntervalSince1970(), end.timeIntervalSince1970(), list(calendars))

    def eventsMatchingPredicate_(self, predicate):
        start, end, calendars = predicate
        found = [
            e for e in self.events
            if e.calendar() in calendars
            and e.startDate().timeIntervalSince1970() < end
            and e.endDate().timeIntervalSince1970() > start
        ]
        return sorted(found, key=lambda e: e.startDate().timeIntervalSince1970())

    def saveEvent_span_commit_error_(self, event, span, commit, error):
        if event not in self.events:
            self.events.append(event)
        self.saved.append((event, span))
        return (True, None)

    def removeEvent_span_commit_error_(self, event, span, commit, error):
        if event not in self.events:
            return (False, "нет такого события")
        victims = [event]
        if span == 1 and event.calendarItemExternalIdentifier():
            # «это и будущие» — вся серия с тем же идентификатором в том же календаре
            victims = [
                e for e in self.events
                if e.calendar() is event.calendar()
                and e.calendarItemExternalIdentifier() == event.calendarItemExternalIdentifier()
            ]
        for victim in victims:
            self.events.remove(victim)
        self.removed.append((event, span))
        return (True, None)

    def commit_(self, error):
        self.committed = True
        return (True, None)
