from enum import Enum
from typing import Optional, Any, Callable

from PIL import Image, ImageChops, ImageDraw


class ToolType(Enum):
    PENCIL = "pencil"
    ERASER = "eraser"
    FILL = "fill"
    EYEDROPPER = "eyedropper"
    MAGIC_ERASER = "magic_eraser"
    SELECTION = "selection"
    MOVE = "move"
    TEXT = "text"
    SHAPE_LINE = "shape_line"
    SHAPE_RECT = "shape_rect"
    SHAPE_ELLIPSE = "shape_ellipse"


class UndoRedoStack:
    """
    Linear history of snapshots. Each entry is the state AFTER an edit; the
    first entry is the starting state. Old entries are dropped once either
    the entry limit or the memory budget is exceeded (at least two are kept).
    """

    def __init__(self, limit: int = 50, max_bytes: int | None = None,
                 size_of: Callable[[Any], int] | None = None):
        self.limit = limit
        self.max_bytes = max_bytes
        self.size_of = size_of or (lambda snap: 0)
        self._stack: list[Any] = []
        self._sizes: list[int] = []
        self._index: int = -1

    def push(self, snapshot: Any):
        if self._index < len(self._stack) - 1:
            self._stack = self._stack[: self._index + 1]
            self._sizes = self._sizes[: self._index + 1]
        self._stack.append(snapshot)
        self._sizes.append(self.size_of(snapshot))
        while len(self._stack) > 2 and (
            len(self._stack) > self.limit
            or (self.max_bytes is not None and sum(self._sizes) > self.max_bytes)
        ):
            self._stack.pop(0)
            self._sizes.pop(0)
        self._index = len(self._stack) - 1

    def undo(self) -> Optional[Any]:
        if self._index <= 0:
            return None
        self._index -= 1
        return self._stack[self._index]

    def redo(self) -> Optional[Any]:
        if self._index >= len(self._stack) - 1:
            return None
        self._index += 1
        return self._stack[self._index]

    def clear(self):
        self._stack.clear()
        self._sizes.clear()
        self._index = -1

    def __len__(self):
        return len(self._stack)


def draw_brush_line(image, p0: tuple[int, int], p1: tuple[int, int], color: tuple[int, int, int, int], brush_size: int):
    """Draw round dots along a Bresenham line. Pixels are replaced, not blended."""
    x0, y0 = p0
    x1, y1 = p1
    draw = ImageDraw.Draw(image)
    dx = abs(x1 - x0)
    dy = abs(y1 - y0)
    x, y = x0, y0
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx - dy
    half = brush_size // 2

    def dot(px, py):
        if brush_size <= 1:
            draw.point((px, py), fill=color)
        else:
            draw.ellipse((px - half, py - half, px + half, py + half), fill=color)

    while True:
        dot(x, y)
        if x == x1 and y == y1:
            break
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x += sx
        if e2 < dx:
            err += dx
            y += sy


def _matching_mask(image: Image.Image, target: tuple[int, int, int, int], tolerance: int) -> Image.Image:
    """
    "L" mask, 255 where every RGBA channel is within tolerance of target.
    Built from whole-image Pillow operations, so it runs in C even for large images.
    """
    bands = image.convert("RGBA").split()
    masks = [
        band.point(lambda v, t=t: 255 if abs(v - t) <= tolerance else 0)
        for band, t in zip(bands, target)
    ]
    out = masks[0]
    for m in masks[1:]:
        out = ImageChops.multiply(out, m)
    return out


def flood_fill_mask(image: Image.Image, seed: tuple[int, int], tolerance: int = 0) -> Image.Image | None:
    """
    Return an "L" mask (255 = in region) of the 4-connected area around seed
    whose RGBA channels each differ from the seed pixel by at most tolerance.
    Returns None if seed is outside the image.

    The color test is done for the whole image in C (_matching_mask). The
    region is then traced with a scanline fill whose run searches use
    bytearray.find/rfind, so Python only loops once per run of pixels, not
    once per pixel. Small fills stay fast on large images.
    """
    w, h = image.size
    sx, sy = seed
    if sx < 0 or sy < 0 or sx >= w or sy >= h:
        return None

    target = image.convert("RGBA").getpixel((sx, sy))
    # avail: 0xFF where the pixel matches and has not been filled yet
    avail = bytearray(_matching_mask(image, target, max(0, tolerance)).tobytes())
    filled = bytearray(w * h)
    on, off = b"\xff", b"\x00"

    stack = [(sx, sy)]
    while stack:
        x, y = stack.pop()
        row = y * w
        i = row + x
        if not avail[i]:
            continue
        # Extend the run left and right while pixels are available
        left = avail.rfind(off, row, i) + 1
        if left == 0:
            left = row
        right = avail.find(off, i, row + w)
        if right == -1:
            right = row + w
        n = right - left
        avail[left:right] = off * n
        filled[left:right] = on * n
        # Queue one seed per available run in the rows above and below
        for nrow in (row - w, row + w):
            if nrow < 0 or nrow >= w * h:
                continue
            start, end = nrow + (left - row), nrow + (right - row)
            j = avail.find(on, start, end)
            while j != -1:
                stack.append((j - nrow, nrow // w))
                k = avail.find(off, j, end)
                if k == -1:
                    break
                j = avail.find(on, k, end)

    return Image.frombytes("L", (w, h), bytes(filled))


def flood_fill(image: Image.Image, seed: tuple[int, int], fill_color: tuple[int, int, int, int], tolerance: int = 0) -> bool:
    """
    Fill the region around seed with fill_color, alpha-blended over the
    existing pixels (an opaque color simply replaces them). Edits image in
    place. Returns True if any pixel was in the region.
    """
    mask = flood_fill_mask(image, seed, tolerance)
    bbox = mask.getbbox() if mask is not None else None
    if bbox is None:
        return False
    # Only blend inside the filled area's bounding box
    region = image.crop(bbox)
    overlay = Image.new("RGBA", region.size, (0, 0, 0, 0))
    overlay.paste(tuple(fill_color), mask=mask.crop(bbox))
    region.alpha_composite(overlay)
    image.paste(region, bbox[:2])
    return True


def erase_region(image: Image.Image, seed: tuple[int, int], tolerance: int = 0) -> bool:
    """Make the region around seed fully transparent (keeps RGB). Returns True if anything changed."""
    mask = flood_fill_mask(image, seed, tolerance)
    if mask is None or mask.getbbox() is None:
        return False
    alpha = image.getchannel("A")
    alpha.paste(0, mask=mask)
    image.putalpha(alpha)
    return True


def color_mask(image: Image.Image, rgb: tuple[int, int, int]) -> Image.Image:
    """Return an "L" mask (255 where the pixel's RGB equals rgb exactly)."""
    r, g, b = image.convert("RGB").split()
    masks = [ch.point(lambda v, t=t: 255 if v == t else 0) for ch, t in zip((r, g, b), rgb)]
    return ImageChops.multiply(ImageChops.multiply(masks[0], masks[1]), masks[2])
