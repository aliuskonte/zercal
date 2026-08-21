# -*- coding: utf-8 -*-
"""Подменный Foundation — ровно то, что использует calmirror.py."""
import time as _time


class NSDate:
    def __init__(self, ts):
        self.ts = float(ts)

    @classmethod
    def dateWithTimeIntervalSinceNow_(cls, seconds):
        return cls(_time.time() + seconds)

    def timeIntervalSince1970(self):
        return self.ts

    def __repr__(self):
        return "NSDate(%s)" % self.ts


class _RunLoop:
    def runMode_beforeDate_(self, mode, date):
        pass


class NSRunLoop:
    @classmethod
    def currentRunLoop(cls):
        return _RunLoop()


NSDefaultRunLoopMode = "kCFRunLoopDefaultMode"


class NSURL:
    def __init__(self, s):
        self.s = s

    @classmethod
    def URLWithString_(cls, s):
        return cls(s) if s else None

    def absoluteString(self):
        return self.s
