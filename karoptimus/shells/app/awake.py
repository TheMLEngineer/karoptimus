"""Keeps a phone at work. A computer needs none of this, so there it does nothing.

While something runs, the screen stays on. A download may also go on behind other apps, and for that Android wants a
service with a notification. A run of tests gets no such service on purpose: Android slows down what isn't on the
screen, and the speeds would be wrong. See `Control.left_the_screen`.
"""

import flet as ft

from karoptimus.adapters import here
from karoptimus.shells.app.library import Library
from karoptimus.shells.app.state import Working

NOTICE = 1      # the number of our only notification


class Awake:
    def __init__(self, on: bool = here.NAME == "android"):
        self._on, self._screen, self._service = on, False, False
        self._lock = ft.Wakelock() if on else None
        self._notices = None
        if on:
            import flet_notifications
            self._kinds = [flet_notifications.AndroidForegroundServiceType.DATA_SYNC]
            self._notices = flet_notifications.Notifications()

    async def follow(self, working: Working | None, library: Library) -> None:
        """Called again and again. It only acts when something has begun or ended."""
        if not self._on:
            return
        order = next((one for one in library.queue if one.now), None)
        screen, service = working is not None or library.active, library.active and not library.paused
        if screen != self._screen:
            self._screen = screen
            await (self._lock.enable() if screen else self._lock.disable())
        if service != self._service:
            self._service = service
            if service:
                await self._notices.start_foreground_service(NOTICE, title="KarOptimus", service_types=self._kinds,
                                                             body=f"Getting {order.title if order else 'a model'}")
            else:
                await self._notices.stop_foreground_service()
