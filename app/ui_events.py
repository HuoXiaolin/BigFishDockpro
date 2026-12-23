"""Share one Qt-to-Python dispatch for application-wide UI observers."""
from PyQt5 import sip
from PyQt5.QtCore import QObject


class _Events(QObject):
    def __init__(self, app):
        super().__init__(app)
        self.by_type = {}

    def eventFilter(self, target, event):
        # Building a settings page produces thousands of layout, style and
        # child events. Only enter the observers that need this event type.
        for observer in self.by_type.get(event.type(), ()):
            if not sip.isdeleted(observer) and observer.eventFilter(target, event):
                return True
        return False


def observe(app, observer, types):
    events = getattr(app, '_dock_events', None)
    if events is None:
        events = app._dock_events = _Events(app)
        app.installEventFilter(events)
    # As in Qt, the most recently installed filter runs first. Replace
    # tuples so closing an observer during dispatch never mutates the walk.
    for kind in types:
        old = events.by_type.get(kind, ())
        events.by_type[kind] = (observer,) + tuple(item for item in old if item is not observer)


def unobserve(app, observer):
    events = getattr(app, '_dock_events', None)
    if events is not None:
        for kind, old in events.by_type.items():
            events.by_type[kind] = tuple(item for item in old if item is not observer)
