"""128x64 1-bit drawing for the Adafruit OLED Bonnet.

Layout grid: a 10 px title / status bar at the top (rows 0-9), body rows of
11 px, and a 9 px hint or status line at the bottom (rows 55-63). Text that
doesn't fit is shortened with "…". Hints name the bonnet's joystick:
▲ ▼ move, ● choose, ◀ back.
"""

from __future__ import annotations

import math
import time

from PIL import Image

from .. import filters, ui
from ..exposure import (BRACKETS, BURSTS, NIGHT_FRAMES, format_ev, format_focus, format_iso,
                        format_shutter)
from ..menu import TABS, Choice, Section
from ..screens import _at_ends
from . import Renderer
from .mono import (BLACK, WHITE, blank, centered, cover, cover_rect, dither, fit_text, font,
                   list_window, text_inverted, xor_lines)

W, H = 128, 64
ROW = 11  # body row height
BODY_TOP = 11
FOOT_Y = 55


class BonnetRenderer(Renderer):
    name = "bonnet"
    size = (W, H)
    unsupported = frozenset({"histogram", "peaking", "zebras"})

    # ---- shared pieces ------------------------------------------------------
    def _panel(self, title: str):
        img, d = blank()
        d.rectangle([0, 0, W - 1, 9], fill=WHITE)
        d.text((2, -1), fit_text(d, title, font("small"), W - 4), font=font("small"), fill=BLACK)
        return img, d

    def _footer(self, d, left: str, right: str = "") -> None:
        fs = font("small")
        d.rectangle([0, FOOT_Y, W - 1, H - 1], fill=BLACK)
        right = fit_text(d, right, fs, W - 4)
        rw = ui.text_w(d, right, fs)
        left = fit_text(d, left, fs, max(0, W - rw - 10))
        d.text((1, FOOT_Y - 1), left, font=fs, fill=WHITE)
        d.text((W - 1 - rw, FOOT_Y - 1), right, font=fs, fill=WHITE)

    def _text_lines(self, d, lines: list[str], f, width: int = W - 4) -> list[str]:
        out = []
        for line in lines:
            out.extend(ui.wrap(d, line, f, width) or [""])
        return [fit_text(d, p, f, width) for p in out]  # a single over-long word

    # ---- live view ----------------------------------------------------------
    def live(self, v) -> Image.Image:
        app, s = v.app, v.app.s
        if app.preview_filtered is not None:
            # Full screen: the picture fills 128x64 and the bars overlap it.
            src = cover(app.preview_filtered.convert("RGB"), (W, H))
            if app.double_ghost is not None:
                src = Image.blend(src, cover(app.double_ghost.convert("RGB"), (W, H)), 0.5)
            if app.busy:
                src = src.point(lambda x: x // 3)
            img = src.convert("L").convert("1")
        else:
            img = Image.new("1", (W, H), BLACK)

        # framing aids, drawn by inverting pixels so they show on any picture
        lines = []
        # Guides follow the whole photo, so parts of them may be off screen.
        rect = cover_rect(app.preview_raw.size, (W, H)) if app.preview_raw is not None else (0, 0, W, H)
        x0, y0, x1, y1 = rect
        if s.grid != "off":
            for i in (1, 2):
                x = x0 + (x1 - x0) * i // 3
                y = y0 + (y1 - y0) * i // 3
                lines += [[(x, y0), (x, y1 - 1)], [(x0, y), (x1 - 1, y)]]
            if s.grid == "diagonal":
                lines += [[(x0, y0), (x1 - 1, y1 - 1)], [(x0, y1 - 1), (x1 - 1, y0)]]
        if s.mode == "MOVIE":
            aspect = "native" if app.camera.recording else "16:9"
        else:
            aspect = "native" if s.video_mode else s.aspect
        if aspect != "native" and app.preview_raw is not None:
            cx0, cy0, cx1, cy1 = ui.aspect_crop((x1 - x0, y1 - y0), aspect)
            fx0, fy0, fx1, fy1 = x0 + cx0, y0 + cy0, x0 + cx1 - 1, y0 + cy1 - 1
            # dotted frame: short dashes every 4 px
            for x in range(fx0, fx1, 4):
                lines += [[(x, fy0), (x + 1, fy0)], [(x, fy1), (x + 1, fy1)]]
            for y in range(fy0, fy1, 4):
                lines += [[(fx0, y), (fx0, y + 1)], [(fx1, y), (fx1, y + 1)]]
        if lines:
            img = xor_lines(img, lines)

        from PIL import ImageDraw

        d = ImageDraw.Draw(img)
        fs = font("small")

        # top bar: mode (inverted), status, battery
        d.rectangle([0, 0, W - 1, 9], fill=BLACK)
        mode = {"MOVIE": "MOV", "SQ": "S&Q"}.get(s.mode, s.mode)
        x = 1 + text_inverted(d, (1, 0), mode, fs) + 3
        parts = []
        if app.clip is not None:
            secs = int(app.now() - app.clip.started)
            parts.append(f"REC {secs // 60}:{secs % 60:02d}")
        elif s.video_mode:
            parts.append(f"{app.video_minutes_left()}m")
        elif app.timelapse:
            tl = app.timelapse
            parts.append(f"TL{tl.done}" + (f"/{tl.count}" if tl.count else ""))
        else:
            left = app.shots_left()
            parts.append(str(left if left < 10000 else "9999+"))
        if not s.video_mode:
            if s.drive in BURSTS:
                parts.append(f"B{BURSTS[s.drive]}")
            elif s.drive in BRACKETS:
                parts.append(f"BK{len(BRACKETS[s.drive])}")
            elif s.drive in NIGHT_FRAMES:
                parts.append("NGT")
            elif s.drive == "double":
                parts.append("DBL2" if app.double_first else "DBL1")
            if s.self_timer:
                parts.append(f"T{s.self_timer}")
            if s.save_raw:
                parts.append("RAW")
        if app.magnify > 1:
            parts.append(f"{app.magnify}×")
        if app.web is not None and app.web_url:
            parts.append("WEB")
        if app.storage.in_ram:
            parts.append("RAM")
        bat = app.battery_state
        right = ""
        if app.temperature and app.temperature >= 80:
            right = "HOT"
        elif bat is not None and bat.percent is not None:
            right = ("+" if bat.charging else "") + f"{bat.percent}%"
        rw = ui.text_w(d, right, fs)
        d.text((x, -1), fit_text(d, " ".join(parts), fs, W - x - rw - 3), font=fs, fill=WHITE)
        if right:
            low = bat is not None and bat.percent is not None and bat.percent <= 15
            if low or right == "HOT":
                text_inverted(d, (W - 1 - rw, 0), right, fs)
            else:
                d.text((W - 1 - rw, -1), right, font=fs, fill=WHITE)

        # LED stand-in: a small square at the top right of the picture
        if any(getattr(app, "led_rgb", (0, 0, 0))):
            d.rectangle([W - 7, 11, W - 1, 17], fill=BLACK)
            d.rectangle([W - 6, 12, W - 2, 16], fill=WHITE)

        # exposure meter: −2..+2 in 1 EV ticks, marker under the value
        if app.meter_ev is not None:
            cx, half, y = W // 2, 24, 47
            d.rectangle([cx - half - 3, y, cx + half + 3, y + 7], fill=BLACK)
            for i in range(-2, 3):
                tx = cx + i * half // 2
                d.line([(tx, y + (1 if i == 0 else 3)), (tx, y + 4)], fill=WHITE)
            clamped = max(-2.2, min(2.2, app.meter_ev))
            mx = cx + int(clamped / 2 * half)
            d.polygon([(mx - 2, y + 7), (mx + 2, y + 7), (mx, y + 5)], fill=WHITE)

        # bottom bar: exposure values; the one being adjusted is inverted
        d.rectangle([0, FOOT_Y, W - 1, H - 1], fill=BLACK)
        meta = app.preview_meta
        params, sel, adj = v.params, v.selected, v.adjusting
        if "shutter" in params:
            sh = format_shutter(s.shutter)
        else:
            sh = format_shutter(meta.exposure_s) if meta and meta.exposure_s else "--"
        if "iso" in params:
            iso = format_iso(s.iso)
        else:
            iso = format_iso(meta.gain * 100) if meta else "ISO --"
        items = [(sh, adj and sel == "shutter"), (iso.replace("ISO ", "ISO"), adj and sel == "iso")]
        if "ev" in params or s.ev:
            items.append((format_ev(s.ev), adj and sel == "ev"))
        if "focus" in params:
            items.append((format_focus(s.lens_position), adj and sel == "focus"))
        if s.filter != "none":
            items.append((filters.label(s.filter)[:4], False))
        x = 1
        for text, hl in items:
            tw = ui.text_w(d, text, fs)
            if x + tw > W:
                break
            if hl:
                text_inverted(d, (x, FOOT_Y), text, fs)
            else:
                d.text((x, FOOT_Y - 1), text, font=fs, fill=WHITE)
            x += tw + 5

        # centre messages
        if v.countdown_until is not None:
            n = str(max(1, int(v.countdown_until - app.now() + 0.999)))
            f = font("huge")
            tw = ui.text_w(d, n, f)
            d.rectangle([(W - tw) // 2 - 3, 14, (W + tw) // 2 + 3, 46], fill=BLACK)
            centered(d, 12, n, f)
        elif app.job and app.job.kind in ("photo", "double1"):
            remaining = app.job.remaining(app.now())
            if remaining and remaining >= 1:
                msg = f"Exposing… {remaining:.0f}s"
            elif s.drive in NIGHT_FRAMES:
                msg = "Hold still…"
            else:
                msg = "Saving…"
            d.rectangle([8, 24, W - 9, 37], fill=BLACK)
            d.rectangle([8, 24, W - 9, 37], outline=WHITE)
            centered(d, 25, msg, font("body"))
        return img

    def review(self, v) -> Image.Image:
        img = dither(v.thumb, (W, H))
        from PIL import ImageDraw

        d = ImageDraw.Draw(img)
        fs = font("small")
        d.rectangle([0, FOOT_Y, W - 1, H - 1], fill=WHITE)
        d.text((2, FOOT_Y - 1), fit_text(d, "✓ Saved " + v.name, fs, W - 4), font=fs, fill=BLACK)
        return img

    # ---- menus --------------------------------------------------------------
    def menu(self, v) -> Image.Image:
        if v.picker is not None:
            return self._picker(v)
        img, d = blank()
        fs, f = font("small"), font("body")
        # title: the current tab inverted, then its number; or Tab › Page
        d.rectangle([0, 0, W - 1, 9], fill=BLACK)
        if v.page:
            title = f"{TABS[v.tab].name} › {v.page.label}"
            text_inverted(d, (1, 0), fit_text(d, title, fs, W - 4), fs)
        else:
            text_inverted(d, (1, 0), TABS[v.tab].name, fs)
            pos = f"‹ {v.tab + 1}/{len(TABS)} ›"
            d.text((W - 1 - ui.text_w(d, pos, fs), -1), pos, font=fs, fill=WHITE)
        items, index = v.items, v.index
        visible = 4
        start = list_window(len(items), index, visible)
        for i, item in enumerate(items[start:start + visible]):
            idx = start + i
            y = BODY_TOP + i * ROW
            sel = idx == index
            label = ui.keys(item.label)
            short = None
            if isinstance(item, Choice):
                cur = getattr(v.app.s, item.key)
                value, short = item.value_label(cur), item.short_label(cur)
            elif isinstance(item, Section):
                value = "›"
            else:
                value = ""
            editing = sel and v.editing is item
            arrows = ("", "")
            if editing:
                first, last = _at_ends(item, getattr(v.app.s, item.key))
                arrows = ("" if first else "◀ ", "" if last else " ▶")
            fg = WHITE
            if sel and not editing:
                d.rectangle([0, y, W - 1, y + ROW - 1], fill=WHITE)
                fg = BLACK
            elif editing:
                d.rectangle([0, y, W - 1, y + ROW - 1], outline=WHITE)
            # The label has priority up to 70 px; the value gets the rest, in its
            # short form if the full one doesn't fit.
            room = W - 10 - min(ui.text_w(d, label, f), 70)
            text = arrows[0] + value + arrows[1]
            if ui.text_w(d, text, f) > room and short:
                text = arrows[0] + short + arrows[1]
            value = fit_text(d, text, f, room) if value else ""
            vw = ui.text_w(d, value, f)
            d.text((3, y - 1), fit_text(d, label, f, W - vw - 10), font=f, fill=fg)
            if value:
                d.text((W - 3 - vw, y - 1), value, font=f, fill=fg)
        if len(items) > visible:  # scroll position: a 1 px bar on the right edge
            track = visible * ROW
            th = max(4, track * visible // len(items))
            ty = BODY_TOP + (track - th) * start // max(1, len(items) - visible)
            d.line([(W - 1, ty), (W - 1, ty + th)], fill=BLACK if index in range(start, start + visible) else WHITE)
        if v.editing is not None:
            self._footer(d, "▲▼ set", "● ok ◀ cancel")
        else:
            item = v.current
            text = item.help_for(getattr(v.app.s, item.key)) if isinstance(item, Choice) else item.help
            self._footer(d, ui.keys(text))
        return img

    def _picker(self, v) -> Image.Image:
        c = v.picker
        img, d = blank()
        f, fs = font("body"), font("small")
        text_inverted(d, (1, 0), fit_text(d, ui.keys(c.label), fs, W - 4), fs)
        cur = getattr(v.app.s, c.key)
        rows = c.options
        visible = 4
        start = list_window(len(rows), v.picker_row, visible)
        for i, (value, label) in enumerate(rows[start:start + visible]):
            idx = start + i
            y = BODY_TOP + i * ROW
            fg = WHITE
            if idx == v.picker_row:
                d.rectangle([0, y, W - 1, y + ROW - 1], fill=WHITE)
                fg = BLACK
            mark = "●" if value == cur else ""
            mw = ui.text_w(d, mark, f)
            d.text((3, y - 1), fit_text(d, label, f, W - mw - 10), font=f, fill=fg)
            if mark:
                d.text((W - 3 - mw, y - 1), mark, font=f, fill=fg)
        pos = f"{v.picker_row + 1}/{len(rows)}"
        self._footer(d, f"▲▼ {pos}", "● ok ◀ back")
        return img

    def quick(self, v) -> Image.Image:
        img, d = blank()
        fs, f, fb = font("small"), font("body"), font("big")
        tiles = v.tiles
        d.rectangle([0, 0, W - 1, 9], fill=BLACK)
        text_inverted(d, (1, 0), "QUICK", fs)
        pos = f"{v.index + 1}/{len(tiles)}"
        d.text((W - 1 - ui.text_w(d, pos, fs), -1), pos, font=fs, fill=WHITE)
        c = v.choice
        centered(d, 14, c.label, f)
        value = c.short_label(getattr(v.app.s, c.key))
        if v.editing:
            first, last = _at_ends(c, getattr(v.app.s, c.key))
            value = fit_text(d, value, fb, W - 30)
            centered(d, 29, value, fb)
            if not first:
                d.text((2, 29), "◀", font=fb, fill=WHITE)
            if not last:
                d.text((W - 2 - ui.text_w(d, "▶", fb), 29), "▶", font=fb, fill=WHITE)
            self._footer(d, "▲▼ set", "● ok ◀ cancel")
        else:
            centered(d, 29, value, fb)
            self._footer(d, "▲▼ move", "● set ◀ back")
        return img

    # ---- playback -----------------------------------------------------------
    def playback(self, v) -> Image.Image:
        if v.player is not None and v.entries:
            return self._video(v)
        pic, info = v._load()
        if pic is None:
            img, d = self._panel("Playback")
            centered(d, 24, "No photos yet" if not v.entries else "Can't open this file", font("body"))
            self._footer(d, "", "◀ back")
            return img
        mode = v.INFO_MODES[v.info_mode]
        entry = v.entries[v.index]
        fs = font("small")
        if mode == "details":
            img, d = self._panel(f"{v.index + 1}/{len(v.entries)} {entry.title}")
            lines = []
            if "datetime" in info:
                lines.append(info["datetime"].strftime("%Y-%m-%d %H:%M:%S"))
            if entry.is_video:
                lines.append(f"Length {v._clock(v._duration(entry))}")
            else:
                if "exposure_s" in info:
                    lines.append(f"{format_shutter(info['exposure_s'])}  ISO {info.get('iso', '--')}")
                if "ev" in info:
                    lines.append(f"EV {format_ev(info['ev'])}")
                if "size" in info:
                    w, h = info["size"]
                    lines.append(f"{w}×{h} {w * h / 1e6:.1f}MP")
                if "bytes" in info:
                    lines.append(v._bytes(info["bytes"]))
                if any(p.suffix.lower() == ".dng" for p in entry.delete_paths):
                    lines.append("+ RAW (DNG)")
            if entry.frames > 1:
                lines.append(f"{entry.frames} frames" + (" + MP4" if entry.video else ""))
            for i, line in enumerate(lines[:6]):
                d.text((2, 10 + i * 9), fit_text(d, line, fs, W - 4), font=fs, fill=WHITE)
            return img
        img = dither(pic, (W, H))
        if mode == "none":
            return img
        from PIL import ImageDraw

        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, W - 1, 9], fill=BLACK)
        tag = ""
        if entry.is_video:
            tag = "▶VID"
        elif entry.frames > 1:
            tag = f"TL{entry.frames}"
        tw = ui.text_w(d, tag, fs)
        head = fit_text(d, f"{v.index + 1}/{len(v.entries)} {entry.title}", fs, W - tw - 4)
        d.text((1, -1), head, font=fs, fill=WHITE)
        if tag:
            d.text((W - 1 - tw, -1), tag, font=fs, fill=WHITE)
        parts = []
        if entry.is_video:
            duration = v._duration(entry)
            parts.append(v._clock(duration) + " ● play")
        elif entry.frames > 1 and entry.video:
            parts.append("● play")
        else:
            if "exposure_s" in info:
                parts.append(format_shutter(info["exposure_s"]))
            if "iso" in info:
                parts.append(f"ISO{info['iso']}")
            if "datetime" in info:
                parts.append(info["datetime"].strftime("%H:%M"))
        d.rectangle([0, FOOT_Y, W - 1, H - 1], fill=BLACK)
        d.text((1, FOOT_Y - 1), fit_text(d, " ".join(parts), fs, W - 2), font=fs, fill=WHITE)
        return img

    def _video(self, v) -> Image.Image:
        p = v.player
        frame = p.current()
        entry = v.entries[v.index]
        if frame is None:
            frame, _ = v._load()
        img = dither(frame, (W, H)) if frame is not None else Image.new("1", (W, H), BLACK)
        from PIL import ImageDraw

        d = ImageDraw.Draw(img)
        fs = font("small")
        if p.error:
            d.rectangle([4, 22, W - 5, 36], fill=BLACK)
            centered(d, 24, "Can't play this video", font("body"))
        d.rectangle([0, FOOT_Y - 1, W - 1, H - 1], fill=BLACK)
        if p.playing:  # pause bars
            d.rectangle([2, FOOT_Y + 1, 3, H - 2], fill=WHITE)
            d.rectangle([6, FOOT_Y + 1, 7, H - 2], fill=WHITE)
        else:
            d.polygon([(2, FOOT_Y + 1), (2, H - 2), (7, FOOT_Y + 4)], fill=WHITE)
        dur = p.duration or v._duration(entry)
        times = f"{v._clock(p.position)}/{v._clock(dur)}"
        tw = ui.text_w(d, times, fs)
        d.text((W - 1 - tw, FOOT_Y - 1), times, font=fs, fill=WHITE)
        x0, x1, y = 11, W - tw - 4, FOOT_Y + 4
        d.line([(x0, y), (x1, y)], fill=WHITE)
        if dur:
            xp = x0 + int((x1 - x0) * min(1.0, p.position / dur))
            d.rectangle([x0, y - 1, xp, y + 1], fill=WHITE)
        return img

    # ---- dialogs and pages --------------------------------------------------
    def confirm(self, v) -> Image.Image:
        img, d = self._panel("Confirm")
        f = font("body")
        for i, line in enumerate(self._text_lines(d, [v.message], f)[:4]):
            centered(d, 11 + i * ROW, line, f)
        self._footer(d, "◀ cancel", f"● {v.verb.lower()}")
        return img

    def info(self, v) -> Image.Image:
        img, d = self._panel(v.title)
        fs = font("small")
        parts = self._text_lines(d, v.lines, fs)
        visible = 5
        top = max(0, len(parts) - visible)
        v.scroll = max(0, min(getattr(v, "scroll", 0), top))  # clamp so presses past the end don't pile up
        for i, part in enumerate(parts[v.scroll:v.scroll + visible]):
            d.text((2, 10 + i * 9), part, font=fs, fill=WHITE)
        self._footer(d, "▲▼ scroll" if top else "", "◀ back")
        return img

    def welcome(self, v) -> Image.Image:
        from .. import __version__

        img, d = blank()
        centered(d, 8, "omnicam", ui.font(20, "bold"))
        centered(d, 36, f"version {__version__}", font("small"))
        self._footer(d, "Hold ● 3 s: off")
        return img

    def export(self, v) -> Image.Image:
        app = v.app
        img, d = self._panel("USB export")
        f, fs = font("body"), font("small")
        if app.job and app.job.kind == "export_start":
            centered(d, 24, "Preparing…", f)
            return img
        state = app.system.usb_state()
        if state == "configured":
            head, body = "Connected", "Eject the PHOTOS drive on the computer, then press ◀."
        elif state == "no-udc":
            head, body = "USB device mode off", "Add dtoverlay=dwc2 to config.txt and reboot."
        else:
            head, body = "Waiting for computer", "Connect the inner micro-USB (USB) port."
        if state == "configured":
            text_inverted(d, ((W - ui.text_w(d, head, f)) // 2, 11), head, f)
        else:
            centered(d, 10, head, f)
        for i, line in enumerate(self._text_lines(d, [body], fs)[:4]):
            d.text((2, 22 + i * 8), line, font=fs, fill=WHITE)
        self._footer(d, "", "◀ stop export")
        return img

    def datetime(self, v) -> Image.Image:
        img, d = self._panel("Date & time")
        vals = v.values
        parts = [(f"{vals['year']:04d}", 0), ("-", None), (f"{vals['month']:02d}", 1), ("-", None),
                 (f"{vals['day']:02d}", 2), (" ", None), (f"{vals['hour']:02d}", 3), (":", None),
                 (f"{vals['minute']:02d}", 4)]
        fb, fs = font("big"), font("small")
        total = sum(ui.text_w(d, t, fb) for t, _ in parts)
        x, y = (W - total) // 2, 14
        for text, idx in parts:
            w = ui.text_w(d, text, fb)
            if idx == v.field:
                d.rectangle([x - 1, y, x + w, y + 12], fill=WHITE)
                d.text((x, y - 1), text, font=fb, fill=BLACK)
            else:
                d.text((x, y - 1), text, font=fb, fill=WHITE)
            x += w
        centered(d, 30, f"Setting: {v.NAMES[v.field]}", fs)
        note = "Synced from network" if v.synced else "No network time"
        centered(d, 40, note, fs)
        last = v.field == len(v.FIELDS) - 1
        self._footer(d, "▲− ▼+", "● save ◀ cancel" if last else "● next ◀ cancel")
        return img

    def _connection_lines(self, v, d) -> list[str]:
        app = v.app
        st = app.network.status
        lines = [st.summary]
        if st.hotspot:
            lines.append(f"Network: {st.ssid}")
            lines.append(f"Password: {app.s.hotspot_password}")
        if st.ip:
            lines.append(f"Address: {st.ip}")
        if not app.s.web:
            lines += ["Phone access is off", "Turn it on in this menu"]
        elif app.web_url:
            lines += ["Open on your phone:", app.web_url]
        else:
            lines.append("Waiting for the network…")
        return self._text_lines(d, lines, font("small"))

    CONNECTION_LINES = 5

    def connection_pages(self, v) -> int:
        _, d = blank()
        return max(1, math.ceil(len(self._connection_lines(v, d)) / self.CONNECTION_LINES))

    def connection(self, v) -> Image.Image:
        img, d = self._panel("Wi-Fi & Remote")
        lines = self._connection_lines(v, d)
        pages = max(1, math.ceil(len(lines) / self.CONNECTION_LINES))
        v.page %= pages
        n = self.CONNECTION_LINES
        for i, line in enumerate(lines[v.page * n:(v.page + 1) * n]):
            d.text((2, 10 + i * 9), line, font=font("small"), fill=WHITE)
        self._footer(d, f"▲▼ page {v.page + 1}/{pages}" if pages > 1 else "", "◀ back")
        return img

    def busy(self, v) -> Image.Image:
        img, d = self._panel("Please wait")
        dots = "." * (int(time.monotonic() * 2) % 4)
        centered(d, 24, v.message + dots, font("body"))
        return img

    # ---- overlays -----------------------------------------------------------
    def toast(self, frame: Image.Image, text: str, colour) -> Image.Image:
        from PIL import ImageDraw

        img = frame.convert("1").copy()
        d = ImageDraw.Draw(img)
        f = font("body")
        text = fit_text(d, text, f, W - 8)
        if colour in (ui.RED, ui.ACCENT):  # warnings and errors: inverted
            d.rectangle([0, 11, W - 1, 23], fill=WHITE)
            centered(d, 11, text, f, fill=BLACK)
        else:
            d.rectangle([0, 11, W - 1, 23], fill=BLACK)
            d.rectangle([0, 11, W - 1, 23], outline=WHITE)
            centered(d, 11, text, f)
        return img

    def message(self, title: str, text: str, colour=None, footer: str = "") -> Image.Image:
        img, d = self._panel(title)
        f = font("body")
        lines = self._text_lines(d, [text], f)[:4]
        top = 11 if footer else max(11, 32 - len(lines) * ROW // 2)
        for i, line in enumerate(lines):
            centered(d, top + i * ROW, line, f)
        if footer:
            self._footer(d, footer)
        return img
