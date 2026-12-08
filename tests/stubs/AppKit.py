# -*- coding: utf-8 -*-
"""Минимальная заглушка AppKit для офлайн-тестов menubar.py без PyObjC."""


class _AllocInit:
    @classmethod
    def alloc(cls):
        return cls()

    def init(self):
        return self


class NSApplication:
    @classmethod
    def sharedApplication(cls):
        return cls()

    def setActivationPolicy_(self, _policy):
        pass

    def setApplicationIconImage_(self, _image):
        pass


NSApplicationActivationPolicyAccessory = 1
NSFontAttributeName = "NSFont"
NSParagraphStyleAttributeName = "NSParagraphStyle"
NSLineBreakByWordWrapping = 0


class NSFont:
    @classmethod
    def menuFontOfSize_(cls, size):
        return ("menuFont", size)

    @classmethod
    def systemFontOfSize_(cls, size):
        return ("systemFont", size)


class NSMutableParagraphStyle(_AllocInit):
    def __init__(self):
        self.mode = None

    def setLineBreakMode_(self, mode):
        self.mode = mode


class _Size:
    def __init__(self, width, height):
        self.width = width
        self.height = height


class NSAttributedString(_AllocInit):
    def __init__(self):
        self.text = ""
        self.attrs = {}

    def initWithString_attributes_(self, text, attrs):
        self.text = text
        self.attrs = attrs
        return self

    def size(self):
        return _Size(10, 10)

    def drawAtPoint_(self, _pt):
        pass


class _PngData:
    def writeToFile_atomically_(self, _path, _atomic):
        return True


class NSBitmapImageRep:
    @classmethod
    def imageRepWithData_(cls, _data):
        return cls()

    def representationUsingType_properties_(self, _ftype, _props):
        return _PngData()


class NSImage(_AllocInit):
    @classmethod
    def imageWithSystemSymbolName_accessibilityDescription_(cls, _name, _desc):
        return None

    def initWithSize_(self, _size):
        return self

    def lockFocus(self):
        pass

    def unlockFocus(self):
        pass

    def drawInRect_(self, _rect):
        pass

    def TIFFRepresentation(self):
        return b""
