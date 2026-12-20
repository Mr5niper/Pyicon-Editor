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


def flood_fill_mask(image: Image.Image, seed: tuple[int, int], tolerance: int = 0) -> Image.Image | None:
    """
    Return an "L" mask (255 = in region) of the 4-connected area around seed
    whose RGBA channels each differ from the seed pixel by at most tolerance.
    Returns None if seed is outside the image.
    """
    w, h = image.size
    sx, sy = seed
    if sx < 0 or sy < 0 or sx >= w or sy >= h:
        return None

    rgba = image.convert("RGBA")
    pixels = list(rgba.getdata())
    target = pixels[sy * w + sx]
    tr, tg, tb, ta = target

    if tolerance <= 0:
        def match(i):
            return pixels[i] == target
    else:
        def match(i):
            r, g, b, a = pixels[i]
            return (abs(r - tr) <= tolerance and abs(g - tg) <= tolerance
                    and abs(b - tb) <= tolerance and abs(a - ta) <= tolerance)

    visited = bytearray(w * h)
    stack = [(sx, sy)]
    while stack:
        x, y = stack.pop()
        row = y * w
        if visited[row + x] or not match(row + x):
            continue
        # Expand left and right along the scanline
        left = x
        while left > 0 and not visited[row + left - 1] and match(row + left - 1):
            left -= 1
        right = x
        while right < w - 1 and not visited[row + right + 1] and match(row + right + 1):
            right += 1
        visited[row + left: row + right + 1] = b"\x01" * (right - left + 1)
        # Seed the rows above and below, one seed per matching run
        for ny in (y - 1, y + 1):
            if ny < 0 or ny >= h:
                continue
            nrow = ny * w
            in_run = False
            for nx in range(left, right + 1):
                ok = not visited[nrow + nx] and match(nrow + nx)
                if ok and not in_run:
                    stack.append((nx, ny))
                in_run = ok

    return Image.frombytes("L", (w, h), bytes(visited)).point(lambda v: 255 if v else 0)


def flood_fill(image: Image.Image, seed: tuple[int, int], fill_color: tuple[int, int, int, int], tolerance: int = 0) -> bool:
    """
    Fill the region around seed with fill_color, alpha-blended over the
    existing pixels (an opaque color simply replaces them). Edits image in
    place. Returns True if any pixel was in the region.
    """
    mask = flood_fill_mask(image, seed, tolerance)
    if mask is None or mask.getbbox() is None:
        return False
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    overlay.paste(tuple(fill_color), mask=mask)
    image.alpha_composite(overlay)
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
