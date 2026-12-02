"""Renderers: the per-display drawing behind the screens."""

import pytest

from omnicam.render import make_renderer


def test_make_renderer_profiles():
    r = make_renderer("hatmini")
    assert r.name == "hatmini" and r.size == (320, 240) and r.unsupported == frozenset()
    with pytest.raises(ValueError):
        make_renderer("vga")


def test_app_uses_hatmini_renderer_for_plain_display(rig):
    assert rig.app.renderer.name == "hatmini"


# ---- 128x64 OLED Bonnet ---------------------------------------------------------
from PIL import Image, ImageDraw  # noqa: E402

from omnicam import menu, ui  # noqa: E402
from omnicam.render.mono import fit_text, list_window  # noqa: E402
from omnicam.screens import LiveView, MenuView, PlaybackView, QuickMenuView  # noqa: E402

# logical button -> bonnet input that produces it (X: back, via stick left)
PHYS = {"A": "up", "B": "down", "X": "left", "Y": "centre"}


def test_bonnet_renderer_profile():
    r = make_renderer("bonnet")
    assert r.name == "bonnet" and r.size == (128, 64)
    assert r.unsupported == frozenset({"histogram", "peaking", "zebras"})


def test_fit_text_never_exceeds_width():
    d = ImageDraw.Draw(Image.new("1", (128, 64)))
    for f in (ui.font(10), ui.font(9, "mono")):
        for c in menu.all_choices():
            for _, lbl in c.options:
                for text in (c.label, lbl, "http://192.168.4.1:8080/very/long/path"):
                    t = fit_text(d, text, f, 60)
                    assert ui.text_w(d, t, f) <= 60
                    assert t == text or t.endswith("…")


def test_list_window_keeps_selection_visible():
    for n in range(1, 15):
        for sel in range(n):
            s = list_window(n, sel, 4)
            assert s <= sel < s + 4 and 0 <= s <= max(0, n - 4)


def _frame(rig):
    rig.app._redraw = True
    rig.tick(0.01)
    if hasattr(rig, "seen"):
        rig.seen.add(type(rig.app.screen).__name__)
    return rig.display.frames[-1]


def walk_all_screens(rig):
    """One frame of every screen, driven with bonnet inputs."""
    app = rig.app
    rig.seen = set()

    def press(b, hold=0.1):
        rig.press(PHYS[b], hold)

    app.power_on()
    yield "welcome", _frame(rig)
    rig.tick(2.5)
    yield "live", _frame(rig)
    app.set_setting("mode", "M")
    press("Y")
    yield "live-adjust", _frame(rig)
    rig.press("btn_a")  # the shutter
    rig.finish_job()
    yield "review", _frame(rig)
    rig.tick(2)
    app.set_setting("mode", "P")
    press("A")
    yield "quick", _frame(rig)
    press("Y")
    press("B")
    yield "quick-edit", _frame(rig)
    press("X")
    press("X")
    press("A", hold=0.8)
    yield "menu", _frame(rig)
    press("Y")
    yield "menu-edit", _frame(rig)
    press("X")
    m = app.screen
    m.tab, m.row = 3, 0  # STY: the filter list opens a picker
    press("Y")
    assert m.picker is not None
    yield "picker", _frame(rig)
    press("X")
    m.tab, m.row = 6, 4  # SETUP › Storage
    press("Y")
    yield "setup-page", _frame(rig)
    press("X")
    app.run_action("datetime")
    yield "datetime", _frame(rig)
    press("X")
    app.run_action("camera_info")
    for _ in range(12):
        press("B")
    yield "camera-info", _frame(rig)
    press("X")
    app.run_action("erase")
    yield "confirm", _frame(rig)
    press("X")
    app.set_setting("web", True)
    app.run_action("wifi_info")
    yield "connection", _frame(rig)
    press("B")
    yield "connection-2", _frame(rig)
    press("X")
    app.back_to_live()
    press("B")  # function button: playback
    for i in range(3):
        yield f"playback-{i}", _frame(rig)
        press("Y")
    press("X")
    app.toast("Hello there, this is a long toast message", ui.RED)
    yield "toast", _frame(rig)
    from omnicam.screens import BusyView, ExportView
    app.open(BusyView(app, "Erasing"))
    yield "busy", _frame(rig)
    app.open(ExportView(app))
    yield "export", _frame(rig)


