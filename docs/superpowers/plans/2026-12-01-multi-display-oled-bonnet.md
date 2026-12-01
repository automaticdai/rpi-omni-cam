# Multiple displays (Adafruit 128×64 OLED Bonnet) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run omnicam on either the Pimoroni Display HAT Mini (unchanged) or the Adafruit 128×64 OLED Bonnet, picked at startup, with a full 128×64 monochrome UI.

**Architecture:** Screen classes in `screens.py` keep their state and `on_button`. Their `render()` delegates to `app.renderer`, which is either `HatMiniRenderer` (today's drawing code moved verbatim) or `BonnetRenderer` (new). A display backend exposes a `profile` name. That name selects the renderer and a physical→logical keymap, so the bonnet's seven inputs collapse onto logical A/B/X/Y and `ButtonTracker` is untouched.

**Tech Stack:** Python 3, Pillow, numpy, picamera2, `displayhatmini` (HAT Mini), `luma.oled` + `smbus2` (bonnet), RPi.GPIO API via `rpi-lgpio`, pygame (sim), pytest.

**Spec:** `docs/superpowers/specs/2026-12-01-multi-display-oled-bonnet-design.md`

## Global Constraints

- HAT Mini output must stay pixel-identical: every PNG from `scripts/screenshots.py` matches the pre-refactor baseline.
- All 93 existing tests pass unchanged (they use a fake display with no `profile` attribute, which means `"hatmini"`).
- Bonnet: SSD1306 128×64, I2C bus 1, address `0x3C`, no reset pin. Inputs are BCM, active-low, pull-up: up 17, down 22, left 27, right 23, centre 4, button A 5, button B 6.
- Bonnet input map: up→A, down→B, centre/right/button B→Y, left/button A→X. `rotate180` swaps up↔down and left↔right; `left_handed` swaps button A↔B.
- Bonnet hint labels: A→`▲`, B→`▼`, X→`◀`, Y→`●`. The printed A/B never appear in hints.
- Setting `display: "auto" | "hatmini" | "bonnet"`, default `"auto"`. It is config file or `--display` only and never in the on-device menu. If a forced display isn't detected, log a warning and use auto-detect.
- `install.sh` enables I2C and leaves the bus at 400 kHz (the INA219 at `0x43` shares bus 1). It keeps the HAT Mini SPI setup.
- The bonnet Wi-Fi & Remote screen is text only, with no QR codes.
- The bonnet minimum text height is about 8 px. Text never draws past the 128 px edge; it is truncated with `…`.
- The bonnet renderer does not support `histogram`, `peaking` or `zebras` (`unsupported = frozenset({"histogram", "peaking", "zebras"})`). Those menu items, quick tiles and Fn options are hidden on the bonnet, and the settings are kept.

## Review Focus

1. A long label or value (e.g. a web URL, "Exposure comp.", a long filter name) must be truncated with `…` inside 128 px, not clipped mid-glyph or overflowing. Pinned in Task 5 (`test_fit_text_never_exceeds_width`).
2. A long list (picker with 10+ options, a tab with 6 items) must keep the selected row visible at every position. Pinned in Task 5 (`test_list_window_keeps_selection_visible`).
3. A settings file from a HAT Mini camera with `zebras`/`peaking`/`histogram` on, or a remembered `menu_pos`/`quick_pos` that points past the gated list, must still render without errors and must clamp the position. Pinned in Task 4 (`test_gated_positions_are_clamped`) and Task 5 (`test_bonnet_live_view_ignores_gated_aids`).
4. `rotate180` and `left_handed` both on at once on the bonnet. Pinned in Task 2 (`test_bonnet_keymap_rotated_and_left_handed`).
5. An I2C probe that fails in an unexpected way (no `smbus2`, no `/dev/i2c-1`, permission denied) must mean "no bonnet", not a crash. Pinned in Task 3 (`test_probe_errors_mean_no_bonnet`).

---

### Task 1: Renderer seam; move HAT Mini drawing out of screens

**Files:**
- Create: `omnicam/render/__init__.py`, `omnicam/render/hatmini.py`
- Modify: `omnicam/screens.py` (all `render`, `_render_picker`, `_render_video`, `_details`, `_tab_bar`, `_help`, `_fit`, `_focus_layer`), `omnicam/app.py` (`__init__`, `_draw_toast`, `power_off`, `_save` line ~723, `double1` handling line ~877), `omnicam/__main__.py` (`_show_error`)
- Test: `tests/test_render.py`

**Interfaces:**
- Produces, in `omnicam/render/__init__.py`:
  - `class Renderer` (base class), with attributes `name: str`, `size: tuple[int, int]`, `unsupported: frozenset[str]` and `key_labels: Optional[dict[str, str]]` (`None` means "derive from the keymap").
  - Methods, each `(self, view) -> Image.Image`: `live`, `review`, `menu` (also covers the picker), `quick`, `playback` (also covers the video player), `confirm`, `info`, `welcome`, `export`, `datetime`, `connection`, `busy`.
  - `connection_pages(self, view) -> int`.
  - `toast(self, frame: Image.Image, text: str, colour) -> Image.Image`.
  - `message(self, title: str, text: str, colour=None, footer: str = "") -> Image.Image`.
  - `make_renderer(profile: str) -> Renderer`, which maps `"hatmini"` and `"bonnet"` to their renderer and raises `ValueError` for anything else.
- Produces: `App.renderer` (set in `__init__` from `getattr(display, "profile", "hatmini")`).
- Produces: `Screen.RENDER: str` class attribute naming the renderer method. `Screen.render()` returns `getattr(self.app.renderer, self.RENDER)(self)`.

- [ ] **Step 1: Capture the HAT Mini baseline before touching code**

Run: `.venv/bin/python scripts/screenshots.py --out /tmp/claude-1000/-home-yfrl-projects-rpi-omni-cam/143fd72e-b28f-4051-8b1c-97364f580d72/scratchpad/omnicam-baseline --scale 1`
Expected: one path printed per screenshot and no traceback.

- [ ] **Step 2: Write the failing test**

```python
# tests/test_render.py
from omnicam.render import make_renderer
import pytest

def test_make_renderer_profiles():
    r = make_renderer("hatmini")
    assert r.name == "hatmini" and r.size == (320, 240) and r.unsupported == frozenset()
    with pytest.raises(ValueError):
        make_renderer("vga")

def test_app_uses_hatmini_renderer_for_plain_display(rig):
    assert rig.app.renderer.name == "hatmini"
```

Move the `rig` fixture, `Rig`, `FakeDisplay` and `Clock` from `tests/test_app.py` into `tests/conftest.py` so both test files share them. `FakeDisplay` gets an `expect_size=(320, 240)` constructor argument, which replaces the hard-coded assert.

- [ ] **Step 3: Run it to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_render.py -q`
Expected: FAIL with `ModuleNotFoundError: omnicam.render`.

- [ ] **Step 4: Implement the seam**

- Move each screen's drawing body into the matching `HatMiniRenderer` method, unchanged apart from `self.` becoming `v.`. This includes `_focus_layer`, whose cache now lives on the renderer, keyed by view `id`.
- `HatMiniRenderer.quick` calls `self.live(v.app._live)` for its background.
- `connection_pages` returns `max(1, len(v._codes()))`. `ConnectionView.on_button` uses `self.app.renderer.connection_pages(self)` instead of its own count.
- In `app.py`:
  - `_draw_toast` becomes a call to `self.renderer.toast(...)`.
  - The "Turning off…" screen becomes `self.renderer.message("omnicam", "Turning off…")`.
  - `ui.W, ui.H` in the thumbnail code become `self.renderer.size`.
- `PlaybackView` uses `self.app.renderer.size` for `im.draft` and `Player(...)`.
- `_show_error` in `__main__.py` takes a renderer and calls `renderer.message("Error", message, colour=ui.RED, footer="Retrying shortly…")`.
- `ui.py` stays as the 320×240 helper module used by `hatmini.py`. `screens.py`, `app.py` and `__main__.py` must no longer reference `ui.W`, `ui.H` or any drawing helper. They may still use `ui.keys` and the colour constants.

- [ ] **Step 5: Run all tests**

Run: `.venv/bin/python -m pytest -q`
Expected: 95 passed.

- [ ] **Step 6: Check pixel identity**

Run: `.venv/bin/python scripts/screenshots.py --out /tmp/claude-1000/-home-yfrl-projects-rpi-omni-cam/143fd72e-b28f-4051-8b1c-97364f580d72/scratchpad/omnicam-after --scale 1`, then

```bash
.venv/bin/python -c "
from pathlib import Path; from PIL import Image, ImageChops
a, b = Path('/tmp/claude-1000/-home-yfrl-projects-rpi-omni-cam/143fd72e-b28f-4051-8b1c-97364f580d72/scratchpad/omnicam-baseline'), Path('/tmp/claude-1000/-home-yfrl-projects-rpi-omni-cam/143fd72e-b28f-4051-8b1c-97364f580d72/scratchpad/omnicam-after')
bad = [p.name for p in sorted(a.glob('*.png')) if ImageChops.difference(Image.open(p).convert('RGB'), Image.open(b / p.name).convert('RGB')).getbbox()]
print('DIFF', bad or 'none')"
```

Expected: `DIFF none`.

- [ ] **Step 7: Commit**

```bash
git add omnicam tests
git commit -m "Move HAT Mini drawing behind a renderer interface"
```

---

### Task 2: Physical → logical input maps per display

**Files:**
- Create: `omnicam/inputs.py`
- Modify: `omnicam/app.py` (`update_keymap`)
- Test: `tests/test_units.py`

**Interfaces:**
- Produces: `keymap(profile: str, rotate180: bool, left_handed: bool) -> dict[str, str]`. It maps physical input names to logical `"A"|"B"|"X"|"Y"`.
  - HAT Mini physical names: `A B X Y`. The logic is today's `update_keymap`, moved here.
  - Bonnet physical names: `up down left right centre btn_a btn_b`.
- Produces: `key_labels(profile: str, mapping: dict[str, str]) -> dict[str, str]`, which returns labels for the logical buttons.
  - HAT Mini: the inverse of the mapping (as today).
  - Bonnet: `{"A": "▲", "B": "▼", "X": "◀", "Y": "●"}` regardless of the mapping.
- Produces: `BONNET_PINS: dict[str, int] = {"up": 17, "down": 22, "left": 27, "right": 23, "centre": 4, "btn_a": 5, "btn_b": 6}`.
- `App.update_keymap()` uses these. `ui.MIRRORED` is `left_handed and profile == "hatmini"`.

- [ ] **Step 1: Write the failing tests**

```python
from omnicam.inputs import keymap, key_labels

def test_hatmini_keymap_matches_old_behaviour():
    assert keymap("hatmini", False, False) == {b: b for b in "ABXY"}
    assert keymap("hatmini", True, False) == {"A": "Y", "B": "X", "X": "B", "Y": "A"}
    assert keymap("hatmini", False, True) == {"A": "X", "B": "Y", "X": "A", "Y": "B"}

def test_bonnet_keymap_default():
    assert keymap("bonnet", False, False) == {
        "up": "A", "down": "B", "left": "X", "right": "Y", "centre": "Y", "btn_a": "X", "btn_b": "Y"}

def test_bonnet_keymap_rotated_and_left_handed():
    m = keymap("bonnet", True, True)
    assert (m["up"], m["down"], m["left"], m["right"]) == ("B", "A", "Y", "X")
    assert (m["btn_a"], m["btn_b"], m["centre"]) == ("Y", "X", "Y")

def test_bonnet_labels_are_glyphs():
    assert key_labels("bonnet", keymap("bonnet", True, True)) == {"A": "▲", "B": "▼", "X": "◀", "Y": "●"}
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_units.py -q -k keymap`
Expected: FAIL with `ModuleNotFoundError: omnicam.inputs`.

- [ ] **Step 3: Implement `omnicam/inputs.py` and switch `App.update_keymap` to it**

`App.update_keymap` reads `getattr(self.display, "profile", "hatmini")`.

- [ ] **Step 4: Run all tests**

Run: `.venv/bin/python -m pytest -q`
Expected: all pass, including `test_left_handed_mirrors_the_buttons` and `test_upside_down_rotates_screen_and_buttons`, unchanged.

- [ ] **Step 5: Commit**

`git commit -m "Map physical inputs to logical buttons per display"`

---

### Task 3: Choosing the display; `display` setting; simulator profiles

**Files:**
- Create: `omnicam/detect.py`
- Modify: `omnicam/config.py` (add the `display` field and validate it in `load`), `omnicam/__main__.py` (add `--display`, pick the backend), `omnicam/display.py` (`HatDisplay.profile = "hatmini"`, `SimDisplay(profile)`)
- Test: `tests/test_units.py`

**Interfaces:**
- Produces: `probe_bonnet(bus: int = 1, address: int = 0x3C) -> bool`. It returns `True` only if `smbus2.SMBus(bus).read_byte(address)` succeeds. Any exception, including `ImportError`, returns `False`.
- Produces: `choose_display(setting: str, override: Optional[str], probe: Callable[[], bool]) -> str`, which returns `"hatmini"` or `"bonnet"`. The wanted value is `override or setting`.
  - `"auto"`: `"bonnet"` if the probe succeeds, else `"hatmini"`.
  - `"bonnet"` with the probe failing: log a warning and fall back to auto (→ `"hatmini"`).
  - `"hatmini"` with the probe succeeding: log a warning and fall back to auto (→ `"bonnet"`).
  - Any other value: treated as `"auto"`.
- Produces: `SimDisplay(profile: str = "hatmini")`.
  - `"hatmini"`: today's window. `pressed()` returns `A B X Y`.
  - `"bonnet"`: a 128×64 window at 4× scale. The image is shown converted to `"1"` (white on black). `pressed()` returns `up down left right centre` from the arrow keys and Enter, and `btn_a btn_b` from `a`/`b`. `set_led` is stored; `set_backlight(0)` blanks the window. `profile` attribute set.
- `--display {hatmini,bonnet}` applies on the Pi and in `--sim`. In `--sim`, `auto` means `"hatmini"`, and no probe runs.
- `Settings.display: str = "auto"`. `load()` resets unknown values to `"auto"`.

- [ ] **Step 1: Write the failing tests**

```python
from omnicam.detect import choose_display, probe_bonnet

def test_choose_display():
    yes, no = (lambda: True), (lambda: False)
    assert choose_display("auto", None, yes) == "bonnet"
    assert choose_display("auto", None, no) == "hatmini"
    assert choose_display("bonnet", None, no) == "hatmini"      # forced but missing
    assert choose_display("hatmini", None, yes) == "bonnet"     # forced but bonnet found
    assert choose_display("hatmini", "bonnet", yes) == "bonnet"  # --display wins
    assert choose_display("weird", None, no) == "hatmini"

def test_probe_errors_mean_no_bonnet(monkeypatch):
    import builtins, sys
    monkeypatch.setitem(sys.modules, "smbus2", None)   # ImportError
    assert probe_bonnet() is False

def test_display_setting_default_and_validation(tmp_path):
    from omnicam.config import Settings
    p = tmp_path / "s.json"; p.write_text('{"display": "vga"}')
    assert Settings().display == "auto" and Settings.load(p).display == "auto"
```

Also add a test in which a fake `smbus2` module's `SMBus(...).read_byte` raises `PermissionError`. Expected: `False`.

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_units.py -q -k "display or probe"`
Expected: FAIL with `ModuleNotFoundError: omnicam.detect`.

- [ ] **Step 3: Implement `detect.py`, the setting, `SimDisplay(profile)` and `__main__` wiring**

On the Pi, `__main__` builds `BonnetDisplay()` (from Task 6) for `"bonnet"`. Until Task 6 lands, the import raises with a clear message.

- [ ] **Step 4: Run all tests, then smoke-test the HAT Mini simulator**

Run: `.venv/bin/python -m pytest -q`. Expected: all pass.
Run: `SDL_VIDEODRIVER=dummy timeout 5 .venv/bin/python -m omnicam --sim --photo-dir /tmp/claude-1000/-home-yfrl-projects-rpi-omni-cam/143fd72e-b28f-4051-8b1c-97364f580d72/scratchpad/omnicam-sim; echo $?`. Expected: `124` (still running when killed) and no traceback.

- [ ] **Step 5: Commit**

`git commit -m "Pick the display at startup: auto-detect, setting and --display"`

---

### Task 4: Feature gating in menus

**Files:**
- Modify: `omnicam/menu.py`, `omnicam/screens.py` (`MenuView`, `QuickMenuView`), `omnicam/app.py` (where Fn options are cycled, if it reads `FN_ACTIONS` directly)
- Test: `tests/test_app.py`

**Interfaces:**
- Consumes: `app.renderer.unsupported` (Task 1).
- Produces, in `omnicam/menu.py`:
  - `visible(items: list, hidden: frozenset[str]) -> list`. It drops each `Choice` whose `key` is in `hidden`, and from `fn_button`/`fn_button_long` it drops options whose value is in `hidden`. It returns new `Choice` objects (via `dataclasses.replace`) and never mutates the module-level ones. `Section`s are filtered recursively.
  - `quick_tiles(hidden: frozenset[str]) -> list[Choice]`.
- `MenuView.items` returns `visible(...)` of the tab or page. `QuickMenuView` uses a `tiles` property in place of `QUICK`.
- Positions are clamped: `MenuView.__init__` clamps `self.row` to the gated tab length, and `QuickMenuView.__init__` clamps `self.index`.
- `HatMiniRenderer.quick` iterates `v.tiles`.

- [ ] **Step 1: Write the failing tests**

Use a rig whose `app.renderer.unsupported` is set to `frozenset({"zebras", "peaking", "histogram"})` (assign it after construction).

```python
def test_gated_items_hidden(rig):
    rig.app.renderer.unsupported = frozenset({"zebras", "peaking", "histogram"})
    rig.long("A")
    m = rig.app.screen
    m.tab = 2  # FOCUS
    keys = [i.key for i in m.items if hasattr(i, "key")]
    assert keys == ["af_mode", "grid"]
    fn = next(i for i in menu.visible(menu.TABS[6].items, rig.app.renderer.unsupported)
              if getattr(i, "label", "") == "Controls").items[0]
    assert all(v not in ("zebras", "peaking", "histogram") for v, _ in fn.options)

def test_gated_positions_are_clamped(rig):
    rig.app.renderer.unsupported = frozenset({"zebras", "peaking", "histogram"})
    rig.app.menu_pos = (2, 4)      # was HISTOGRAM
    rig.long("A")
    assert rig.app.screen.index < len(rig.app.screen.items)
    rig.app.quick_pos = 99
    rig.app.back_to_live(); rig.press("A")
    assert rig.app.screen.choice in rig.app.screen.tiles
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_app.py -q -k gated`
Expected: FAIL (`AttributeError: module 'omnicam.menu' has no attribute 'visible'`).

- [ ] **Step 3: Implement `visible`, `quick_tiles` and the screen changes**

- [ ] **Step 4: Run all tests and repeat the Task 1 pixel-identity check**

Expected: all pass, and `DIFF none`.

- [ ] **Step 5: Commit**

`git commit -m "Hide menu items a display can't show"`

---

### Task 5: The 128×64 bonnet renderer

**Files:**
- Create: `omnicam/render/bonnet.py`, `omnicam/render/mono.py` (1-bit drawing helpers)
- Modify: `omnicam/render/__init__.py` (register `"bonnet"`), `omnicam/screens.py` (`InfoView` scroll), `omnicam/app.py` (`led()` records `self.led_rgb`)
- Test: `tests/test_render.py`

**Interfaces:**
- Consumes: `Renderer` (Task 1), `menu.visible`/`v.tiles` (Task 4), `ui.keys`/`ui.wrap`/`ui.font`.
- Produces: `BonnetRenderer` with `name = "bonnet"`, `size = (128, 64)` and `unsupported = frozenset({"histogram", "peaking", "zebras"})`. Every method returns a mode `"1"` image of exactly 128×64.
- Produces, in `mono.py`:
  - `fit_text(d, text: str, font, width: int) -> str`, which truncates with `…` so that `text_w <= width`.
  - `list_window(n: int, selected: int, visible: int) -> int`, which returns the first visible index.
  - `dither(img: Image.Image, size=(128, 64)) -> Image.Image`: letterbox, then convert to `"L"`, then to `"1"` with Floyd–Steinberg.
  - `inverted_bar(d, box)` and `xor_line(img, xy)`, used for grid lines over the dithered image.
- `InfoView` gets `self.scroll = 0`, and A/B press/repeat change it by ∓1. The renderer clamps it, and the HAT Mini renderer ignores it (it always fits).
- `App.led(rgb, seconds)` sets `self.led_rgb = rgb` and resets it to `(0, 0, 0)` where the LED is switched off in `_housekeeping`, `power_on` and `power_off`.
- `BonnetRenderer.connection_pages(v)` is the number of 4-line text pages built from the same lines as the HAT Mini version, without QR codes. `ConnectionView.page` indexes them.

**Layouts** (the font is the builder's call; at least about 8 px tall):

| Screen | Layout |
|---|---|
| Live | Top bar (rows 0–8, inverted bar): the mode, then shots left, REC m:ss, TL n/N or video minutes, with the battery % on the right. Middle: the dithered preview. The grid is XOR lines; non-native aspect crops are a dotted frame. Bottom bar (rows 55–63): shutter, ISO and EV, plus focus in MF; the selected item is inverted while adjusting. A 5-tick meter sits above the bottom bar when `meter_ev` is set. The countdown is a large centred number; "Saving…" or "Exposing… Ns" is centred. A 3×3 filled square is drawn at the top-right of the preview while `any(app.led_rgb)`. When magnified (`app.magnify > 1`), "2×"/"4×" goes in the top bar. A double-exposure ghost is a 50 % blend before dithering. |
| Quick | One tile: the title `QUICK i/n`, the tile name, and the value as `◀ value ▶` when editing (otherwise just the value), with the hint line `▲▼ move ● change ◀ back`. No live view behind it. |
| Menu | One title row (the tab names with the current one inverted, or `TAB › Page`), then 4 rows with the selection inverted, labels left and values right (via `fit_text`). When editing, the row shows `◀ value ▶`. The bottom row is the help text, scrolled to its first line. |
| Picker | The title, 5 rows, `●` on the current value, with the selection inverted. |
| Playback | The dithered image, with `i/n` and the title on top. Info mode `basic` shows shutter/ISO/time at the bottom; `details` shows a full-screen text list (no histogram); `none` shows the image only. Video: a play/pause glyph, `m:ss/m:ss` and a 1 px progress line. |
| Review | The dithered thumb with an inverted `✓ Saved NAME` bottom bar. |
| Confirm, Info, Export, Date & time, Busy, Welcome, message | A title bar plus wrapped text in the body; Info scrolls with `v.scroll`. Date & time shows `YYYY-MM-DD HH:MM` with the current field inverted. Welcome shows `omnicam` and the version. |
| Connection | Text only, paged (A/B), with the hint `▲▼ page  ◀ back`. |
| Toast | An inverted bar across rows 10–20 when `colour` is `ui.RED` or `ui.ACCENT`, otherwise a white-outlined black box; the text goes through `fit_text`. |

- [ ] **Step 1: Write the failing tests**

```python
from omnicam.render import make_renderer
from omnicam.render.mono import fit_text, list_window

def test_fit_text_never_exceeds_width():
    from PIL import Image, ImageDraw
    from omnicam import ui, menu
    d = ImageDraw.Draw(Image.new("1", (128, 64)))
    f = ui.font(9)
    for c in menu.all_choices():
        for _, lbl in c.options:
            for text in (c.label, lbl, "http://192.168.4.1:8080/very/long/path"):
                t = fit_text(d, text, f, 60)
                assert ui.text_w(d, t, f) <= 60

def test_list_window_keeps_selection_visible():
    for n in range(1, 15):
        for sel in range(n):
            s = list_window(n, sel, 4)
            assert s <= sel < s + 4 and 0 <= s <= max(0, n - 4)

def test_every_screen_renders_on_bonnet(bonnet_rig):
    """Walk every screen (same route as scripts/screenshots.py) and check each frame."""
    for frame in bonnet_rig.walk_all_screens():
        assert frame.size == (128, 64) and frame.mode == "1"

def test_bonnet_live_view_ignores_gated_aids(bonnet_rig):
    for k, v in (("zebras", True), ("peaking", "red"), ("histogram", True), ("grid", "diagonal")):
        bonnet_rig.app.set_setting(k, v)
    bonnet_rig.tick()
    assert bonnet_rig.display.frames[-1].size == (128, 64)

def test_connection_is_text_only_and_paged(bonnet_rig):
    bonnet_rig.app.set_setting("web", True)
    bonnet_rig.app.run_action("wifi_info")
    v = bonnet_rig.app.screen
    assert bonnet_rig.app.renderer.connection_pages(v) >= 1
    bonnet_rig.press("down")                  # physical bonnet input
    assert v.page in range(bonnet_rig.app.renderer.connection_pages(v))
```

- Add a `bonnet_rig` fixture in `conftest.py`. It uses `FakeDisplay(expect_size=(128, 64))` with `profile = "bonnet"`, and `press()` takes bonnet physical names.
- Add `walk_all_screens()`, which yields one frame each for: welcome, live (P and M while adjusting), quick and quick-edit, menu and menu-edit, picker, the SETUP page, date/time, camera info scrolled to the end, confirm (the erase action), export, busy, connection, playback in all three info modes after taking a photo, review, and a toast.

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_render.py -q`
Expected: FAIL (`ModuleNotFoundError: omnicam.render.bonnet` / `ValueError` from `make_renderer("bonnet")`).

- [ ] **Step 3: Implement `mono.py`, then `BonnetRenderer` method by method, then the `InfoView` scroll and `App.led_rgb`**

- [ ] **Step 4: Run all tests, and check legibility by eye in the sim**

Run: `.venv/bin/python -m pytest -q`. Expected: all pass.
Run: `.venv/bin/python -m omnicam --sim --display bonnet`. Walk every screen and confirm the text is legible at 4× and nothing overlaps. If the DejaVu text at the chosen size is mushy, switch `mono.py` to a pixel font and note it in the commit.

- [ ] **Step 5: Re-run the Task 1 pixel-identity check**

Expected: `DIFF none`. Running it with `--scale 1` must still give the HAT Mini output.

- [ ] **Step 6: Commit**

`git commit -m "Add the 128x64 monochrome renderer for the OLED Bonnet"`

---

### Task 6: `BonnetDisplay` hardware backend

**Files:**
- Modify: `omnicam/display.py` (add `BonnetDisplay`)
- Test: `tests/test_units.py`

**Interfaces:**
- Consumes: `BONNET_PINS` (Task 2).
- Produces: `BonnetDisplay(device=None, gpio=None)`.
  - `profile = "bonnet"`.
  - `device` defaults to `luma.oled.device.ssd1306(luma.core.interface.serial.i2c(port=1, address=0x3C))`.
  - `gpio` defaults to the `RPi.GPIO` module. All `BONNET_PINS` are set up as inputs with pull-ups.
- Methods:
  - `show(img)` converts the image to `"1"`. If its bytes equal the last frame sent, it does nothing. Otherwise it hands the frame to a background sender thread, which calls `device.display(img)`. While a frame is in flight, a newer frame replaces the queued one instead of waiting.
  - `pressed() -> set[str]` returns the names whose pin reads 0.
  - `set_led(...)` is a no-op.
  - `set_backlight(level)`: if `level <= 0`, call `device.hide()`. Otherwise call `device.show()` and `device.contrast(max(1, round(level * 255)))`.
  - `poll_quit() -> False`.
  - `close()` stops the thread, clears and hides the device, and calls `gpio.cleanup()`.
  - `timings` dict, as on `HatDisplay`.

- [ ] **Step 1: Write the failing tests (fake device and fake GPIO)**

```python
class FakeOled:
    def __init__(self): self.frames, self.calls = [], []
    def display(self, img): self.frames.append(img.tobytes())
    def hide(self): self.calls.append("hide")
    def show(self): self.calls.append("show")
    def contrast(self, v): self.calls.append(("contrast", v))
    def clear(self): self.calls.append("clear")

class FakeGPIO:
    BCM, IN, PUD_UP = "BCM", "IN", "PUD_UP"
    def __init__(self): self.low = set()
    def setmode(self, m): pass
    def setup(self, pin, mode, pull_up_down=None): pass
    def input(self, pin): return 0 if pin in self.low else 1
    def cleanup(self): pass

def test_bonnet_display_skips_unchanged_frames_and_reads_pins():
    from PIL import Image
    from omnicam.display import BonnetDisplay
    dev, gpio = FakeOled(), FakeGPIO()
    disp = BonnetDisplay(device=dev, gpio=gpio)
    img = Image.new("1", (128, 64))
    disp.show(img); disp.show(img); disp.close()
    assert len(dev.frames) == 1
    gpio.low = {17, 5}
    assert BonnetDisplay(device=FakeOled(), gpio=gpio).pressed() == {"up", "btn_a"}

def test_bonnet_backlight_maps_to_contrast_and_off():
    dev = FakeOled()
    disp = BonnetDisplay(device=dev, gpio=FakeGPIO())
    disp.set_backlight(0.5); disp.set_backlight(0)
    assert ("contrast", 128) in dev.calls and dev.calls[-1] == "hide"
```

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_units.py -q -k bonnet`
Expected: FAIL (`ImportError: cannot import name 'BonnetDisplay'`).

- [ ] **Step 3: Implement `BonnetDisplay`**

Import `luma` and `RPi.GPIO` lazily inside `__init__`, only when they weren't injected, so the tests and the sim never need them.

- [ ] **Step 4: Run all tests**

Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "Add the OLED Bonnet display and button backend"`

---

### Task 7: Install, screenshots, docs

**Files:**
- Modify: `scripts/install.sh`, `scripts/screenshots.py`, `README.md`, `docs/test-checklist.md`
- Create: `docs/screenshots/bonnet/*.png` (generated)

**Interfaces:**
- Consumes: everything above.
- `screenshots.py --display bonnet` uses a display with `profile = "bonnet"` and presses bonnet physical names, mapping each logical press through the inverse of `keymap("bonnet", False, False)` (A→`up`, B→`down`, X→`left`, Y→`centre`). Its default output directory becomes `docs/screenshots/bonnet/`, and the default scale is 4.

- [ ] **Step 1: Update `install.sh`**

- Under a new heading `"==> Enabling I2C (OLED Bonnet, battery boards)"`, run `raspi-config nonint do_i2c 0`, and set `REBOOT=1` if `^dtparam=i2c_arm=on` was missing from `$CONFIG`. Do not touch `i2c_arm_baudrate`.
- Add `luma.oled` to the venv's `pip install --upgrade --no-deps` line, alongside `luma.core` and `smbus2`, keeping the existing pattern.
- Check with `bash -n scripts/install.sh` (expected: no output).

- [ ] **Step 2: Add `--display` to `screenshots.py` and generate the bonnet set**

Run: `.venv/bin/python scripts/screenshots.py --display bonnet`
Expected: the PNGs are written under `docs/screenshots/bonnet/`. Open three of them (live view, menu, connection) and check that they look right.

Also run the default HAT Mini mode and confirm `git status docs/screenshots/*.png` shows no changes.

- [ ] **Step 3: Update `README.md`**

- Hardware table: add an "Adafruit 128×64 OLED Bonnet" row ("1-bit OLED, 5-way joystick + 2 buttons; alternative to the Display HAT Mini").
- Under Buttons: add a bonnet controls table with the rows from the spec's Inputs table.
- Under Setup: note that the display is auto-detected, and that `"display"` in the settings file or `--display` overrides it.
- Add a short bonnet screenshot row.

- [ ] **Step 4: Update `docs/test-checklist.md`**

Add a "128×64 OLED Bonnet" section with these on-device checks:
- auto-detect picks the bonnet, and forced `hatmini` falls back with a warning in the journal
- every joystick direction and both buttons
- the 3 s power hold on button B and on joystick centre
- rotate180 and left-handed
- the screen-off timer and brightness (contrast)
- live view frame rate (record the `perf` log line)
- battery readings still work with an INA219 attached
- Wi-Fi & Remote text pages

- [ ] **Step 5: Run the full test suite one last time**

Run: `.venv/bin/python -m pytest -q`. Expected: all pass.

- [ ] **Step 6: Commit**

`git commit -m "Document and install the OLED Bonnet; bonnet screenshots"`
