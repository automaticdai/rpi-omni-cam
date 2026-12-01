"""Which display is attached: the OLED Bonnet answers on I2C, else the Display HAT Mini."""

from __future__ import annotations

import logging
from typing import Callable, Optional

log = logging.getLogger(__name__)

PROFILES = ("hatmini", "bonnet")
BONNET_BUS, BONNET_ADDRESS = 1, 0x3C


def probe_bonnet(bus: int = BONNET_BUS, address: int = BONNET_ADDRESS) -> bool:
    """True if something answers at the bonnet's SSD1306 address. Any error means no."""
    try:
        from smbus2 import SMBus

        b = SMBus(bus)
        try:
            b.write_quick(address)  # as i2cdetect does: the SSD1306 may not answer a read
        finally:
            b.close()
        return True
    except Exception:
        return False


def choose_display(setting: str, override: Optional[str], probe: Callable[[], bool]) -> str:
    """Display profile to use: --display, else the setting, checked against the hardware."""
    wanted = override or setting
    found = "bonnet" if probe() else "hatmini"
    if wanted in PROFILES and wanted != found:
        log.warning("display %r requested but %s detected; using %s", wanted,
                    "an OLED Bonnet" if found == "bonnet" else "no OLED Bonnet", found)
    return found
