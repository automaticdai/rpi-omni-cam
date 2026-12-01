"""Renderers: per-display drawing of the screens.

Screens (omnicam.screens) hold state and handle buttons; a renderer turns a
screen's state into an image for one kind of display. App.renderer is picked
from the display's `profile`.
"""

from __future__ import annotations

from typing import Optional

from PIL import Image


class Renderer:
    name: str = ""
    size: tuple[int, int] = (0, 0)
    unsupported: frozenset = frozenset()  # setting keys this display can't show
    key_labels: Optional[dict] = None  # logical button -> hint label; None: from the keymap

    # One method per screen; each takes the screen and returns a frame.
    def live(self, v) -> Image.Image: raise NotImplementedError
    def review(self, v) -> Image.Image: raise NotImplementedError
    def menu(self, v) -> Image.Image: raise NotImplementedError
    def quick(self, v) -> Image.Image: raise NotImplementedError
    def playback(self, v) -> Image.Image: raise NotImplementedError
    def confirm(self, v) -> Image.Image: raise NotImplementedError
    def info(self, v) -> Image.Image: raise NotImplementedError
    def welcome(self, v) -> Image.Image: raise NotImplementedError
    def export(self, v) -> Image.Image: raise NotImplementedError
    def datetime(self, v) -> Image.Image: raise NotImplementedError
    def connection(self, v) -> Image.Image: raise NotImplementedError
    def busy(self, v) -> Image.Image: raise NotImplementedError

    def connection_pages(self, v) -> int:
        """Pages the Wi-Fi & Remote screen flips through with A/B."""
        raise NotImplementedError

    def toast(self, frame: Image.Image, text: str, colour) -> Image.Image:
        raise NotImplementedError

    def message(self, title: str, text: str, colour=None, footer: str = "") -> Image.Image:
        """A plain screen with a title and a message (turning off, errors)."""
        raise NotImplementedError


def make_renderer(profile: str) -> Renderer:
    if profile == "hatmini":
        from .hatmini import HatMiniRenderer

        return HatMiniRenderer()
    if profile == "bonnet":
        from .bonnet import BonnetRenderer

        return BonnetRenderer()
    raise ValueError(f"unknown display profile: {profile!r}")
