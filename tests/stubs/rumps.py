# -*- coding: utf-8 -*-
"""Минимальная заглушка rumps для офлайн-тестов menubar.py."""


class _NativeMenuItem:
    def __init__(self):
        self.attributed_title = None

    def setAttributedTitle_(self, attr_string):
        self.attributed_title = attr_string


class MenuItem:
    def __init__(self, title, callback=None, key=None, icon=None, dimensions=None, template=None):
        self.title = title
        self.callback = callback
        self.state = 0
        self.children = []
        self._menuitem = _NativeMenuItem()

    def add(self, item):
        self.children.append(item)

    def set_callback(self, callback, key=None):
        self.callback = callback


class Timer:
    def __init__(self, callback, interval):
        self.callback = callback
        self.interval = interval
        self.started = False

    def start(self):
        self.started = True


class App:
    def __init__(self, name, title=None, icon=None, template=None, menu=None, quit_button="Quit"):
        self.name = name
        self.title = title
        self.icon = icon
        self.template = template
        self.quit_button = MenuItem(quit_button) if quit_button is not None else None
        self.menu = menu or []

    def run(self):
        pass


class _WindowResponse:
    def __init__(self, clicked=False, text=""):
        self.clicked = clicked
        self.text = text


class Window:
    def __init__(self, message="", title="", default_text="", ok=None, cancel=None, dimensions=(120, 24)):
        self.message = message
        self.title = title
        self.default_text = default_text
        self.ok = ok
        self.cancel = cancel
        self.icon = None

    def run(self):
        return _WindowResponse(False, self.default_text)


def alert(*_args, **_kwargs):
    pass


def notification(*_args, **_kwargs):
    pass
