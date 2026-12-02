# Multiple displays: Adafruit 128×64 OLED Bonnet — design

Date: 2026-12-01 · Branch: `old-bonnet-128x64`

## Intent

omnicam should support more hardware. The first new display is the
**Adafruit 128×64 OLED Bonnet**, the screen the original `picam.py` used. The
Pimoroni Display HAT Mini keeps working exactly as it does today. Adding a
third display later should mean adding one backend and one drawing module,
without touching the screen logic.

## Goals

- One codebase, one install. The display is picked at startup.
- A full UI designed for 128×64 monochrome. It is not the 320×240 UI scaled
  down. Every screen the HAT Mini has (live view, quick menu, full menu,
  picker, playback, review, confirm, info, welcome, USB export, date/time,
  toasts, the error screen) has a bonnet version.
- Menus, settings, playback, capture, video, web/phone remote and Wi-Fi
  behave the same on both displays, because they share the same code.
- The `--sim` simulator can run either display.

## Non-goals

- Taking advantage of the extra joystick directions beyond the mapping below
  (possible later as a deliberate extension).
- Supporting two displays attached at once.
- Changing the HAT Mini's look or behaviour.

## Anti-goals

- Duplicated screen logic (state, navigation, button handling) per display.
- Any regression on the HAT Mini: layouts, frame rate, button behaviour.
- Text on the bonnet so small it can't be read at arm's length.

## Hardware: Adafruit 128×64 OLED Bonnet

- SSD1306, 128×64, 1-bit, I2C address `0x3C` on bus 1. Reset pin is not wired
  (the `RST = 24` in the old code was unused by the bonnet).
- Inputs, active-low with pull-ups (BCM): joystick up 17, down 22, left 27,
  right 23, centre 4; button A 5, button B 6.
- No RGB LED, no backlight (contrast and display on/off only).

## Approaches

- **A. Shared screen logic, per-display drawing (chosen).** Screen classes keep
  their state and `on_button`; only drawing is per display. Bonnet inputs map
  onto the existing logical A/B/X/Y buttons. Chosen because the goal is more
  hardware: each new display costs one backend and one drawing module, and
  logic fixes land once.
- **B. Separate screen classes per display.** The best possible joystick
  controls, but about 1,100 lines of logic would be duplicated and drift apart.
- **C. One drawing layer that scales layouts to any resolution.** The two
  displays are too different (320×240 colour vs 128×64 1-bit). Both would be
  mediocre, and the HAT Mini would regress.

## Design

### Display profiles

A display backend exposes what the app needs to know:

- `size` (w, h), `mono` (bool), `has_led`, `has_backlight`, `name`.
- `show(img)`, `pressed() -> set[str]` (physical input names),
  `set_led`, `set_backlight`, `poll_quit`, `close` (as today).

Backends: `HatDisplay` (unchanged behaviour), `BonnetDisplay` (new) and
`SimDisplay`, which takes a profile so it can emulate either.

### Drawing split

- Each screen class's `render()` becomes a call into the active **renderer**:
  `app.renderer.live_view(self)`, `app.renderer.menu(self)`, and so on. The
  renderer reads the screen's state; screens never draw directly.
- `omnicam/render/hatmini.py` holds the current 320×240 drawing code, moved
  out of `screens.py` and `ui.py`. The pixel output must stay the same, and
  the existing screenshots are the reference.
- `omnicam/render/bonnet.py` is the new 128×64 drawing code. It renders into
  an `L` or `1` image (white on black). Live preview is converted with
  Floyd–Steinberg dithering.
- Shared helpers that are not resolution-specific (text wrapping, value
  formatting) stay in `ui.py`. 320×240 constants (`W`, `H`, colours, fonts)
  move with the HAT Mini renderer. Code that reads `ui.W` / `ui.H` today
  (about 77 places) reads the renderer's size instead.
