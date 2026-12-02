"""Screens: each holds its state and handles button events; app.renderer draws it."""

from __future__ import annotations

from typing import TYPE_CHECKING, Callable, Optional

from PIL import Image

from . import exif, ui
from .buttons import LONG, PRESS, REPEAT, ButtonEvent
from .exposure import MODE_PARAMS
from .menu import TABS, Action, Choice, Section, quick_tiles, visible
from .storage import Entry

if TYPE_CHECKING:
    from .app import App


class Screen:
    wants_preview = False
    # Screens without a live picture are redrawn after a button press and
    # otherwise at most this often (toasts, busy dots, status changes).
    refresh_s = 0.25

    def __init__(self, app: "App"):
        self.app = app

    def on_button(self, ev: ButtonEvent) -> None:
        pass

    def tick(self, now: float) -> None:
        pass

    RENDER = ""  # name of the renderer method that draws this screen

    def render(self) -> Image.Image:
        return getattr(self.app.renderer, self.RENDER)(self)


def _moves(ev: ButtonEvent) -> int:
    """A/B as up/down in lists: press, long and repeat all move."""
    if ev.button == "A":
        return -1
    if ev.button == "B":
        return 1
    return 0


# ---------------------------------------------------------------------------
class LiveView(Screen):
    """Live view.

    Normally A opens the quick menu (hold A: full menu) and B runs the function button. Pressing Y starts
    adjusting: the mode's values are highlighted one at a time (Y moves on, past
    the last one adjusting ends) and A/B step the highlighted value up/down.
    Adjusting also ends after ADJUST_TIMEOUT_S without a press, or with X.
    """

    RENDER = "live"

    wants_preview = True
    ADJUST_TIMEOUT_S = 5.0

    def __init__(self, app: "App"):
        super().__init__(app)
        self._param: Optional[str] = None
        self.adjusting = False
        self._adjust_until = 0.0
        self.countdown_until: Optional[float] = None
        self._last_beep = 0
        self._layer = None  # (settings key, frame number, screen-size RGBA overlay)
        self._frame_no = 0

    @property
    def params(self) -> tuple[str, ...]:
        """Values A/B can adjust: the mode's, plus focus in manual-focus mode."""
        ps = MODE_PARAMS.get(self.app.s.mode, ("ev",))
        if self.app.camera.info.has_af and self.app.s.af_mode == "manual":
            ps = ps + ("focus",)
        return ps

    @property
    def selected(self) -> str:
        """Highlighted value; falls back to the mode's first one after a mode change."""
        return self._param if self._param in self.params else self.params[0]

    def _touch(self) -> None:
        self._adjust_until = self.app.now() + self.ADJUST_TIMEOUT_S

    def on_button(self, ev: ButtonEvent) -> None:
        app = self.app
        b, kind = ev.button, ev.kind
        if self.countdown_until is not None:
            if kind == PRESS:  # any press cancels the self-timer
                self.countdown_until = None
                app.toast("Self-timer cancelled")
            return
        if b == "L":  # bonnet stick left: previous value while adjusting, else nothing
            if kind == PRESS and self.adjusting:
                i = self.params.index(self.selected) - 1
                if i < 0:
                    self.adjusting = False
                else:
                    self._param = self.params[i]
                    self._touch()
            return
        if b in "XS":  # X on the HAT Mini, button A ("S") on the bonnet
            self.adjusting = False
            if kind == PRESS:
                if app.timelapse:
                    app.toast("Hold {shutter} to stop timelapse")
                elif app.s.video_mode:
                    app.toggle_recording()
                elif not app.busy:
                    if app.s.self_timer:
                        self.countdown_until = app.now() + app.s.self_timer
                    else:
                        app.take_photo()
            elif kind == LONG:
                if app.double_first is not None:
                    app.cancel_double()
                elif app.camera.recording:
                    pass
                elif app.timelapse:
                    app.stop_timelapse()
                elif not app.busy:
                    app.start_timelapse()
        elif b == "Y" and kind == PRESS:
            ps = self.params
            if not self.adjusting:
                self.adjusting, self._param = True, ps[0]
            else:
                i = ps.index(self.selected) + 1
                if i >= len(ps):
                    self.adjusting = False
                else:
                    self._param = ps[i]
            self._touch()
        elif b in "AB" and self.adjusting:
            if kind in (PRESS, LONG, REPEAT):  # hold to keep stepping
                app.step_exposure(self.selected, 1 if b == "A" else -1)
                self._touch()
        elif b in "AB" and kind in (PRESS, LONG):
            if app.timelapse:
                app.toast("Timelapse running")
            elif app.camera.recording:
                app.toast("Recording: {shutter} stops")
            elif b == "A":
                app.open(MenuView(app) if kind == LONG else QuickMenuView(app))
            else:
                app.run_function(long=kind == LONG)

    def tick(self, now: float) -> None:
        if self.adjusting and now >= self._adjust_until:
            self.adjusting = False
        if self.countdown_until is None:
            return
        remaining = self.countdown_until - now
        if remaining <= 0:
            self.countdown_until = None
            self.app.take_photo()
        elif int(remaining) != self._last_beep:
            self._last_beep = int(remaining)
            self.app.led((1, 0.5, 0), 0.15)



