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

# logical button -> bonnet input that produces it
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
    rig.tick(0.01)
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
    press("X")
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
