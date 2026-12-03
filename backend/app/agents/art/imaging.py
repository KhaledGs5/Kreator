"""Turns painted images into game-ready assets, on this machine (no API calls).

sprites: the background is removed (rembg, a local segmentation model), the subject is trimmed and placed
         on a square canvas the way the game expects (upright sprites stand with their feet near the bottom,
         like the 64-unit SVG canvas: feet at y≈58, head near the top)
tiles:   resized and made seamless (each half blended with a half-offset copy), with contrast softened so
         characters stand out on the ground
Everything is stored as WebP (sprites lossy, tiles lossless): small enough to keep a whole art pack in the database.
"""

import base64
import io
import threading

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

SPRITE_PX = {"character": 192, "prop": 192, "item": 96}
TILE_PX = 256
# One tile texture covers this many world tiles per side (the game reads it from data/art.json).
TILE_SPAN = 4
# Ground brightness may vary this much (standard deviation, 0-255) so characters stand out on it.
MAX_TILE_STD = 16.0

_session = None
_lock = threading.Lock()


class AssetRejected(ValueError):
    """The image can't be used as this kind of asset; the message says why (it goes back to the prompt)."""


def _remove_background(image: Image.Image) -> Image.Image:
    global _session
    from rembg import new_session, remove  # heavy import; only when painting

    with _lock:
        if _session is None:
            _session = new_session("isnet-general-use")
        return remove(image, session=_session).convert("RGBA")


def _webp(image: Image.Image, quality: int = 84, lossless: bool = False) -> str:
    buffer = io.BytesIO()
    image.save(buffer, "WEBP", quality=100 if lossless else quality, lossless=lossless, method=6)
    return base64.b64encode(buffer.getvalue()).decode()


