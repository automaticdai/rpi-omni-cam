"""320x240 colour drawing for the Pimoroni Display HAT Mini."""

from __future__ import annotations

import time
from typing import Optional

from PIL import Image, ImageDraw

from .. import filters, ui
from ..exposure import (BRACKETS, BURSTS, NIGHT_FRAMES, SQ_SIZE, VIDEO_SIZES, format_ev,
                        format_focus, format_iso, format_shutter)
from ..menu import QUICK, TABS, Choice, Section
from ..screens import _at_ends
from ..storage import Entry
from . import Renderer


class HatMiniRenderer(Renderer):
    name = "hatmini"
    size = (ui.W, ui.H)

    def _live_focus_layer(self, v, raw: Image.Image) -> Image.Image:
        """Highlight warning + focus peaking as one overlay, made on the
        un-letterboxed preview and placed like the image. Recomputed every
        second frame: these are the most expensive parts of the live view."""
        s = v.app.s
        v._frame_no += 1
        key = (s.zebras, s.peaking, raw.size)
        if v._layer and v._layer[0] == key and v._frame_no - v._layer[1] < 2:
            return v._layer[2]
        layer = None
        if s.zebras:
            layer = ui.zebras(raw, int(time.monotonic() * 8) % 8)
        if s.peaking != "off":
            peak = ui.peaking(raw, s.peaking)
            layer = peak if layer is None else Image.alpha_composite(layer, peak)
        placed = ui.place(layer)
        v._layer = (key, v._frame_no, placed)
        return placed

    def live(self, v) -> Image.Image:
        app = v.app
        s = app.s
        frame = ui.fit(app.preview_filtered) if app.preview_filtered else Image.new("RGB", (ui.W, ui.H))
        if app.double_ghost is not None:  # double exposure: first shot over the view
            frame = Image.blend(frame, ui.fit(app.double_ghost), 0.45)
        if app.preview_raw is not None and not app.busy and (s.zebras or s.peaking != "off"):
            frame = ui.flatten(frame, self._live_focus_layer(v, app.preview_raw))
        if app.busy:
            frame = frame.point(lambda v: v // 3)
        layer, d = ui.overlay(frame)
        if s.mode == "MOVIE":  # the video frame, until recording shows it for real
            aspect = "native" if app.camera.recording else "16:9"
        else:
            aspect = "native" if s.video_mode else s.aspect
        if aspect != "native" and app.preview_raw is not None:
            ui.aspect_guides(d, app.preview_raw.size, aspect)
        if s.grid != "off":
            ui.grid(d, diagonal=s.grid == "diagonal")
        if s.histogram and app.preview_raw:
            ui.histogram(d, app.preview_raw)

        # top strip
        ui.bar(d, 0, 22)
        f = ui.font(13, "bold")
        top = [({"MOVIE": "MOVIE", "SQ": "S&Q"}.get(s.mode, s.mode), False, ui.ACCENT)]
        if app.clip is not None:
            secs = int(app.now() - app.clip.started)
            top.append((f"● REC {secs // 60}:{secs % 60:02d}", False, ui.RED))
        elif s.video_mode:
            if s.mode == "SQ":
                top.append((f"{SQ_SIZE[1]}p {s.sq_fps}fps", False, ui.WHITE))
            else:
                top.append((f"{s.video_size} {VIDEO_SIZES[s.video_size][2]}", False, ui.WHITE))
            top.append((f"{app.video_minutes_left()} min", False, ui.WHITE))
        elif app.timelapse:
            tl = app.timelapse
            total = f"/{tl.count}" if tl.count else ""
            nxt = max(0, int(tl.next_at - app.now()))
            top.append((f"TL {tl.done}{total} · {nxt}s", False, ui.RED))
        else:
            left = app.shots_left()
            top.append((f"● {left if left < 10000 else '9999+'}", False,
                        ui.RED if left < 10 else ui.WHITE))
        if s.video_mode:
            pass
        elif s.drive in BURSTS:
            top.append((f"BURST{BURSTS[s.drive]}", False, ui.WHITE))
        elif s.drive in BRACKETS:
            top.append((f"BKT{len(BRACKETS[s.drive])}", False, ui.WHITE))
        elif s.drive in NIGHT_FRAMES:
            top.append((f"NIGHT{NIGHT_FRAMES[s.drive]}", False, ui.WHITE))
        elif s.drive == "double":
            top.append(("DBL 2/2" if app.double_first else "DBL 1/2", False,
                        ui.ACCENT if app.double_first else ui.WHITE))
        if s.self_timer and not s.video_mode:
            top.append((f"T{s.self_timer}s", False, ui.WHITE))
        if s.save_raw and not s.video_mode:
            top.append(("RAW", False, ui.WHITE))
        if app.post.label:
            pct = f" {app.post.progress * 100:.0f}%" if app.post.progress is not None else "…"
            top.append(("MP4" + pct, False, ui.GREY))
        if app.web is not None:
            top.append(("WEB", False, ui.GREEN if app.web_url else ui.GREY))
        if app.camera.info.has_af and s.af_mode != "manual":
            top.append(({"continuous": "AF-C", "single": "AF-S"}.get(s.af_mode, "AF"), False, ui.GREY))
        if app.magnify > 1:
            top.append((f"{app.magnify}×", False, ui.ACCENT))
        if app.storage.in_ram:
            top.append(("RAM", False, ui.RED))
        ui.items_row(d, 4, top, f)
        bat = app.battery_state
        left_edge = ui.battery_icon(d, ui.W - 4, 4, bat.percent if bat else None,
                                    bat.charging if bat else None)
        if app.temperature and app.temperature >= 80:
            d.text((left_edge - 6 - ui.text_w(d, "HOT", f), 4), "HOT", font=f, fill=ui.RED)

        # meter + bottom strip
        if app.meter_ev is not None:
            ui.meter(d, app.meter_ev, ui.H - 46)
        ui.bar(d, ui.H - 26, ui.H)
        meta = app.preview_meta
        params, sel = v.params, v.selected
        # Values set by the user are white; values chosen by auto-exposure are
        # grey (what the camera is currently using).
        if "shutter" in params:
            sh, sh_col = format_shutter(s.shutter), ui.WHITE
        else:
            sh = format_shutter(meta.exposure_s) if meta and meta.exposure_s else "--"
            sh_col = ui.GREY
        if "iso" in params:
            iso, iso_col = format_iso(s.iso), ui.WHITE
        else:
            iso = format_iso(meta.gain * 100) if meta else "ISO --"
            iso_col = ui.GREY
        fb = ui.font(14, "bold")
        adj = v.adjusting
        bottom = [
            (sh, adj and sel == "shutter", sh_col),
            (iso, adj and sel == "iso", iso_col),
        ]
        if "ev" in params or s.ev:
            bottom.append(("EV " + format_ev(s.ev), adj and sel == "ev", ui.WHITE))
        if "focus" in params:
            bottom.append((format_focus(s.lens_position), adj and sel == "focus", ui.WHITE))
        bottom.append((s.wb.upper()[:4] if s.wb != "auto" else "AWB", False, ui.GREY))
        if s.filter != "none":
            bottom.append((filters.label(s.filter), False, ui.ACCENT))
        ui.items_row(d, ui.H - 21, bottom, fb, gap=12)

        # centre messages
        if v.countdown_until is not None:
            n = max(1, int(v.countdown_until - app.now() + 0.999))
            ui.centered(d, 80, str(n), ui.font(64, "bold"), ui.ACCENT)
        elif app.job and app.job.kind in ("photo", "double1"):
            remaining = app.job.remaining(app.now())
            if remaining and remaining >= 1:
                msg = f"Exposing… {remaining:.0f}s"
            elif s.drive in NIGHT_FRAMES:
                msg = "Night shot: hold still…"
            else:
                msg = "Saving…"
            ui.centered(d, 100, msg, ui.font(20, "bold"))
        return ui.flatten(frame, layer)

    def review(self, v) -> Image.Image:
        img = ui.fit(v.thumb)
        layer, d = ui.overlay(img)
        ui.bar(d, ui.H - 24, ui.H)
        d.text((8, ui.H - 20), "✓ Saved " + v.name, font=ui.font(14, "bold"), fill=ui.GREEN)
        return ui.flatten(img, layer)

    def _menu_tab_bar(self, v, d: ImageDraw.ImageDraw) -> None:
        d.rectangle([0, 0, ui.W, 24], fill=(40, 40, 46))
        if v.page:
            d.text((10, 4), f"{TABS[v.tab].name} › {v.page.label}", font=ui.font(14, "bold"),
                   fill=ui.WHITE)
            return
        f = ui.font(11, "bold")
        slot = ui.W / len(TABS)
        for i, tab in enumerate(TABS):
            x0 = int(i * slot)
            if i == v.tab:
                d.rectangle([x0 + 1, 2, int(x0 + slot) - 2, 22], fill=ui.ACCENT)
            tw = ui.text_w(d, tab.name, f)
            d.text((x0 + (slot - tw) / 2, 6), tab.name, font=f,
                   fill=(0, 0, 0) if i == v.tab else ui.GREY)

    def _menu_help(self, v, d: ImageDraw.ImageDraw, text: str) -> None:
        f = ui.font(11)
        lines = ui.wrap(d, ui.keys(text), f, ui.W - 16)[:2]
        y = ui.H - 18 - 4 - 15 * len(lines)
        d.line([(8, y - 4), (ui.W - 8, y - 4)], fill=(60, 60, 66))
        for i, line in enumerate(lines):
            d.text((8, y + i * 15), line, font=f, fill=ui.GREY)

    def menu(self, v) -> Image.Image:
        if v.picker is not None:
            return self._menu_picker(v)
        img = Image.new("RGB", (ui.W, ui.H), ui.BG)
        d = ImageDraw.Draw(img)
        self._menu_tab_bar(v, d)
        f, fv = ui.font(15), ui.font(14)
        top, row_h = 28, 25
        for i, item in enumerate(v.items):
            y = top + i * row_h
            sel = i == v.index
            label = item.label
            if isinstance(item, Choice):
                value = item.value_label(getattr(v.app.s, item.key))
            elif isinstance(item, Section):
                value = "›"
            else:
                value = ""
            if sel and v.editing is item:
                d.rounded_rectangle([4, y, ui.W - 4, y + row_h - 3], 4, outline=ui.ACCENT, width=2)
                d.text((12, y + 3), label, font=f, fill=ui.WHITE)
                first, last = _at_ends(item, getattr(v.app.s, item.key))
                x = ui.W - 14
                for part, col in (("▶", ui.GREY if last else ui.ACCENT), (f" {value} ", ui.ACCENT),
                                  ("◀", ui.GREY if first else ui.ACCENT)):
                    x -= ui.text_w(d, part, fv)
                    d.text((x, y + 4), part, font=fv, fill=col)
                continue
            if sel:
                d.rounded_rectangle([4, y, ui.W - 4, y + row_h - 3], 4, fill=ui.ACCENT)
            d.text((12, y + 3), label, font=f, fill=(0, 0, 0) if sel else ui.WHITE)
            if value:
                d.text((ui.W - 14 - ui.text_w(d, value, fv), y + 4), value, font=fv,
                       fill=(40, 40, 40) if sel else ui.GREY)
        item = v.current
        if isinstance(item, Choice):
            self._menu_help(v, d, item.help_for(getattr(v.app.s, item.key)))
        else:
            self._menu_help(v, d, item.help)
        if v.editing is not None:
            ui.hints(d, "A ◀  B ▶", "Y keep · X cancel")
        elif v.page:
            ui.hints(d, "A/B move", "Y select · X back")
        else:
            ui.hints(d, "A/B move · hold: tab", "Y select · X back")
        return img

    def _menu_picker(self, v) -> Image.Image:
        c = v.picker
        img, d = ui.panel_screen(c.label)
        cur = getattr(v.app.s, c.key)
        rows = [(lbl, "●" if v == cur else "") for v, lbl in c.options]
        ui.menu_list(d, rows, v.picker_row, top=30, row_h=24, visible=6)
        self._menu_help(v, d, c.help_for(c.options[v.picker_row][0]))
        ui.hints(d, "A/B move", "Y choose · X back")
        return img

    @staticmethod
    def _quick_fit(d: ImageDraw.ImageDraw, text: str, width: int):
        for size in (14, 13, 12, 11, 10):
            f = ui.font(size, "bold")
            if ui.text_w(d, text, f) <= width:
                return f, text
        f = ui.font(10, "bold")
        while text and ui.text_w(d, text + "…", f) > width:
            text = text[:-1]
        return f, text + "…"

    def quick(self, v) -> Image.Image:
        base = v.app._live.render()
        layer, d = ui.overlay(base)
        d.rectangle([0, v.TOP - 6, ui.W, ui.H], fill=(12, 12, 14, 255))
        for i, c in enumerate(QUICK):
            col, row = i % v.COLS, i // v.COLS
            x0 = col * v.TILE_W + 2
            y0 = v.TOP + row * (v.TILE_H + 2)
            x1, y1 = x0 + v.TILE_W - 4, y0 + v.TILE_H
            sel = i == v.index
            if sel and v.editing:
                d.rounded_rectangle([x0, y0, x1, y1], 5, outline=ui.ACCENT, width=2, fill=(30, 30, 34, 255))
            elif sel:
                d.rounded_rectangle([x0, y0, x1, y1], 5, fill=ui.ACCENT + (255,))
            else:
                d.rounded_rectangle([x0, y0, x1, y1], 5, fill=(36, 36, 42, 255))
            name = c.label.upper().replace("EXPOSURE COMP.", "EV").replace("WHITE BALANCE", "WB") \
                .replace("FOCUS MODE", "FOCUS").replace("ASPECT RATIO", "ASPECT")
            fl = ui.font(9, "bold")
            tc = (0, 0, 0) if sel and not v.editing else ui.GREY
            d.text((x0 + (x1 - x0 - ui.text_w(d, name, fl)) / 2, y0 + 5), name, font=fl, fill=tc)
            value = c.short_label(getattr(v.app.s, c.key))
            inner = (x1 - x0) - (20 if sel and v.editing else 8)
            fv, value = self._quick_fit(d, value, inner)
            vc = (0, 0, 0) if sel and not v.editing else (ui.ACCENT if sel else ui.WHITE)
            d.text((x0 + (x1 - x0 - ui.text_w(d, value, fv)) / 2, y0 + 23), value, font=fv, fill=vc)
            if sel and v.editing:
                fa = ui.font(9, "bold")
                first, last = _at_ends(c, getattr(v.app.s, c.key))
                d.text((x0 + 3, y0 + 26), "◀", font=fa, fill=ui.GREY if first else ui.ACCENT)
                d.text((x1 - 3 - ui.text_w(d, "▶", fa), y0 + 26), "▶", font=fa,
                       fill=ui.GREY if last else ui.ACCENT)
        hint = ("A ◀  B ▶   Y keep   X cancel" if v.editing
                else "A/B move   Y change   X close   hold A: menu")
        ui.centered(d, ui.H - 15, ui.keys(hint), ui.font(10, "bold"), ui.GREY)
        return ui.flatten(base, layer)

    def _playback_video(self, v) -> Image.Image:
        p = v.player
        frame = p.current()
        entry = v.entries[v.index]
        if frame is None:
            img, _ = v._load()
            frame = img if img is not None else Image.new("RGB", (ui.W, ui.H))
        img = ui.fit(frame)
        layer, d = ui.overlay(img)
        f = ui.font(13, "bold")
        if p.error:
            ui.centered(d, 100, "Can't play this video", ui.font(16, "bold"), ui.RED)
        ui.bar(d, ui.H - 26, ui.H)
        if p.playing:  # pause bars
            d.rectangle([10, ui.H - 20, 13, ui.H - 7], fill=ui.ACCENT)
            d.rectangle([18, ui.H - 20, 21, ui.H - 7], fill=ui.ACCENT)
        else:  # play triangle
            d.polygon([(10, ui.H - 20), (10, ui.H - 7), (22, ui.H - 13)], fill=ui.ACCENT)
        dur = p.duration or v._duration(entry)
        times = f"{v._clock(p.position)} / {v._clock(dur)}"
        tw = ui.text_w(d, times, f)
        d.text((ui.W - 8 - tw, ui.H - 21), times, font=f, fill=ui.WHITE)
        x0, x1, y = 34, ui.W - 16 - tw, ui.H - 13
        d.line([(x0, y), (x1, y)], fill=(90, 90, 96), width=3)
        if dur:
            xp = x0 + int((x1 - x0) * min(1.0, p.position / dur))
            d.line([(x0, y), (xp, y)], fill=ui.ACCENT, width=3)
            d.ellipse([xp - 4, y - 4, xp + 4, y + 4], fill=ui.ACCENT)
        if not p.playing and not p.error:
            hint = "Y play · X stop · A/B next" if not p.ended else "Y replay · X stop"
            ui.centered(d, 4, ui.keys(hint), ui.font(11, "bold"), ui.GREY)
        return ui.flatten(img, layer)

    def playback(self, v) -> Image.Image:
        if v.player is not None and v.entries:
            return self._playback_video(v)
        img, info = v._load()
        if img is None:
            canvas, d = ui.panel_screen("Playback")
            msg = "No photos yet" if not v.entries else "Can't open this file"
            ui.centered(d, 105, msg, ui.font(16), ui.GREY)
            ui.hints(d, "", "X back")
            return canvas
        mode = v.INFO_MODES[v.info_mode]
        if v.app.s.zebras and mode != "none":
            img = ui.flatten(img, ui.zebras(img, int(time.monotonic() * 8) % 8))
        if mode == "none":
            return img
        entry = v.entries[v.index]
        layer, d = ui.overlay(img)
        f, fs = ui.font(13, "bold"), ui.font(12)
        ui.bar(d, 0, 20)
        d.text((6, 3), f"{v.index + 1}/{len(v.entries)}  {entry.title}", font=f, fill=ui.WHITE)
        duration = v._duration(entry)
        if entry.is_video or entry.frames > 1:
            label = "▶ VIDEO" if entry.is_video else (f"TL {entry.frames}" + (" ▶" if entry.video else ""))
            d.text((ui.W - 6 - ui.text_w(d, label, f), 3), label, font=f, fill=ui.ACCENT)
        if mode == "details":
            self._playback_details(v, d, img, entry, info, duration)
        else:
            ui.bar(d, ui.H - 20, ui.H)
            parts = []
            if entry.is_video:
                parts.append((f"Video {v._clock(duration)}" if duration else "Video") + ui.keys(" · Y play"))
            elif entry.frames > 1:
                parts.append(f"Timelapse · {entry.frames} frames" + (ui.keys(" · Y play") if entry.video else ""))
            if not entry.is_video:
                if "exposure_s" in info:
                    parts.append(format_shutter(info["exposure_s"]))
                if "iso" in info:
                    parts.append(f"ISO {info['iso']}")
            if "datetime" in info:
                parts.append(info["datetime"].strftime("%H:%M:%S"))
            d.text((6, ui.H - 17), "  ".join(parts), font=fs, fill=ui.WHITE)
        return ui.flatten(img, layer)

    def _playback_details(self, v, d: ImageDraw.ImageDraw, img: Image.Image, entry: Entry, info: dict,
                 duration: Optional[float]) -> None:
        d.rectangle([0, 20, 150, ui.H], fill=(0, 0, 0, 170))
        lines = []
        if "datetime" in info:
            lines.append(info["datetime"].strftime("%Y-%m-%d %H:%M:%S"))
        if entry.is_video:
            lines.append(f"Length {v._clock(duration)}")
            try:
                lines.append(v._bytes(entry.video.stat().st_size))
            except (OSError, AttributeError):
                pass
        else:
            if "exposure_s" in info:
                lines.append(f"Shutter {format_shutter(info['exposure_s'])}")
            if "iso" in info:
                lines.append(f"ISO {info['iso']}")
            if "ev" in info:
                lines.append(f"EV {format_ev(info['ev'])}")
            if "size" in info:
                w, h = info["size"]
                lines.append(f"{w}×{h} ({w * h / 1e6:.1f} MP)")
            if "bytes" in info:
                lines.append(v._bytes(info["bytes"]))
            if any(p.suffix.lower() == ".dng" for p in entry.delete_paths):
                lines.append("+ RAW (DNG)")
        if entry.frames > 1:
            lines.append(f"{entry.frames} frames" + (" + MP4" if entry.video else ""))
        fs = ui.font(12)
        for i, line in enumerate(lines[:9]):
            d.text((8, 28 + i * 19), line, font=fs, fill=ui.WHITE)
        ui.histogram(d, img, box=(ui.W - 104, 26, ui.W - 6, 80))

    def confirm(self, v) -> Image.Image:
        img, d = ui.panel_screen("Confirm")
        f = ui.font(16, "bold")
        for i, line in enumerate(ui.wrap(d, v.message, f, ui.W - 30)):
            ui.centered(d, 80 + i * 24, line, f)
        ui.hints(d, "X cancel", f"Y {v.verb.lower()}")
        return img

    def info(self, v) -> Image.Image:
        img, d = ui.panel_screen(v.title)
        top, bottom = 34, ui.H - 20
        # Use the largest font whose wrapped lines fit between title and hints.
        for size, step in ((14, 21), (13, 19), (12, 17), (11, 15), (10, 13)):
            f = ui.font(size)
            parts = [p for line in v.lines for p in (ui.wrap(d, line, f, ui.W - 24) or [""])]
            if top + len(parts) * step <= bottom:
                break
        y = top
        for part in parts:
            d.text((12, y), part, font=f, fill=ui.WHITE)
            y += step
        ui.hints(d, "", "X back")
        return img

    def welcome(self, v) -> Image.Image:
        from .. import __version__

        img = Image.new("RGB", (ui.W, ui.H), ui.BG)
        d = ImageDraw.Draw(img)
        # camera glyph
        cx, cy = ui.W // 2, 82
        d.rounded_rectangle([cx - 46, cy - 26, cx + 46, cy + 30], 8, outline=ui.WHITE, width=3)
        d.rectangle([cx - 18, cy - 36, cx + 18, cy - 26], fill=ui.WHITE)
        d.ellipse([cx - 19, cy - 17, cx + 19, cy + 21], outline=ui.ACCENT, width=4)
        d.ellipse([cx - 7, cy - 5, cx + 7, cy + 9], fill=ui.ACCENT)
        d.ellipse([cx + 30, cy - 18, cx + 37, cy - 11], fill=ui.RED)
        ui.centered(d, 128, "omnicam", ui.font(34, "bold"), ui.WHITE)
        ui.centered(d, 172, f"version {__version__}", ui.font(13), ui.GREY)
        ui.centered(d, 210, ui.keys("Hold Y for 3 s to turn off"), ui.font(11), ui.GREY)
        return img

    def export(self, v) -> Image.Image:
        app = v.app
        img, d = ui.panel_screen("USB export")
        f, fb = ui.font(14), ui.font(16, "bold")
        if app.job and app.job.kind == "export_start":
            ui.centered(d, 100, "Preparing…", fb)
            return img
        state = app.system.usb_state()
        if state == "configured":
            head, col = "Connected", ui.GREEN
            body = ("Your computer shows a drive named PHOTOS. Eject it there "
                    "before pressing X.")
        elif state == "no-udc":
            head, col = "USB device mode not enabled", ui.RED
            body = "Add dtoverlay=dwc2 to config.txt (install.sh does this) and reboot."
        else:
            head, col = "Waiting for a computer", ui.ACCENT
            body = ("Connect the camera's USB data port (the inner micro-USB, "
                    "marked USB) to a computer.")
        ui.centered(d, 44, head, fb, col)
        y = 76
        for line in ui.wrap(d, ui.keys(body), f, ui.W - 30):
            ui.centered(d, y, line, f)
            y += 20
        ui.centered(d, ui.H - 46, "No photos can be taken during export.", ui.font(12), ui.GREY)
        ui.hints(d, "", "X stop export")
        return img

    def datetime(self, v) -> Image.Image:
        img, d = ui.panel_screen("Date & time")
        vals = v.values
        parts = [(f"{vals['year']:04d}", 0), ("-", None), (f"{vals['month']:02d}", 1), ("-", None),
                 (f"{vals['day']:02d}", 2), ("  ", None), (f"{vals['hour']:02d}", 3), (":", None),
                 (f"{vals['minute']:02d}", 4)]
        f = ui.font(28, "bold")
        total = sum(ui.text_w(d, t, f) for t, _ in parts)
        x, y = (ui.W - total) // 2, 66
        for text, idx in parts:
            w = ui.text_w(d, text, f)
            if idx == v.field:
                d.rounded_rectangle([x - 3, y - 2, x + w + 3, y + 34], 4, fill=ui.ACCENT)
                d.text((x, y), text, font=f, fill=(0, 0, 0))
            else:
                d.text((x, y), text, font=f, fill=ui.WHITE if idx is not None else ui.GREY)
            x += w
        ui.centered(d, 114, f"Setting: {v.NAMES[v.field]}", ui.font(13), ui.ACCENT)
        if v.synced:
            note, col = "Clock is synced from the network", ui.GREEN
        else:
            note, col = "No network time - set the clock here", ui.GREY
        ui.centered(d, 148, note, ui.font(12), col)
        ui.centered(d, 168, "Seconds are set to 00", ui.font(11), ui.GREY)
        last = v.field == len(v.FIELDS) - 1
        ui.hints(d, "A −  B +", "Y save · X cancel" if last else "Y next · X cancel")
        return img

    def connection(self, v) -> Image.Image:
        app = v.app
        st = app.network.status
        img, d = ui.panel_screen("Wi-Fi & Remote")
        f, fb = ui.font(12), ui.font(13, "bold")
        lines = [(st.summary, fb, ui.GREEN if st.connected else ui.ACCENT if st.busy else ui.GREY)]
        if st.hotspot:
            lines.append((f"Password: {app.s.hotspot_password}", f, ui.WHITE))
            if app.s.web:
                lines.append(("Join another network: phone page › Wi-Fi", f, ui.GREY))
        if st.ip:
            lines.append((f"Address: {st.ip}", f, ui.WHITE))
        if not app.s.web:
            lines.append(("Phone access is off", fb, ui.RED))
            lines.append(("Turn it on in this menu", f, ui.GREY))
        elif app.web_url:
            lines.append((app.web_url, fb, ui.ACCENT))
        else:
            lines.append(("Waiting for the network…", f, ui.GREY))
        codes = v._codes()
        text_w = ui.W - 12 if not codes else 164
        y = 32
        for text, font_, col in lines:
            for part in ui.wrap(d, text, font_, text_w):
                d.text((10, y), part, font=font_, fill=col)
                y += 18
        if codes:
            v.page %= len(codes)
            caption, data = codes[v.page]
            if ui.qr(d, data, ui.W - 146, 30, 140):
                for i, part in enumerate(ui.wrap(d, caption, ui.font(11), 140)[:2]):
                    tw = ui.text_w(d, part, ui.font(11))
                    d.text((ui.W - 76 - tw // 2, 174 + i * 14), part, font=ui.font(11), fill=ui.GREY)
            else:
                d.text((10, y + 6), "Install python3-segno for QR codes", font=f, fill=ui.GREY)
        ui.hints(d, "A/B next code" if len(codes) > 1 else "", "X back")
        return img

    def busy(self, v) -> Image.Image:
        img, d = ui.panel_screen("Please wait")
        dots = "." * (int(time.monotonic() * 2) % 4)
        ui.centered(d, 105, v.message + dots, ui.font(18, "bold"))
        return img

    def connection_pages(self, v) -> int:
        return max(1, len(v._codes()))

    def toast(self, frame: Image.Image, text: str, colour) -> Image.Image:
        layer, d = ui.overlay(frame)
        f = ui.font(14, "bold")
        tw = ui.text_w(d, text, f)
        x0, y0 = (ui.W - tw) // 2 - 10, 30
        d.rounded_rectangle([x0, y0, x0 + tw + 20, y0 + 26], 6, fill=(0, 0, 0, 200))
        d.text((x0 + 10, y0 + 5), text, font=f, fill=colour)
        return ui.flatten(frame, layer)

    def message(self, title: str, text: str, colour=None, footer: str = "") -> Image.Image:
        img, d = ui.panel_screen(title)
        if footer:  # error screen: wrapped text, footer at the bottom
            f = ui.font(14)
            for i, line in enumerate(ui.wrap(d, text, f, ui.W - 24)[:7]):
                d.text((12, 40 + i * 22), line, font=f, fill=colour or ui.WHITE)
            d.text((12, ui.H - 24), footer, font=ui.font(12), fill=ui.GREY)
        else:
            ui.centered(d, 105, text, ui.font(18, "bold"), colour or ui.WHITE)
        return img