def test_every_screen_renders_on_bonnet(bonnet_rig):
    for name, frame in walk_all_screens(bonnet_rig):
        assert frame.size == (128, 64) and frame.mode == "1", name
    assert bonnet_rig.seen == {"WelcomeView", "LiveView", "ReviewView", "QuickMenuView", "MenuView",
                               "DateTimeView", "InfoView", "ConfirmView", "ConnectionView",
                               "PlaybackView", "BusyView", "ExportView"}


def test_bonnet_live_view_ignores_gated_aids(bonnet_rig):
    bonnet_rig.seen = set()
    for k, v in (("zebras", True), ("peaking", "red"), ("histogram", True), ("grid", "diagonal"),
                 ("aspect", "16:9")):
        bonnet_rig.app.set_setting(k, v)
    f = _frame(bonnet_rig)
    assert f.size == (128, 64) and f.mode == "1"


def test_connection_is_text_only_and_paged(bonnet_rig):
    app = bonnet_rig.app
    app.set_setting("web", True)
    app.run_action("wifi_info")
    v = app.screen
    pages = app.renderer.connection_pages(v)
    assert pages >= 1
    bonnet_rig.press("down")
    assert v.page == (1 % pages)


def test_bonnet_hints_use_glyphs(bonnet_rig):
    assert ui.keys("Y keep · X cancel") == "● keep · ◀ cancel"


def test_info_scrolls_with_up_down(bonnet_rig):
    bonnet_rig.seen = set()
    app = bonnet_rig.app
    app.run_action("camera_info")
    v = app.screen
    bonnet_rig.press("down")
    bonnet_rig.press("down")
    _frame(bonnet_rig)
    assert v.scroll >= 1
    for _ in range(40):
        bonnet_rig.press("down")
    _frame(bonnet_rig)
    top = v.scroll
    bonnet_rig.press("up")
    _frame(bonnet_rig)
    assert v.scroll == top - 1  # clamped at the end, so one press scrolls back


class TextSpy:
    """Records every string drawn (and its bounding box) while a frame renders."""

    def __init__(self, monkeypatch):
        self.calls = []
        real = ImageDraw.ImageDraw.text

        def spy(d, xy, text, *a, **kw):
            f = kw.get("font")
            self.calls.append((text, d.textbbox(xy, text, font=f) if f else None))
            return real(d, xy, text, *a, **kw)

        monkeypatch.setattr(ImageDraw.ImageDraw, "text", spy)

    @property
    def texts(self):
        return [t for t, _ in self.calls]


def test_bonnet_fn_labels_name_the_joystick(bonnet_rig, monkeypatch):
    app = bonnet_rig.app
    bonnet_rig.press("up", hold=0.8)
    m = app.screen
    m.tab, m.row = 6, 2  # SETUP › Controls
    bonnet_rig.press("centre")
    spy = TextSpy(monkeypatch)
    _frame(bonnet_rig)
    assert "▼ press" in spy.texts and "▼ hold" in spy.texts
    assert not any(t.startswith("B ") for t in spy.texts)
    bonnet_rig.press("centre")  # B press: a long list, opens a picker
    assert m.picker is not None
    spy.calls.clear()
    _frame(bonnet_rig)
    assert "▼ press" in spy.texts


def test_bonnet_menu_labels_are_not_squeezed(bonnet_rig, monkeypatch):
    """Labels that fit in half the width are drawn whole, even beside long values."""
    app = bonnet_rig.app
    bonnet_rig.press("up", hold=0.8)
    m = app.screen
    d = ImageDraw.Draw(Image.new("1", (128, 64)))
    f = ui.font(10)
    spy = TextSpy(monkeypatch)
    for tab in range(len(menu.TABS)):
        for row in range(len(m._tab_items(tab))):
            m.tab, m.row = tab, row
            spy.calls.clear()
            _frame(bonnet_rig)
            label = ui.keys(m.current.label)
            if ui.text_w(d, label, f) <= 64:
                assert label in spy.texts, (tab, row, label, spy.texts)


def test_bonnet_picker_rows_fit_on_screen(bonnet_rig, monkeypatch):
    app = bonnet_rig.app
    bonnet_rig.press("up", hold=0.8)
    m = app.screen
    m.tab, m.row = 3, 0  # filter picker
    bonnet_rig.press("centre")
    assert m.picker is not None
    spy = TextSpy(monkeypatch)
    for _ in range(len(m.picker.options)):
        spy.calls.clear()
        _frame(bonnet_rig)
        assert all(box[3] <= 64 for _, box in spy.calls if box), spy.calls
        bonnet_rig.press("down")