# ---------------------------------------------------------------------------
class ReviewView(Screen):
    """Shows the photo just taken for a moment."""

    RENDER = "review"

    SECONDS = 1.5

    def __init__(self, app: "App", thumb: Image.Image, name: str):
        super().__init__(app)
        self.thumb, self.name = thumb, name
        self.until = app.now() + self.SECONDS

    def on_button(self, ev: ButtonEvent) -> None:
        if ev.kind == PRESS:
            self.app.back_to_live()

    def tick(self, now: float) -> None:
        if now >= self.until:
            self.app.back_to_live()


# ---------------------------------------------------------------------------
def _at_ends(choice: Choice, value) -> tuple[bool, bool]:
    """(no previous option, no next option) for the current value."""
    values = [v for v, _ in choice.options]
    i = values.index(value) if value in values else 0
    return i == 0, i == len(values) - 1


def _step_option(choice: Choice, value, direction: int):
    """Next/previous option value, stopping at the ends."""
    values = [v for v, _ in choice.options]
    i = values.index(value) if value in values else 0
    return values[max(0, min(len(values) - 1, i + direction))]


class MenuView(Screen):
    """Tabbed main menu.

    A/B move through the items; moving past the end of a tab continues into the
    next one, holding A/B jumps a whole tab. Y on a setting changes it in place
    (◀ value ▶, A/B step, Y keeps, X cancels); On/Off settings toggle; long lists
    open a picker. Y on an action runs it, on a section opens its page.
    X goes back (page → tab → live view). The position is remembered.
    """

    RENDER = "menu"

    def __init__(self, app: "App"):
        super().__init__(app)
        self.tab, self.row = app.menu_pos
        self.row = max(0, min(self.row, len(self._tab_items(self.tab)) - 1))
        self.page: Optional[Section] = None
        self.page_row = 0
        self.editing: Optional[Choice] = None
        self._orig = None
        self.picker: Optional[Choice] = None
        self.picker_row = 0

    # ---- state helpers ----
    @property
    def items(self) -> list:
        return self.page.items if self.page else self._tab_items(self.tab)

    def _tab_items(self, tab: int) -> list:
        return visible(TABS[tab].items, self.app.renderer.unsupported)

    @property
    def index(self) -> int:
        return self.page_row if self.page else self.row

    @property
    def current(self):
        return self.items[self.index]

    def _remember(self) -> None:
        self.app.menu_pos = (self.tab, self.row)

    def _move(self, d: int) -> None:
        if self.page:
            self.page_row = (self.page_row + d) % len(self.page.items)
            return
        self.row += d
        if self.row < 0:
            self.tab = (self.tab - 1) % len(TABS)
            self.row = len(self._tab_items(self.tab)) - 1
        elif self.row >= len(self._tab_items(self.tab)):
            self.tab = (self.tab + 1) % len(TABS)
            self.row = 0
        self._remember()

    def _jump_tab(self, d: int) -> None:
        if self.page:
            return
        self.tab, self.row = (self.tab + d) % len(TABS), 0
        self._remember()

    # ---- buttons ----
    def on_button(self, ev: ButtonEvent) -> None:
        app, b, kind = self.app, ev.button, ev.kind
        if self.picker is not None:
            if b in "AB":
                self.picker_row = (self.picker_row + _moves(ev)) % len(self.picker.options)
            elif kind == PRESS and b == "Y":
                app.set_setting(self.picker.key, self.picker.options[self.picker_row][0])
                self.picker = None
            elif kind == PRESS and b == "X":
                self.picker = None
            return
        if self.editing is not None:
            c = self.editing
            if b in "AB":
                app.set_setting(c.key, _step_option(c, getattr(app.s, c.key), -1 if b == "A" else 1))
            elif kind == PRESS and b == "Y":
                self.editing = None
            elif kind == PRESS and b == "X":  # cancel: back to the value before editing
                app.set_setting(c.key, self._orig)
                self.editing = None
            return
        if b in "AB":
            if kind == LONG:
                self._jump_tab(-1 if b == "A" else 1)
            elif kind == PRESS:
                self._move(-1 if b == "A" else 1)
            return
        if kind != PRESS:
            return
        if b == "X":
            if self.page:
                self.page = None
            else:
                app.back_to_live()
            return
        # Y
        item = self.current
        if isinstance(item, Section):
            self.page, self.page_row = item, 0
        elif isinstance(item, Action):
            app.run_action(item.action)
        elif isinstance(item, Choice):
            value = getattr(app.s, item.key)
            if item.is_toggle:
                app.set_setting(item.key, not value)
            elif item.uses_picker:
                self.picker = item
                values = [v for v, _ in item.options]
                self.picker_row = values.index(value) if value in values else 0
            else:
                self.editing, self._orig = item, value

    # ---- drawing ----