def sprite(painted: bytes, kind: str) -> str:
    """A painted character, prop or item → base64 WebP on a transparent square canvas."""
    source = Image.open(io.BytesIO(painted)).convert("RGB")
    cut = _remove_background(source)
    alpha = cut.getchannel("A").point(lambda v: 0 if v < 28 else v)
    cut.putalpha(alpha)
    box = alpha.getbbox()
    if box is None:
        raise AssetRejected("nothing was left after removing the background; paint one clear subject")
    width, height = box[2] - box[0], box[3] - box[1]
    coverage = np.asarray(alpha, dtype=np.uint8).astype(bool).mean()
    edges = sum([box[0] <= 2, box[1] <= 2, box[2] >= source.width - 2, box[3] >= source.height - 2])
    if coverage < 0.015 or max(width, height) < source.width * 0.12:
        raise AssetRejected("the subject is too small or got lost; paint it large and centred")
    if edges >= 3:
        raise AssetRejected("the subject fills the whole frame like a scene; paint one isolated object on a plain white background")

    subject = cut.crop(box)
    size = SPRITE_PX[kind]
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    if kind == "item":
        scale = min(0.8 * size / width, 0.8 * size / height)
        new = subject.resize((max(1, round(width * scale)), max(1, round(height * scale))), Image.LANCZOS)
        canvas.alpha_composite(new, ((size - new.width) // 2, (size - new.height) // 2))
    else:
        # Upright: head near the top, feet at 92% of the height (the game offsets sprites to match).
        scale = min(0.84 * size / height, 0.94 * size / width)
        new = subject.resize((max(1, round(width * scale)), max(1, round(height * scale))), Image.LANCZOS)
        canvas.alpha_composite(new, ((size - new.width) // 2, round(0.92 * size) - new.height))
    return _webp(canvas)


def _smoothstep(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def seamless(image: Image.Image) -> Image.Image:
    """Make an RGB image tile without seams: blend each axis with a copy rolled by half its size."""
    arr = np.asarray(image, dtype=np.float32)
    n = arr.shape[0]
    to_edge = np.minimum(np.arange(n), n - 1 - np.arange(n)) / (n / 2)  # 0 at the edges, 1 in the middle
    weight = _smoothstep(0.0, 0.45, to_edge)
    # Near the edges the rolled copy (continuous across the wrap) shows; elsewhere the original.
    arr = weight[None, :, None] * arr + (1 - weight[None, :, None]) * np.roll(arr, n // 2, axis=1)
    arr = weight[:, None, None] * arr + (1 - weight[:, None, None]) * np.roll(arr, n // 2, axis=0)
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


GROUND_BRIGHTNESS = (80.0, 160.0)  # mean brightness (0-255) a ground texture is brought into


def calm(image: Image.Image, max_spread: float = MAX_TILE_STD) -> Image.Image:
    """Lower the contrast of a busy texture until its brightness varies by at most `max_spread` (std, 0-255),
    and bring its average brightness into a middle range: the game's lights make day and night, so ground
    painted dark (a "night forest floor") would turn black at night."""
    grey = np.asarray(image.convert("L"), dtype=np.float32)
    spread = float(grey.std())
    if spread > max_spread:
        image = ImageEnhance.Contrast(image).enhance(max_spread / spread)
    mean = float(np.asarray(image.convert("L"), dtype=np.float32).mean())
    low, high = GROUND_BRIGHTNESS
    if mean < low or mean > high:
        image = ImageEnhance.Brightness(image).enhance(min(max(low if mean < low else high, 1.0) / max(mean, 1.0), 3.0))
    return ImageEnhance.Color(image).enhance(0.85)


def tile(painted: bytes) -> str:
    """A painted ground texture → base64 WebP that repeats seamlessly, calm enough for sprites to read on it."""
    image = Image.open(io.BytesIO(painted)).convert("RGB").resize((TILE_PX, TILE_PX), Image.LANCZOS)
    image = calm(seamless(image))
    # Lossless: lossy compression re-opens the seam at the edges.
    return _webp(image, lossless=True)


def decode(webp_b64: str) -> Image.Image:
    return Image.open(io.BytesIO(base64.b64decode(webp_b64)))


# ---------- Lighting and choosing ----------

NORMAL_STRENGTH = 2.2


def normal_map(webp_b64: str, tile: bool = False) -> str:
    """A normal map for a painted image, so the game's lights can shade it as if it had depth.

    Height comes from brightness (painted art is lit from the top left, so this follows its forms) and,
    for sprites, from distance to the silhouette edge (so bodies round off at their outline).
    Encoded the way Godot reads normal maps: RGB = normal * 0.5 + 0.5, Y up; alpha copied for sprites.
    """
    image = decode(webp_b64).convert("RGBA")
    rgba = np.asarray(image, dtype=np.float32) / 255.0
    alpha = rgba[..., 3]
    height = rgba[..., :3] @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    if not tile:
        edge = np.asarray(image.getchannel("A").filter(ImageFilter.GaussianBlur(radius=image.width / 24)), dtype=np.float32) / 255.0
        height = 0.6 * height + 0.8 * edge
    smooth = Image.fromarray((np.clip(height, 0, 1) * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(radius=1.2))
    blurred = np.asarray(smooth, dtype=np.float32) / 255.0
    wrap = "wrap" if tile else "edge"
    padded = np.pad(blurred, 1, mode=wrap)
    dx = (padded[1:-1, 2:] - padded[1:-1, :-2]) * NORMAL_STRENGTH
    dy = (padded[2:, 1:-1] - padded[:-2, 1:-1]) * NORMAL_STRENGTH
    normal = np.stack([-dx, dy, np.ones_like(dx)], axis=-1)  # image rows grow downward; Y up flips dy
    normal /= np.linalg.norm(normal, axis=-1, keepdims=True)
    encoded = ((normal * 0.5 + 0.5) * 255).astype(np.uint8)
    if tile:
        return _webp(Image.fromarray(encoded, "RGB"), quality=90)
    out = np.dstack([encoded, (alpha * 255).astype(np.uint8)])
    return _webp(Image.fromarray(out, "RGBA"), quality=90)


def side_by_side(options: list[str]) -> bytes:
    """PNG of painted options next to each other on a mid-grey background, numbered left to right."""
    from PIL import ImageDraw

    images = [decode(o).convert("RGBA").resize((384, 384), Image.LANCZOS) for o in options]
    sheet = Image.new("RGBA", (len(images) * 400 + 8, 420), (96, 98, 104, 255))
    draw = ImageDraw.Draw(sheet)
    for i, image in enumerate(images):
        sheet.alpha_composite(image, (8 + i * 400, 28))
        draw.text((12 + i * 400, 6), f"option {i + 1}", fill=(255, 255, 255, 255))
    buffer = io.BytesIO()
    sheet.save(buffer, "PNG")
    return buffer.getvalue()
