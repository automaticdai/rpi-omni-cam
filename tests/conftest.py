import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from omnicam.app import App, SimSystem
from omnicam.camera import SimCamera
from omnicam.config import Settings
from omnicam.network import SimNetwork


class FakeDisplay:
    def __init__(self, expect_size=(320, 240)):
        self.expect_size = expect_size
        self.held: set = set()
        self.frames: list = []
        self.led = (0, 0, 0)
        self.backlight = 1.0

    def show(self, img):
        assert img.size == self.expect_size
        self.frames.append(img)

    def pressed(self):
        return set(self.held)

    def set_led(self, r, g, b):
        self.led = (r, g, b)

    def set_backlight(self, v):
        self.backlight = v

    def poll_quit(self):
        return False

    def close(self):
        pass


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Rig:
    def __init__(self, tmp_path: Path, display=None, **settings):
        self.clock = Clock()
        self.display = display or FakeDisplay()
        self.settings = Settings(photo_dir=str(tmp_path / "photos"), screen_off=0, **settings)
        self.app = App(SimCamera(), self.display, self.settings,
                       settings_path=tmp_path / "settings.json", require_mount=False,
                       system=SimSystem(), clock=self.clock, start_on=True,
                       network=SimNetwork(), web_port=0, web_host="127.0.0.1")
        self.app.start()
        self.app.step()

    def tick(self, dt=0.05):
        self.clock.t += dt
        self.app.step()

    def press(self, button, hold=0.1):
        self.display.held = {button}
        self.tick(0.01)
        self.tick(hold)
        self.display.held = set()
        self.tick(0.01)

    def long(self, button):
        self.press(button, hold=0.8)

    def finish_job(self):
        if self.app.job:
            self.app.job.wait(15)
        self.tick()

    def photos(self):
        return sorted((Path(self.settings.photo_dir) / "DCIM").rglob("*.jpg")) \
            if (Path(self.settings.photo_dir) / "DCIM").exists() else []


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr("omnicam.storage.FALLBACK_DIR", tmp_path / "fallback")
    return Rig(tmp_path)


class BonnetFakeDisplay(FakeDisplay):
    profile = "bonnet"

    def __init__(self):
        super().__init__(expect_size=(128, 64))


@pytest.fixture
def bonnet_rig(tmp_path, monkeypatch):
    monkeypatch.setattr("omnicam.storage.FALLBACK_DIR", tmp_path / "fallback")
    return Rig(tmp_path, display=BonnetFakeDisplay())
