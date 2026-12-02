"""1-bit drawing helpers for small monochrome displays."""

from __future__ import annotations

from PIL import Image, ImageChops, ImageDraw

from .. import ui

WHITE, BLACK = 1, 0


def font(kind: str = "body"):
    """body: DejaVu Sans 10; small: DejaVu Sans Mono Bold 9; big: bold 11; huge: bold 28."""
    return {"body": lambda: ui.font(10), "small": lambda: ui.font(9, "mono"),
            "big": lambda: ui.font(11, "bold"), "huge": lambda: ui.font(28, "bold")}[kind]()


def fit_text(d: ImageDraw.ImageDraw, text: str, f, width: int) -> str:
    """text, shortened with … so it is at most `width` pixels wide."""
    if ui.text_w(d, text, f) <= width:
        return text
    while text and ui.text_w(d, text + "…", f) > width:
        text = text[:-1]
    return text + "…" if text else ""


def list_window(n: int, selected: int, visible: int) -> int:
    """First row to show so that `selected` is visible, keeping it near the middle."""
    if n <= visible:
        return 0
    return max(0, min(selected - visible // 2, n - visible))


def image_rect(img_size: tuple[int, int], size: tuple[int, int]) -> tuple[int, int, int, int]:
    """Where an image of img_size lands when letterboxed into size: (x0, y0, x1, y1)."""
    iw, ih = img_size
    w, h = size
    scale = min(w / iw, h / ih)
    sw, sh = int(iw * scale), int(ih * scale)
    x0, y0 = (w - sw) // 2, (h - sh) // 2
    return x0, y0, x0 + sw, y0 + sh


def cover_rect(img_size: tuple[int, int], size: tuple[int, int]) -> tuple[int, int, int, int]:
    """Where an image of img_size lands when scaled to fill size and centre-cropped.

    The rect may extend past the screen (negative or beyond size) on the cropped sides.
    """
    iw, ih = img_size
    w, h = size
    scale = max(w / iw, h / ih)
    sw, sh = round(iw * scale), round(ih * scale)
    x0, y0 = (w - sw) // 2, (h - sh) // 2
    return x0, y0, x0 + sw, y0 + sh


def cover(img: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Scale img to fill size, cropping the overflow equally on both sides."""
    x0, y0, x1, y1 = cover_rect(img.size, size)
    scaled = img.resize((x1 - x0, y1 - y0), Image.BILINEAR)
    return scaled.crop((-x0, -y0, -x0 + size[0], -y0 + size[1]))


def dither(img: Image.Image, size: tuple[int, int] = (128, 64)) -> Image.Image:
    """Letterbox into size and convert to 1-bit with Floyd–Steinberg dithering."""
    return ui.fit(img.convert("RGB"), size).convert("L").convert("1")


def blank(size: tuple[int, int] = (128, 64)) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("1", size, BLACK)
    return img, ImageDraw.Draw(img)


def xor_lines(img: Image.Image, lines: list) -> Image.Image:
    """Draw lines by inverting the pixels under them (visible on any background)."""
    mask = Image.new("1", img.size, BLACK)
    md = ImageDraw.Draw(mask)
    for xy in lines:
        md.line(xy, fill=WHITE)
    return ImageChops.logical_xor(img, mask)


def text_inverted(d: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, f, pad: int = 1) -> int:
    """White box with black text; returns the box width."""
    x, y = xy
    w = ui.text_w(d, text, f)
    d.rectangle([x - pad, y, x + w + pad - 1, y + 9], fill=WHITE)
    d.text((x, y - 1), text, font=f, fill=BLACK)
    return w + 2 * pad


def centered(d: ImageDraw.ImageDraw, y: int, text: str, f, width: int = 128, fill=WHITE) -> None:
    text = fit_text(d, text, f, width - 4)
    d.text(((width - ui.text_w(d, text, f)) // 2, y), text, font=f, fill=fill)