class QuickMenuView(Screen):
    """Eight tiles over the live view; Y changes the highlighted one in place."""

    RENDER = "quick"

    wants_preview = True
    COLS, TILE_W, TILE_H, TOP = 4, 80, 50, 120

    def __init__(self, app: "App"):
        super().__init__(app)
        self.index = min(app.quick_pos, len(self.tiles) - 1)
        self.editing = False
        self._orig = None

    @property
    def choice(self) -> Choice:
        return self.tiles[self.index]

    @property
    def tiles(self) -> list[Choice]:
        return quick_tiles(self.app.renderer.unsupported)

    def on_button(self, ev: ButtonEvent) -> None:
        app, b, kind = self.app, ev.button, ev.kind
        if self.editing:
            c = self.choice
            if b in "AB":
                app.set_setting(c.key, _step_option(c, getattr(app.s, c.key), -1 if b == "A" else 1))
            elif kind == PRESS and b == "Y":
                self.editing = False
            elif kind == PRESS and b == "X":
                app.set_setting(c.key, self._orig)
                self.editing = False
            return
        if b == "A" and kind == LONG:
            app.open(MenuView(app))
        elif b in "AB" and kind in (PRESS, REPEAT):
            self.index = (self.index + (-1 if b == "A" else 1)) % len(self.tiles)
            app.quick_pos = self.index
        elif kind == PRESS and b == "Y":
            self.editing, self._orig = True, getattr(app.s, self.choice.key)
        elif kind == PRESS and b == "X":
            app.back_to_live()