- `App._draw_toast` and `__main__._show_error` also go through the renderer.
- Colour arguments such as `app.toast(text, colour)` stay. The bonnet
  renderer maps colours to meaning: warnings and errors are drawn inverted
  (black text on a white bar).

### Bonnet layouts (128×64)

A bitmap-style font: DejaVu Sans at 8–10 px, or a pixel font if that reads
better on the panel (builder's call after trying both on hardware or in the
sim). The minimum text height is about 8 px.

```
Live view                      Quick menu (one tile at a time)
┌────────────────────────────┐ ┌────────────────────────────┐
│P 1/125 f2.8 ISO400  ▮▮▮ 99 │ │ QUICK          3/8         │
│                            │ │                            │
│   dithered preview         │ │     ISO                    │
│   (full screen behind      │ │   ◀  400  ▶                │
│    the top/bottom bars)    │ │                            │
│-1 ·· 0 ·· +1    AF-C  JPG  │ │ ▲▼ move  ● change  ◀ back  │
└────────────────────────────┘ └────────────────────────────┘

Full menu (list, 4–5 rows)     Playback
┌────────────────────────────┐ ┌────────────────────────────┐
│ CAM  IMG  VID  SET   ‹1/4› │ │ 12/240        IMG_0123     │
│▌Exposure mode        M    ▐│ │                            │
│ Metering         Centre    │ │   dithered image           │
│ ISO                 400    │ │                            │
│ Drive            Single    │ │ 1/125 f2.8 ISO400  ● del   │
└────────────────────────────┘ └────────────────────────────┘
```

- **Live view:** status bars at the top and bottom over the dithered preview.
  The exposure meter is a small tick scale. While adjusting (logical Y), the
  selected parameter is drawn inverted.
- **Focus aids:** grid lines are drawn as XOR (inverted) pixels. Peaking and
  zebras are drawn as inverted pixels over the dithered image. If they turn
  out unreadable at 1-bit, the builder may drop them from the bonnet renderer,
  and the menu items are then hidden on the bonnet (see "Feature gating").
  The histogram is a small 32×12 box or is dropped, by the same rule. The 2×
  and 4× magnifier works as on the HAT Mini.
- **Menus:** a text list with the selection inverted, plus a one-line help
  footer shown when editing.
- **Picker, confirm, info, date/time, welcome, export, error, busy
  ("Please wait"), Wi-Fi & Remote:** the same content as the HAT Mini
  versions, laid out for 128×64. For Wi-Fi & Remote, see "Phone onboarding".

### Inputs

`pressed()` returns physical names, which the app maps to logical buttons.
On the bonnet:

| Bonnet input | Logical button | Live view | Menus |
|---|---|---|---|
| Joystick up | A | quick menu (hold: full menu) | up |
| Joystick down | B | function (hold: second function) | down |
| Joystick centre, joystick right, button B | Y | adjust (hold 3 s: off) | choose |
| Joystick left, button A | X | shutter (hold: timelapse) | back |

- Several physical inputs can map to one logical button. `ButtonTracker`
  still sees just A/B/X/Y.
- `rotate180` on the bonnet swaps joystick up↔down and left↔right.
  `left_handed` swaps the roles of the two bonnet buttons (A↔B).
