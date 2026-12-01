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