# ---------------------------------------------------------------------------
class PlaybackView(Screen):
    """A/B: previous/next. Y: cycle the information shown (basic → details with
    histogram → none); on a video or timelapse with an MP4, Y plays/pauses and
    A/B skip 5 s while it plays. Hold Y: delete. X: stop the video, or back."""

    RENDER = "playback"

    SKIP_S = 5.0

    INFO_MODES = ("basic", "details", "none")

    def __init__(self, app: "App"):
        super().__init__(app)
        self.entries: list[Entry] = app.storage.entries()
        self.index = 0
        self.info_mode = 0
        self._cache: tuple = (None, None, None)  # (key, image, info)
        self._durations: dict = {}
        self.player = None

    def stop_video(self) -> None:
        if self.player is not None:
            self.player.close()
            self.player = None

    def reload(self) -> None:
        self.stop_video()
        current = self.entries[self.index].key if self.entries else None
        self.entries = self.app.storage.entries()
        keys = [e.key for e in self.entries]
        self.index = keys.index(current) if current in keys else min(self.index, max(0, len(keys) - 1))
        self._cache = (None, None, None)

    def _load(self) -> tuple[Optional[Image.Image], dict]:
        if not self.entries:
            return None, {}
        entry = self.entries[self.index]
        key = entry.path
        if self._cache[0] == key:
            return self._cache[1], self._cache[2]
        try:
            with Image.open(entry.path) as im:
                info = exif.read(im)
                info["size"] = im.size
                im.draft("RGB", self.app.renderer.size)  # fast reduced-size JPEG decode
                img = ui.fit(im.convert("RGB"), self.app.renderer.size).convert("RGB")
            if not entry.is_video:
                info["bytes"] = entry.path.stat().st_size
        except (OSError, ValueError):
            img, info = None, {"error": True}
        self._cache = (key, img, info)
        return img, info

    def _duration(self, entry: Entry) -> Optional[float]:
        if entry.video is None:
            return None
        if entry.video not in self._durations:
            from . import video

            self._durations[entry.video] = video.duration_s(entry.video)
        return self._durations[entry.video]

    def on_button(self, ev: ButtonEvent) -> None:
        player = self.player
        if ev.button in "AB" and player is not None and player.playing:
            player.seek(self.SKIP_S * (-1 if ev.button == "A" else 1))
        elif ev.button in "AB" and self.entries:
            self.stop_video()
            self.index = (self.index + _moves(ev)) % len(self.entries)
        elif ev.button == "X" and ev.kind == PRESS:
            if player is not None:
                self.stop_video()
            else:
                self.app.back_to_live()
        elif ev.button == "Y" and self.entries:
            entry = self.entries[self.index]
            if ev.kind == PRESS and entry.video is not None:
                if player is None:
                    from .video import Player

                    self.player = Player(entry.video, self.app.renderer.size)
                else:
                    player.toggle()
            elif ev.kind == PRESS:
                self.info_mode = (self.info_mode + 1) % len(self.INFO_MODES)
            elif ev.kind == LONG:
                self.stop_video()
                if entry.frames > 1:
                    what = f"timelapse ({entry.frames} frames)"
                else:
                    what = entry.path.with_suffix(".mp4").name if entry.is_video else entry.path.name
                self.app.open(ConfirmView(self.app, f"Delete {what}?", "Delete",
                                          lambda: self._delete(entry), back=self))

    @property
    def refresh_s(self) -> float:
        return 0.0 if self.player is not None and self.player.playing else 0.25


    def _delete(self, entry: Entry) -> None:
        if self.app.clip and entry.video == self.app.clip.path:
            self.app.toast("Still recording", ui.RED)
            self.app.open(self)
            return
        self.app.storage.delete(entry)
        self.app.refresh_storage()
        self.reload()
        self.app.toast("Deleted")
        self.app.open(self)

    @staticmethod
    def _bytes(n: int) -> str:
        return f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{n / 1e3:.0f} kB"


    @staticmethod
    def _clock(seconds: Optional[float]) -> str:
        if not seconds:
            return "--:--"
        s = int(round(seconds))
        return f"{s // 60}:{s % 60:02d}"


# ---------------------------------------------------------------------------
class ConfirmView(Screen):
    RENDER = "confirm"

    def __init__(self, app: "App", message: str, verb: str, on_yes: Callable[[], None],
                 back: Optional[Screen] = None):
        super().__init__(app)
        self.message, self.verb, self.on_yes, self.back = message, verb, on_yes, back

    def on_button(self, ev: ButtonEvent) -> None:
        if ev.kind != PRESS:
            return
        if ev.button == "Y":
            self.on_yes()
        elif ev.button == "X":
            if self.back:
                self.app.open(self.back)
            else:
                self.app.back_to_live()



class InfoView(Screen):
    RENDER = "info"

    def __init__(self, app: "App", title: str, lines: list[str], back: Optional[Screen] = None):
        super().__init__(app)
        self.title, self.lines, self.back = title, lines, back
        self.scroll = 0  # first line shown, on displays too small for all of it

    def on_button(self, ev: ButtonEvent) -> None:
        if ev.button in "AB" and ev.kind in (PRESS, LONG, REPEAT):
            self.scroll = max(0, self.scroll + _moves(ev))  # the renderer clamps the end
        elif ev.kind == PRESS and ev.button in "XY":
            if self.back:
                self.app.open(self.back)
            else:
                self.app.back_to_live()