- Hints name **joystick glyphs only**: A → ▲, B → ▼, X → ◀, Y → ●. The
  bonnet's printed A/B labels never appear in hints, so they can't collide
  with the logical A/B that `ui.keys()` rewrites. This includes the Fn menu
  labels, e.g. "▼ press" / "▼ hold". *(Designer's call.)*

### Revised bonnet controls (after hardware testing, 2026-12-02)

On the camera, stick left acting as the shutter (logical X) meant holding it
started a timelapse. The user approved this mapping instead: button A is the
shutter (S: press photo, hold timelapse; elsewhere back to the live view),
button B is playback (P), the stick navigates. Stick left (L) is back
everywhere, and in the live view only steps to the previous value while
adjusting; right/centre are Y. S, P and L are extra logical buttons that only
the bonnet produces; App._dispatch turns L into X and handles S/P for screens
that only know A/B/X/Y, so the HAT Mini is unchanged. Texts that mean the
shutter say "{shutter}", which ui.keys() names per display (X on the HAT Mini,
A on the bonnet). This replaces the Inputs table above.

### LED and backlight

- **Bonnet LED cues** (shutter, recording, timelapse, error) become a small
  on-screen indicator in the corner of the live view, for example a blinking
  ● while recording.
- **Backlight:** the screen-dim setting maps to SSD1306 contrast, and screen
  off maps to display off. Standby turns the display off.

### Phone onboarding

The bonnet's Wi-Fi & Remote screen is **text only**. It shows the network
name, the hotspot password and the phone page address, paged if they don't
fit, and you type them on the phone. No QR codes are shown on the bonnet: at
64 px tall their dots would be about 0.17 mm, too small for a phone camera to
read reliably. The HAT Mini keeps its QR codes. *(Decided with the user.)*

### Feature gating

Each renderer can declare features it doesn't support (for example
`{"peaking", "histogram"}`). Menu items for those features are hidden on that
display. Settings are not deleted, so a card moved between cameras keeps them.

### Selecting the display

- New setting `display: auto | hatmini | bonnet` (default `auto`).
- `auto` checks I2C bus 1 for a device at `0x3C`. If one answers, the bonnet
  is used; otherwise the HAT Mini.
- `--display {hatmini,bonnet}` overrides the setting, on the Pi and in
  `--sim`.
- `display` is set only in the config file or on the command line. It is not
  in the on-device menu, so there's no restart flow. *(Designer's call.)*
- If a forced display isn't attached, the app logs a warning and falls back to
  auto-detect, so a wrong setting never causes a blank-screen restart loop.
  *(Designer's call.)*
- In the simulator, the bonnet is drawn at 4× scale, white-on-black. Keys:
  arrows for the joystick, Enter for centre, `a`/`b` for the bonnet buttons.

### Driver and install

- Library: `luma.oled` (SSD1306 over I2C, accepts PIL images). Builder may
  drive the SSD1306 directly over `smbus2` if luma's frame rate is poor.
- Frame time: a full frame is ~1 KB. At the Pi's default 100 kHz that is
  ~100 ms (measured on the Pi Zero 2: 99 ms, 10 fps max). `install.sh` enables
  I2C and sets `dtparam=i2c_arm_baudrate=400000` (~25 ms per frame); the
  INA219 battery board on the same bus is fine at 400 kHz. *(Revised after
  testing on hardware; the first draft wrongly took 400 kHz to be the
  default.)* Frames are
  sent on a background thread, like the HAT Mini, and unchanged frames are
  skipped.
- `install.sh` keeps the HAT Mini SPI setup either way, so one install works
  for both displays. It also installs `luma.oled`.
- Buttons are read with the same GPIO library the HAT Mini path uses.

### Tests and docs

- Existing tests pass unchanged on the HAT Mini profile.
- New tests:
  - The bonnet renderer renders every screen without errors and at
    128×64.
  - The input mapping is correct, including rotate180 and left-handed.
  - Feature gating hides the right menu items.
  - Display auto-selection works (the I2C probe is mocked).
- `scripts/screenshots.py` gains `--display bonnet` and writes to
  `docs/screenshots/bonnet/`.
- README:
  - The Hardware table lists both displays.
  - A bonnet controls table.
  - Install notes.
- `docs/test-checklist.md` gets a bonnet section.

## Left to the builder

- Exact bonnet layouts, font and glyphs, within the sketches and rules above.
- Whether peaking, zebras and the histogram are kept on the bonnet.
- `luma.oled` vs direct `smbus2`.
- How renderer methods are named and organised, and how much of the existing
  drawing code is moved versus wrapped.