def test_cover_rect_fills_the_screen():
    from omnicam.render.mono import cover_rect
    assert cover_rect((2592, 1944), (128, 64)) == (0, -16, 128, 80)  # 4:3: top and bottom cut
    assert cover_rect((256, 64), (128, 64)) == (-64, 0, 192, 64)    # very wide: sides cut


def test_bonnet_live_view_fills_the_screen(bonnet_rig):
    """No letterbox bars: the picture reaches the left and right edges."""
    app = bonnet_rig.app
    app.set_setting("grid", "off")
    f = _frame(bonnet_rig)
    assert app.preview_raw.size[0] / app.preview_raw.size[1] < 2  # would be letterboxed
    for x in (1, 126):
        column = [f.getpixel((x, y)) for y in range(12, 46)]
        assert any(column), x


# ---- bonnet controls: shutter on button A, playback on button B, stick navigates ----
def test_bonnet_button_a_is_the_shutter_and_hold_is_timelapse(bonnet_rig):
    app = bonnet_rig.app
    bonnet_rig.press("btn_a")
    assert app.busy
    bonnet_rig.finish_job()
    assert len(bonnet_rig.photos()) == 1
    app.back_to_live()
    bonnet_rig.press("btn_a", hold=0.8)
    assert app.timelapse is not None
    bonnet_rig.press("btn_a", hold=0.8)
    assert app.timelapse is None


def test_bonnet_stick_left_never_shoots(bonnet_rig):
    app = bonnet_rig.app
    bonnet_rig.press("left")
    bonnet_rig.press("left", hold=0.8)
    assert not app.busy and app.timelapse is None and bonnet_rig.photos() == []
    assert isinstance(app.screen, LiveView)


def test_bonnet_adjust_with_left_and_right(bonnet_rig):
    app = bonnet_rig.app
    app.set_setting("mode", "M")  # adjusts shutter, then ISO
    v = app.screen
    bonnet_rig.press("right")
    assert v.adjusting and v.selected == "shutter"
    bonnet_rig.press("right")
    assert v.selected == "iso"
    bonnet_rig.press("left")
    assert v.adjusting and v.selected == "shutter"
    iso = app.s.iso
    bonnet_rig.press("right")
    bonnet_rig.press("up")
    assert app.s.iso != iso  # up/down change the selected value
    bonnet_rig.press("left")
    bonnet_rig.press("left")  # past the first value: adjusting ends
    assert not v.adjusting


def test_bonnet_button_b_toggles_playback(bonnet_rig):
    app = bonnet_rig.app
    bonnet_rig.press("btn_b")
    assert isinstance(app.screen, PlaybackView)
    bonnet_rig.press("btn_b")
    assert isinstance(app.screen, LiveView)


def test_bonnet_button_a_leaves_menus_and_left_goes_back(bonnet_rig):
    app = bonnet_rig.app
    bonnet_rig.press("up", hold=0.8)
    assert isinstance(app.screen, MenuView)
    bonnet_rig.press("btn_a")
    assert isinstance(app.screen, LiveView) and not app.busy  # back to shooting, no photo
    bonnet_rig.press("up", hold=0.8)
    bonnet_rig.press("left")
    assert isinstance(app.screen, LiveView)
    bonnet_rig.press("up")
    assert isinstance(app.screen, QuickMenuView)
    bonnet_rig.press("left")
    assert isinstance(app.screen, LiveView)


def test_shutter_is_named_per_display(rig, bonnet_rig):
    # the HAT Mini rig's keymap was set first, then the bonnet rig's: rebuild each in turn
    rig.app.update_keymap()
    assert ui.keys("Hold {shutter} to stop timelapse") == "Hold X to stop timelapse"
    rig.app.set_setting("left_handed", True)
    assert ui.keys("Hold {shutter} to stop · Y keep") == "Hold A to stop · B keep"
    rig.app.set_setting("left_handed", False)
    bonnet_rig.app.update_keymap()
    assert ui.keys("Hold {shutter} to stop · Y keep") == "Hold A to stop · ● keep"
    assert "{shutter}" in menu.DRIVE.help or any("{shutter}" in t for t in menu.DRIVE.value_help.values())