class WelcomeView(Screen):
    """Shown for a moment after turning on."""

    RENDER = "welcome"

    SECONDS = 2.0

    def __init__(self, app: "App"):
        super().__init__(app)
        self.until = app.now() + self.SECONDS

    def on_button(self, ev: ButtonEvent) -> None:
        if ev.kind == PRESS:
            self.app.back_to_live()

    def tick(self, now: float) -> None:
        if now >= self.until:
            self.app.back_to_live()



class ExportView(Screen):
    """USB export: the photo storage is a USB drive on the connected computer."""

    RENDER = "export"

    def on_button(self, ev: ButtonEvent) -> None:
        if ev.kind == PRESS and ev.button == "X":
            self.app.stop_export()



class DateTimeView(Screen):
    """Set the clock: Y moves through year, month, day, hour, minute; A/B change
    the highlighted field (hold to repeat); Y on the last field saves, X cancels."""

    RENDER = "datetime"

    FIELDS = ("year", "month", "day", "hour", "minute")
    NAMES = ("Year", "Month", "Day", "Hour", "Minute")

    def __init__(self, app: "App", back: Optional[Screen] = None):
        super().__init__(app)
        from datetime import datetime

        now = datetime.now()
        self.values = {"year": max(now.year, 2024), "month": now.month, "day": now.day,
                       "hour": now.hour, "minute": now.minute}
        self.field = 0
        self.back = back
        self.synced = app.system.time_synced()

    @staticmethod
    def _days_in(year: int, month: int) -> int:
        import calendar

        return calendar.monthrange(year, month)[1]

    def _bounds(self, name: str) -> tuple[int, int]:
        v = self.values
        return {"year": (2024, 2099), "month": (1, 12),
                "day": (1, self._days_in(v["year"], v["month"])),
                "hour": (0, 23), "minute": (0, 59)}[name]

    def _step(self, d: int) -> None:
        name = self.FIELDS[self.field]
        lo, hi = self._bounds(name)
        v = self.values[name] + d
        self.values[name] = hi if v < lo else lo if v > hi else v  # wraps like a clock
        self.values["day"] = min(self.values["day"], self._bounds("day")[1])  # 31 Jan -> Feb

    def selected_datetime(self):
        from datetime import datetime

        return datetime(**self.values)

    def _leave(self) -> None:
        if self.back:
            self.app.open(self.back)
        else:
            self.app.back_to_live()

    def on_button(self, ev: ButtonEvent) -> None:
        b, kind = ev.button, ev.kind
        if b in "AB" and kind in (PRESS, LONG, REPEAT):
            self._step(-1 if b == "A" else 1)
        elif kind == PRESS and b == "Y":
            if self.field < len(self.FIELDS) - 1:
                self.field += 1
            else:
                self.app.set_clock(self.selected_datetime())
                self._leave()
        elif kind == PRESS and b == "X":
            self._leave()



class ConnectionView(Screen):
    """Wi-Fi status and QR codes for the phone page (A/B switch the code)."""

    RENDER = "connection"

    def __init__(self, app: "App", back: Optional[Screen] = None):
        super().__init__(app)
        self.back = back
        self.page = 0

    def _codes(self) -> list[tuple[str, str]]:
        """(caption, QR text) pages for the current state."""
        app, st = self.app, self.app.network.status
        out = []
        if st.hotspot:
            pw = app.s.hotspot_password
            out.append((f"1. Join {st.ssid}", f"WIFI:T:WPA;S:{st.ssid};P:{pw};;"))
        if app.web_url:
            out.append(("2. Open the camera page" if st.hotspot else "Open on your phone", app.web_url))
        return out

    def on_button(self, ev: ButtonEvent) -> None:
        n = self.app.renderer.connection_pages(self)
        if ev.button in "AB" and ev.kind == PRESS:
            self.page = (self.page + (1 if ev.button == "B" else -1)) % n
        elif ev.kind == PRESS and ev.button in "XY":
            if self.back:
                self.app.open(self.back)
            else:
                self.app.back_to_live()



class BusyView(Screen):
    RENDER = "busy"

    def __init__(self, app: "App", message: str):
        super().__init__(app)
        self.message = message

