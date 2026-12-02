"""Physical inputs -> the app's logical buttons, per display.

The app works in four logical buttons (A/B move, X back/shutter, Y choose).
Each display maps its own physical inputs onto them; several inputs may share
one logical button. Displays with more inputs add:
  S  shutter (press: photo, hold: timelapse); outside the live view: back to it
  P  playback on/off
  L  left: back, or the previous value while adjusting in the live view
"""

from __future__ import annotations

# Adafruit 128x64 OLED Bonnet inputs (BCM pins, active-low with pull-ups).
BONNET_PINS: dict[str, int] = {"up": 17, "down": 22, "left": 27, "right": 23, "centre": 4,
                               "btn_a": 5, "btn_b": 6}

BONNET_LABELS = {"A": "▲", "B": "▼", "X": "◀", "Y": "●"}


def keymap(profile: str, rotate180: bool, left_handed: bool) -> dict[str, str]:
    """Physical input name -> logical button for a display profile."""
    if profile == "bonnet":
        flip = {"up": "down", "down": "up", "left": "right", "right": "left"}
        swap = {"btn_a": "btn_b", "btn_b": "btn_a"}
        # Button A is the shutter (S), button B playback (P); the stick
        # navigates, and its left (L) is back, or previous value in the live view.
        base = {"up": "A", "down": "B", "left": "L", "right": "Y", "centre": "Y",
                "btn_a": "S", "btn_b": "P"}
        m = {}
        for phys in base:
            src = phys
            if rotate180:  # turned round: the stick's physical up is the user's down
                src = flip.get(src, src)
            if left_handed:  # the two buttons swap roles
                src = swap.get(src, src)
            m[phys] = base[src]
        return m
    m = {b: b for b in "ABXY"}
    if rotate180:  # turned round: top-left is now the Y button
        m = {"A": "Y", "B": "X", "X": "B", "Y": "A"}
    if left_handed:  # mirrored: shutter (X) and Y on the left
        mirror = {"A": "X", "B": "Y", "X": "A", "Y": "B"}
        m = {phys: mirror[logical] for phys, logical in m.items()}
    return m


def key_labels(profile: str, mapping: dict[str, str]) -> dict[str, str]:
    """Label shown in hints for each logical button."""
    if profile == "bonnet":
        return dict(BONNET_LABELS)
    return {logical: phys for phys, logical in mapping.items()}
