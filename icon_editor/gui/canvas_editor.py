import os
import time
import tkinter as tk
from tkinter import ttk, simpledialog, messagebox
from PIL import Image, ImageTk, ImageDraw, ImageOps, ImageChops, ImageFont
from core.editor_tools import (
    ToolType, UndoRedoStack, flood_fill, erase_region, draw_brush_line, color_mask,
)
from core.transparency import create_checkerboard
from utils.helpers import clamp

# Undo history keeps at most this many snapshots and this much pixel memory
UNDO_LIMIT = 50
UNDO_MAX_BYTES = 512 * 1024 * 1024

SHAPE_TOOLS = (ToolType.SHAPE_LINE, ToolType.SHAPE_RECT, ToolType.SHAPE_ELLIPSE)

# Ignore canvas clicks this soon (seconds) after the window changes size. When a
# title-bar double-click maximizes or restores the window, the canvas can end up
# under the still-pressed mouse button and Tk then reports a click on it.
RESIZE_CLICK_GUARD = 0.3

# Largest canvas side, in pixels (same limit as File > New)
MAX_CANVAS_SIDE = 4096

# Canvas-size handles: size at 96 DPI (scaled up on high-DPI screens), and the
# empty margin kept right of and below the image so they always have room
HANDLE_SIZE = 7
HANDLE_PAD = 24

_WINDOWS = os.name == "nt"
HANDLE_CURSORS = {
    "e": "size_we" if _WINDOWS else "sb_h_double_arrow",
    "s": "size_ns" if _WINDOWS else "sb_v_double_arrow",
    "se": "size_nw_se" if _WINDOWS else "bottom_right_corner",
}
DEFAULT_CURSOR = "cross"
MOVE_CURSOR = "fleur"


def _composite_at(dst: Image.Image, src: Image.Image, x: int, y: int):
    """alpha_composite src onto dst at (x, y), clipping anything outside dst (x/y may be
    negative). Transparent parts of src leave dst's pixels showing."""
    sx0 = max(0, -x)
    sy0 = max(0, -y)
    dx = max(0, x)
    dy = max(0, y)
    w = min(src.width - sx0, dst.width - dx)
    h = min(src.height - sy0, dst.height - dy)
    if w <= 0 or h <= 0:
        return
    dst.alpha_composite(src, dest=(dx, dy), source=(sx0, sy0, sx0 + w, sy0 + h))


def _read_png_from_os_clipboard() -> Image.Image | None:
    """Return the "PNG" clipboard entry as an RGBA image (keeps alpha), or None.
    Windows only. Pillow's ImageGrab.grabclipboard() reads the DIB entry, which has no alpha."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes
    from io import BytesIO

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterClipboardFormatW.restype = wintypes.UINT
    user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]
    kernel32.GlobalSize.argtypes = [wintypes.HANDLE]
    kernel32.GlobalSize.restype = ctypes.c_size_t

    fmt = user32.RegisterClipboardFormatW("PNG")
    if not fmt or not user32.IsClipboardFormatAvailable(fmt):
        return None
    if not user32.OpenClipboard(0):
        return None
    try:
        handle = user32.GetClipboardData(fmt)
        if not handle:
            return None
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return None
        try:
            data = ctypes.string_at(ptr, kernel32.GlobalSize(handle))
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()
    try:
        return Image.open(BytesIO(data)).convert("RGBA")
    except Exception:
        return None


def _snapshot_bytes(snap) -> int:
    total = sum(ly.width * ly.height * 4 for ly in snap["layers"])
    floating = snap["selection"][2]
    if floating is not None:
        total += floating.width * floating.height * 4
    return total


class CanvasEditor(ttk.Frame):
    """
    Pixel canvas with layers.

    Conventions:
    - sel_rect is an INCLUSIVE, normalized pixel rectangle (x0, y0, x1, y1);
      a selection from (2,2) to (5,5) covers 4x4 pixels.
    - Every edit is applied first and then recorded with _push_state(), so each
      history entry is the state after an edit (the first is the start state).
    - Painting replaces pixels with the exact color and alpha; nothing is
      blended, so alpha 0 paints transparency. Brush strokes and shapes are
      drawn on a copy of the active layer (_stroke) that is shown in its place
      and becomes the layer when the mouse is released.
    """

    def __init__(
        self,
        parent,
        on_status=None,
        on_cursor=None,
        on_size_change=None,
        on_zoom_change=None,
        on_layers_changed=None,
        on_color_ui=None,
        on_tool_change=None,
    ):
        super().__init__(parent)
        self.parent = parent
        self.on_status = on_status or (lambda text: None)
        self.on_cursor = on_cursor or (lambda x, y: None)
        self.on_size_change = on_size_change or (lambda w, h: None)
        self.on_zoom_change = on_zoom_change or (lambda z: None)
        self.on_layers_changed = on_layers_changed or (lambda: None)
        self.on_color_ui = on_color_ui or (lambda rgba: None)
        self.on_tool_change = on_tool_change or (lambda tool: None)

        self._bg_cache = None

        self.layers: list[Image.Image] = []
        self.layer_visible: list[bool] = []
        self.layer_names: list[str] = []
        self.active_layer = 0
        self._layer_counter = 0

        self._composite_cache: Image.Image | None = None
        self._composite_dirty = True

        self._display_image = None
        self._canvas_image_id = None
        self._is_refreshing = False
        self._last_view = None  # (zoom, tile box) of the last rendered frame
        self.zoom = 4
        self.show_grid = False

        self._space_pan_active = False

        self.tool = ToolType.PENCIL
        # Tool to return to after the Eyedropper picks a color (like Paint)
        self._tool_before_eyedropper = ToolType.PENCIL
        self.brush_size = 5
        self.color = (0, 0, 0, 255)
        self.alpha = 255
        self.fill_tolerance = 0
        self.shape_fill = False

        # Selection / move
        self.sel_active = False
        self.sel_start = None
        self.sel_rect = None
        self.sel_floating = None
        self.sel_offset = (0, 0)

        # Gesture state (one mouse press -> drag -> release)
        self._gesture = False
        self._gesture_changed = False
        self._moving_selection = False  # current gesture drags the selection
        self._resize_handle = None      # "e", "s" or "se" while dragging a canvas-size handle
        self._resize_target = None      # (w, h) shown while dragging a handle
        self.last_pos = None

        # Copy of the active layer holding the in-progress brush stroke or shape; replaces the layer on release
        self._stroke: Image.Image | None = None
        self.shape_start = None
        self.clipboard_image = None

        self.history = UndoRedoStack(limit=UNDO_LIMIT, max_bytes=UNDO_MAX_BYTES, size_of=_snapshot_bytes)
        self.is_unsaved = False

        self._build_ui()
        # NOTE: Do not call new_blank here; main_window triggers it after widget exists.

    # ---------- Size helpers ----------

    def width(self):
        return self.layers[0].width if self.layers else 0

    def height(self):
        return self.layers[0].height if self.layers else 0

    # ---------- Composite ----------
    def _invalidate(self):
        self._composite_dirty = True

    def _mark_dirty(self):
        self._composite_dirty = True
        self.is_unsaved = True

    def _render_region(self, box, overlays=True) -> Image.Image:
        """
        Composite the visible layers inside box (x0, y0, x1, y1; exclusive end).
        With overlays, the in-progress stroke and the floating selection are
        drawn on the active layer at its place in the stack.
        """
        x0, y0, x1, y1 = box
        out = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
        for i, (ly, vis) in enumerate(zip(self.layers, self.layer_visible)):
            if not vis:
                continue
            if overlays and i == self.active_layer and self._stroke is not None:
                ly = self._stroke  # the active layer with the in-progress stroke drawn on it
            part = ly.crop(box)
            if overlays and i == self.active_layer:
                if self.sel_floating is not None:
                    _composite_at(part, self.sel_floating, self.sel_offset[0] - x0, self.sel_offset[1] - y0)
            out.alpha_composite(part)
        return out

    def get_composite(self):
        """Flattened visible layers (without in-progress overlays)."""
        if not self.layers:
            return None
        if self._composite_dirty or self._composite_cache is None:
            self._composite_cache = self._render_region((0, 0, self.width(), self.height()), overlays=False)
            self._composite_dirty = False
        return self._composite_cache.copy()

    # ---------- Layer controls ----------
    def active_layer_index(self):
        return self.active_layer

    def get_layer_list(self):
        return [(self.layer_names[i], self.layer_visible[i]) for i in range(len(self.layers))]

    def _layers_edited(self, status):
        self._mark_dirty()
        self._push_state()
        self._refresh_display()
        self.on_layers_changed()
        self.on_status(status)

    def set_active_layer(self, idx: int):
        if 0 <= idx < len(self.layers) and idx != self.active_layer:
            self._commit_floating_selection()
            self.active_layer = idx
            self.on_layers_changed()
            self.on_status(f"Active layer: {self.layer_names[idx]}")

    def layer_add(self):
        if not self.layers:
            return
        self._commit_floating_selection()
        self._layer_counter += 1
        idx = self.active_layer + 1
        self.layers.insert(idx, Image.new("RGBA", (self.width(), self.height()), (0, 0, 0, 0)))
        self.layer_visible.insert(idx, True)
        self.layer_names.insert(idx, f"Layer {self._layer_counter}")
        self.active_layer = idx
        self._layers_edited(f"Added {self.layer_names[idx]}")

    def layer_delete(self):
        if len(self.layers) <= 1:
            messagebox.showinfo("Cannot delete", "At least one layer is required.")
            return
        self._commit_floating_selection()
        name = self.layer_names[self.active_layer]
        del self.layers[self.active_layer]
        del self.layer_visible[self.active_layer]
        del self.layer_names[self.active_layer]
        self.active_layer = max(0, self.active_layer - 1)
        self._layers_edited(f"Deleted {name}")

    def layer_move(self, direction: int):
        """direction +1 moves the active layer up (toward the top of the stack)."""
        i = self.active_layer
        j = i + direction
        if 0 <= i < len(self.layers) and 0 <= j < len(self.layers):
            self._commit_floating_selection()
            self.layers[i], self.layers[j] = self.layers[j], self.layers[i]
            self.layer_visible[i], self.layer_visible[j] = self.layer_visible[j], self.layer_visible[i]
            self.layer_names[i], self.layer_names[j] = self.layer_names[j], self.layer_names[i]
            self.active_layer = j
            self._layers_edited(f"Moved {self.layer_names[j]} {'up' if direction > 0 else 'down'}")

    def layer_toggle_visibility(self, idx: int | None = None):
        if not self.layers:
            return
        idx = self.active_layer if idx is None else idx
        if not 0 <= idx < len(self.layers):
            return
        self.layer_visible[idx] = not self.layer_visible[idx]
        state = "shown" if self.layer_visible[idx] else "hidden"
        self._layers_edited(f"{self.layer_names[idx]} {state}")

    def layer_rename(self, idx: int, name: str):
        name = (name or "").strip()
        if not (0 <= idx < len(self.layers)) or not name or name == self.layer_names[idx]:
            return
        self.layer_names[idx] = name
        self._layers_edited(f"Renamed layer to {name}")

    # ---------- UI ----------
    def _build_ui(self):
        self.columnconfigure(0, weight=1)
        self.columnconfigure(1, weight=0)
        self.rowconfigure(0, weight=1)
        self.rowconfigure(1, weight=0)

        self.canvas = tk.Canvas(self, bg="#3a3a3a", highlightthickness=0, cursor="cross")
        self.canvas.grid(row=0, column=0, sticky="nsew")

        self.hbar = ttk.Scrollbar(self, orient="horizontal", command=self.canvas.xview)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        # Link scroll updates to immediately refresh our viewport-cropped image
        self.canvas.configure(
            xscrollcommand=lambda f, l: (self.hbar.set(f, l), self._on_view_scrolled()),
            yscrollcommand=lambda f, l: (self.vbar.set(f, l), self._on_view_scrolled())
        )

        self.hbar.grid(row=1, column=0, sticky="ew")
        self.vbar.grid(row=0, column=1, sticky="ns")

        self.canvas.bind("<Button-1>", lambda e: self.canvas.focus_set(), add="+")
        self.canvas.bind("<Button-3>", lambda e: self.canvas.focus_set(), add="+")
        self.canvas.bind("<KeyPress-space>", self._on_space_down)
        self.canvas.bind("<KeyRelease-space>", self._on_space_up)

        self.canvas.bind("<Button-2>", self._on_pan_press)
        self.canvas.bind("<B2-Motion>", self._on_pan_drag)
        self.canvas.bind("<ButtonRelease-2>", self._on_pan_release)

        self.canvas.bind("<Motion>", self._on_mouse_move)
        self.canvas.bind("<Leave>", lambda e: self.on_cursor(None, None))
        self.canvas.bind("<ButtonPress-1>", self._on_mouse_down, add="+")
        self.canvas.bind("<B1-Motion>", self._on_mouse_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_mouse_up)

        self.canvas.bind("<MouseWheel>", self._on_mouse_wheel)
        self.canvas.bind("<Shift-MouseWheel>", self._on_mouse_wheel)
        self.canvas.bind("<Button-4>", self._on_mouse_wheel)
        self.canvas.bind("<Button-5>", self._on_mouse_wheel)
        self.canvas.bind("<Shift-Button-4>", self._on_mouse_wheel)
        self.canvas.bind("<Shift-Button-5>", self._on_mouse_wheel)

        # Linux horizontal scroll buttons (Windows ignores these)
        try:
            self.canvas.bind("<Button-6>", self._on_mouse_wheel)
            self.canvas.bind("<Button-7>", self._on_mouse_wheel)
        except tk.TclError:
            pass

        self._first_fit_done = False
        self.canvas.bind("<Configure>", self._on_canvas_configure, add="+")

        # Scale the canvas-size handles with the screen DPI so they stay easy to grab
        dpi_scale = max(1.0, self.winfo_fpixels("1i") / 96.0)
        self._handle_size = round(HANDLE_SIZE * dpi_scale)
        self._handle_pad = round(HANDLE_PAD * dpi_scale)

        self._toplevel = self.winfo_toplevel()
        self._window_size = None
        self._window_resized_at = float("-inf")
        self._toplevel.bind("<Configure>", self._on_window_configure, add="+")

    def _on_window_configure(self, event):
        # A toplevel's <Configure> binding also fires for its child widgets; only track the window itself
        if event.widget is not self._toplevel:
            return
        size = (event.width, event.height)
        if size != self._window_size:
            self._window_size = size
            self._window_resized_at = time.monotonic()

    def _on_canvas_configure(self, event):
        if not self._first_fit_done and self.layers:
            self.fit_to_window()
            self._first_fit_done = True

    # ---------- Lifecycle ----------
    def _start_document(self, layer: Image.Image, name: str, status: str):
        self.layers = [layer]
        self.layer_visible = [True]
        self.layer_names = [name]
        self.active_layer = 0
        self._layer_counter = 1
        self._reset_selection()
        self._stroke = None
        self._gesture = False
        self._bg_cache = None
        self._invalidate()
        self.history.clear()
        self._push_state()
        self.fit_to_window()
        self.on_status(status)
        self.on_size_change(layer.width, layer.height)
        self.on_layers_changed()
        self.is_unsaved = False

    def new_blank(self, size):
        w, h = size
        self._start_document(Image.new("RGBA", (w, h), (0, 0, 0, 0)), "Layer 1", f"New {w}x{h} canvas")

    def load_image(self, image):
        self._start_document(image.convert("RGBA"), "Background", "Image loaded")

    def _reset_selection(self):
        self.sel_active = False
        self.sel_start = None
        self.sel_rect = None
        self.sel_floating = None
        self.sel_offset = (0, 0)

    # ---------- View ----------
    def set_zoom(self, zoom: int):
        zoom = clamp(zoom, 1, 16)
        if self.zoom != zoom:
            self.zoom = zoom
            self._refresh_display()
            self.on_status(f"Zoom: {self.zoom}x")
            self.on_zoom_change(self.zoom)

    def fit_to_window(self):
        if not self.layers:
            return
        cw = max(1, self.canvas.winfo_width())
        ch = max(1, self.canvas.winfo_height())
        # Leave room for the canvas-size handles so fitting doesn't add scrollbars
        zw = (cw - self._handle_pad) // max(1, self.width())
        zh = (ch - self._handle_pad) // max(1, self.height())
        self.zoom = clamp(max(1, min(zw, zh)), 1, 16)
        self._refresh_display()
        self.reset_scroll()
        self.on_zoom_change(self.zoom)

    def reset_scroll(self):
        """Scroll back to the top-left corner of the canvas."""
        self.canvas.xview_moveto(0)
        self.canvas.yview_moveto(0)

    def set_grid(self, show: bool):
        self.show_grid = show
        self._refresh_display()

    # ---------- Canvas size ----------
    def resize_canvas(self, width: int, height: int, scale: bool = False, smooth: bool = True) -> bool:
        """
        Change the canvas size. By default the image keeps its place at the
        top-left and is cropped or extended with transparency (like dragging
        Paint's canvas handles). With scale, every layer is resized to the new
        size instead (smooth = Lanczos, otherwise nearest-neighbor for crisp pixels).
        Returns True if the size changed.
        """
        if not self.layers:
            return False
        width = clamp(width, 1, MAX_CANVAS_SIDE)
        height = clamp(height, 1, MAX_CANVAS_SIDE)
        old_w, old_h = self.width(), self.height()
        if (width, height) == (old_w, old_h):
            return False

        self._commit_floating_selection()
        if scale:
            method = Image.LANCZOS if smooth else Image.NEAREST
            self.layers = [ly.resize((width, height), method) for ly in self.layers]
        else:
            resized = []
            for ly in self.layers:
                new = Image.new("RGBA", (width, height), (0, 0, 0, 0))
                new.paste(ly, (0, 0))
                resized.append(new)
            self.layers = resized

        self._reset_selection()
        self._stroke = None
        self._mark_dirty()
        self._push_state()
        self._refresh_display()
        self.on_size_change(width, height)
        self.on_layers_changed()
        verb = "Scaled image" if scale else "Canvas resized"
        self.on_status(f"{verb}: {old_w}x{old_h} \u2192 {width}x{height}")
        return True

    # ---------- Tool settings ----------
    def set_tool(self, tool: ToolType):
        # The Select and Move tools can both drag a floating selection; any other tool places it
        if tool not in (ToolType.MOVE, ToolType.SELECTION):
            self._commit_floating_selection()
        if tool == ToolType.EYEDROPPER and self.tool != ToolType.EYEDROPPER:
            self._tool_before_eyedropper = self.tool
        changed = tool != self.tool
        self.tool = tool
        if changed:
            self.on_tool_change(tool)
        self.on_status(f"Tool: {tool.value}")

    def set_brush_size(self, size: int):
        self.brush_size = clamp(size, 1, 128)
        self.on_status(f"Brush size: {self.brush_size}")

    def set_alpha(self, alpha: int):
        self.alpha = clamp(alpha, 0, 255)
        r, g, b, _ = self.color
        self.set_color((r, g, b, self.alpha))

    def set_color(self, rgba, keep_alpha=True):
        """Set the paint color. With keep_alpha the Alpha slider value is kept; otherwise rgba[3] is used."""
        if not keep_alpha and len(rgba) > 3:
            self.alpha = clamp(int(rgba[3]), 0, 255)
        self.color = (
            clamp(int(rgba[0]), 0, 255),
            clamp(int(rgba[1]), 0, 255),
            clamp(int(rgba[2]), 0, 255),
            self.alpha,
        )
        try:
            self.on_color_ui(self.color)
        except Exception:
            pass
        self.on_status(f"Color: RGBA{self.color}")

    def set_shape_fill(self, filled: bool):
        self.shape_fill = bool(filled)
        self.on_status(f"Shape fill: {'On' if self.shape_fill else 'Off'}")

    def set_fill_tolerance(self, tolerance: int):
        self.fill_tolerance = clamp(tolerance, 0, 255)
        self.on_status(f"Fill tolerance: {self.fill_tolerance}")

    # ---------- Quick Actions ----------
    def _apply_to_active_layer(self, fn, status):
        if not self.layers:
            return
        self._commit_floating_selection()
        self.layers[self.active_layer] = fn(self.layers[self.active_layer])
        self._mark_dirty()
        self._push_state()
        self._refresh_display()
        self.on_status(status)

    def quick_invert(self):
        def invert(ly):
            r, g, b, a = ly.split()
            return Image.merge("RGBA", (ImageChops.invert(r), ImageChops.invert(g), ImageChops.invert(b), a))
        self._apply_to_active_layer(invert, "Inverted colors")

    def quick_grayscale(self):
        def gray(ly):
            g = ImageOps.grayscale(ly)
            return Image.merge("RGBA", (g, g, g, ly.getchannel("A")))
        self._apply_to_active_layer(gray, "Grayscale applied")

    def quick_flip_h(self):
        self._apply_to_active_layer(lambda ly: ly.transpose(Image.FLIP_LEFT_RIGHT), "Flipped horizontally")

    def quick_flip_v(self):
        self._apply_to_active_layer(lambda ly: ly.transpose(Image.FLIP_TOP_BOTTOM), "Flipped vertically")

    def quick_trim_transparent(self):
        if not self.layers:
            return
        self._commit_floating_selection()
        comp = self.get_composite()
        bbox = comp.getchannel("A").getbbox()
        if not bbox:
            self.on_status("Nothing to trim (no opaque pixels)")
            return
        if bbox == (0, 0, self.width(), self.height()):
            self.on_status("Nothing to trim")
            return
        self.layers = [ly.crop(bbox) for ly in self.layers]
        self._reset_selection()
        self._mark_dirty()
        self._push_state()
        self._refresh_display()
        self.on_size_change(self.width(), self.height())
        self.on_layers_changed()
        self.on_status("Trimmed transparent borders")

    def make_background_transparent(self):
        """Make every pixel on the active layer that matches the most common corner color transparent."""
        if not self.layers:
            return
        self._commit_floating_selection()
        img = self.layers[self.active_layer]
        corners = [(0, 0), (img.width - 1, 0), (0, img.height - 1), (img.width - 1, img.height - 1)]
        samples = [img.getpixel(c)[:3] for c in corners]
        target = max(set(samples), key=samples.count)
        mask = color_mask(img, target)
        if mask.getbbox() is None:
            self.on_status("No background pixels found")
            return
        alpha = img.getchannel("A")
        alpha.paste(0, mask=mask)
        img.putalpha(alpha)
        self._mark_dirty()
        self._push_state()
        self._refresh_display()
        self.on_status("Background made transparent")

    # ---------- Selection ----------
    def _sel_bounds(self):
        """Inclusive bounds of the current selection (floating or not), or None."""
        if self.sel_floating is not None:
            x0, y0 = self.sel_offset
            return x0, y0, x0 + self.sel_floating.width - 1, y0 + self.sel_floating.height - 1
        if self.sel_active and self.sel_rect is not None:
            return self._norm_rect(self.sel_rect)
        return None

    def select_all(self):
        if not self.layers:
            return False
        self._commit_floating_selection()
        self.sel_active = True
        self.sel_start = (0, 0)
        self.sel_rect = (0, 0, self.width() - 1, self.height() - 1)
        self._refresh_display()
        self.on_status("Selected all")
        return True

    def clear_selection(self):
        self._commit_floating_selection()
        self._reset_selection()
        self._refresh_display()
        self.on_status("Selection cleared")

    def delete_selection(self):
        """Clear the selected area to transparency (or drop a floating selection)."""
        if not self.layers:
            return
        if self.sel_floating is not None:
            self._reset_selection()
        elif self.sel_active and self.sel_rect is not None:
            x0, y0, x1, y1 = self._norm_rect(self.sel_rect)
            ImageDraw.Draw(self.layers[self.active_layer]).rectangle([x0, y0, x1, y1], fill=(0, 0, 0, 0))
        else:
            return
        self._mark_dirty()
        self._push_state()
        self._refresh_display()
        self.on_status("Selection cleared to transparency")

    def _copy_to_os_clipboard(self, image: Image.Image):
        """Push a PIL image to the Windows clipboard in DIB and PNG formats."""
        import os
        if os.name != 'nt':
            return

        import ctypes
        from ctypes import wintypes
        from io import BytesIO

        try:
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32

            # 64-bit handle types so ctypes doesn't truncate pointers
            user32.OpenClipboard.argtypes = [wintypes.HWND]
            user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
            user32.SetClipboardData.restype = wintypes.HANDLE
            kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
            kernel32.GlobalAlloc.restype = wintypes.HANDLE
            kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
            kernel32.GlobalLock.restype = wintypes.LPVOID
            kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]
            user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
            user32.RegisterClipboardFormatW.restype = wintypes.UINT

            def put(fmt, data):
                h_mem = kernel32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
                p_mem = kernel32.GlobalLock(h_mem)
                ctypes.memmove(p_mem, data, len(data))
                kernel32.GlobalUnlock(h_mem)
                user32.SetClipboardData(fmt, h_mem)

            user32.OpenClipboard(0)
            user32.EmptyClipboard()

            # 1. DIB (for older apps such as classic Paint), flattened on white
            bg = Image.new("RGB", image.size, (255, 255, 255))
            rgba = image.convert("RGBA")
            bg.paste(rgba, mask=rgba.getchannel("A"))
            out_dib = BytesIO()
            bg.save(out_dib, "DIB")
            put(8, out_dib.getvalue())  # CF_DIB

            # 2. PNG (keeps alpha in modern apps)
            out_png = BytesIO()
            image.save(out_png, "PNG")
            put(user32.RegisterClipboardFormatW("PNG"), out_png.getvalue())

            user32.CloseClipboard()
        except Exception as e:
            print(f"OS Clipboard error: {e}")
            try:
                ctypes.windll.user32.CloseClipboard()
            except Exception:
                pass

    def copy_selection(self):
        if not self.layers:
            return False
        if self.sel_floating is not None:
            self.clipboard_image = self.sel_floating.copy()
        elif self.sel_active and self.sel_rect is not None:
            x0, y0, x1, y1 = self._norm_rect(self.sel_rect)
            self.clipboard_image = self.layers[self.active_layer].crop((x0, y0, x1 + 1, y1 + 1))
        else:
            self.on_status("Nothing selected to copy")
            return False
        self._copy_to_os_clipboard(self.clipboard_image)
        self.on_status("Selection copied to system clipboard")
        return True

    def paste_selection(self):
        if not self.layers:
            return False
        # Prefer pixel data (or a copied image file) from the OS clipboard.
        # The PNG entry keeps alpha; the DIB that ImageGrab reads does not.
        try:
            from PIL import ImageGrab
            png = _read_png_from_os_clipboard()
            os_clip = png if png is not None else ImageGrab.grabclipboard()
            if isinstance(os_clip, Image.Image):
                self.clipboard_image = os_clip.convert("RGBA")
            elif isinstance(os_clip, list) and os_clip and isinstance(os_clip[0], str):
                try:
                    self.clipboard_image = Image.open(os_clip[0]).convert("RGBA")
                except Exception:
                    pass
        except Exception:
            pass

        if self.clipboard_image is None:
            self.on_status("Clipboard is empty")
            return False

        self._commit_floating_selection()

        # Paste at the top-left of the current view
        x0 = max(0, int(self.canvas.canvasx(0) / self.zoom))
        y0 = max(0, int(self.canvas.canvasy(0) / self.zoom))
        self.sel_floating = self.clipboard_image.copy()
        self.sel_offset = (x0, y0)
        self.sel_rect = (x0, y0, x0 + self.sel_floating.width - 1, y0 + self.sel_floating.height - 1)
        self.sel_active = True
        # Like Paint: the pasted image is a selection you can drag with the Select tool
        if self.tool not in (ToolType.MOVE, ToolType.SELECTION):
            self.tool = ToolType.SELECTION
            self.on_tool_change(self.tool)

        self._mark_dirty()
        self._push_state()
        self._refresh_display()
        self.on_status("Pasted selection from system clipboard")
        return True

    # ---------- Events ----------
    def _on_space_down(self, event):
        self._space_pan_active = True
        self.canvas.config(cursor=MOVE_CURSOR)

    def _on_space_up(self, event):
        self._space_pan_active = False
        self.canvas.config(cursor=DEFAULT_CURSOR)

    def _on_pan_press(self, event):
        self.canvas.focus_set()
        self.canvas.scan_mark(event.x, event.y)
        self.canvas.config(cursor=MOVE_CURSOR)

    def _on_pan_drag(self, event):
        self.canvas.scan_dragto(event.x, event.y, gain=1)

    def _on_pan_release(self, event):
        self.canvas.config(cursor=DEFAULT_CURSOR)

    def _canvas_to_image(self, cx, cy):
        ix = int((cx + self.canvas.canvasx(0)) // self.zoom)
        iy = int((cy + self.canvas.canvasy(0)) // self.zoom)
        return ix, iy

    def _handle_boxes(self):
        """Screen boxes (canvas coords) of the right, bottom and corner canvas-size handles."""
        w = self.width() * self.zoom
        h = self.height() * self.zoom
        s = self._handle_size
        mid_x, mid_y = w // 2, h // 2
        return {
            "e": (w + 1, mid_y - s // 2, w + 1 + s, mid_y - s // 2 + s),
            "s": (mid_x - s // 2, h + 1, mid_x - s // 2 + s, h + 1 + s),
            "se": (w + 1, h + 1, w + 1 + s, h + 1 + s),
        }

    def _handle_at(self, event):
        """
        Which canvas-size handle (if any) is under the mouse. A few pixels of slack
        make them easy to grab, but never over the image itself, so painting near
        the right or bottom edge is unaffected.
        """
        if not self.layers:
            return None
        x = self.canvas.canvasx(event.x)
        y = self.canvas.canvasy(event.y)
        w = self.width() * self.zoom
        h = self.height() * self.zoom
        slack = 3
        for name, (x0, y0, x1, y1) in self._handle_boxes().items():
            left = max(x0 - slack, w) if name in ("e", "se") else x0 - slack
            top = max(y0 - slack, h) if name in ("s", "se") else y0 - slack
            if left <= x <= x1 + slack and top <= y <= y1 + slack:
                return name
        return None

    def _over_selection(self, ix, iy):
        bounds = self._sel_bounds()
        if bounds is None:
            return False
        x0, y0, x1, y1 = bounds
        return x0 <= ix <= x1 and y0 <= iy <= y1

    def _set_cursor(self, cursor):
        if self.canvas.cget("cursor") != cursor:
            self.canvas.config(cursor=cursor)

    def _on_mouse_move(self, event):
        ix, iy = self._canvas_to_image(event.x, event.y)
        if 0 <= ix < self.width() and 0 <= iy < self.height():
            self.on_cursor(ix, iy)
        else:
            self.on_cursor(None, None)

        # Hover cursor: resize arrows on the canvas handles, move arrows over a selection (Select/Move tools)
        if self._space_pan_active or self._gesture:
            return
        handle = self._handle_at(event)
        if handle:
            self._set_cursor(HANDLE_CURSORS[handle])
        elif self.tool in (ToolType.SELECTION, ToolType.MOVE) and self._over_selection(ix, iy):
            self._set_cursor(MOVE_CURSOR)
        else:
            self._set_cursor(DEFAULT_CURSOR)

    def _new_stroke_layer(self):
        """A copy of the active layer to draw the in-progress stroke or shape on."""
        return self.layers[self.active_layer].copy()

    def _start_moving_selection(self, ix, iy) -> bool:
        """Begin dragging the selection if (ix, iy) is on it; lifts the pixels into a floating selection."""
        if not self._over_selection(ix, iy):
            return False
        if self.sel_floating is None:
            layer = self.layers[self.active_layer]
            x0, y0, x1, y1 = self._norm_rect(self.sel_rect)
            self.sel_floating = layer.crop((x0, y0, x1 + 1, y1 + 1))
            ImageDraw.Draw(layer).rectangle([x0, y0, x1, y1], fill=(0, 0, 0, 0))
            self.sel_offset = (x0, y0)
            self.sel_rect = (x0, y0, x1, y1)
            self._gesture_changed = True
            self._invalidate()
        self._moving_selection = True
        return True

    def _on_mouse_down(self, event):
        self._gesture = False
        self._moving_selection = False
        self._resize_handle = None
        if not self.layers:
            return

        if time.monotonic() - self._window_resized_at < RESIZE_CLICK_GUARD:
            return  # click left over from a title-bar double-click (see RESIZE_CLICK_GUARD)

        if self._space_pan_active:
            self.canvas.scan_mark(event.x, event.y)
            return

        handle = self._handle_at(event)
        if handle:
            self._resize_handle = handle
            self._resize_target = (self.width(), self.height())
            self._gesture = True
            return

        ix, iy = self._canvas_to_image(event.x, event.y)
        if not (0 <= ix < self.width() and 0 <= iy < self.height()):
            return

        self._gesture = True
        self._gesture_changed = False
        self.last_pos = (ix, iy)
        layer = self.layers[self.active_layer]

        if self.tool == ToolType.PENCIL:
            self._stroke = self._new_stroke_layer()
            draw_brush_line(self._stroke, (ix, iy), (ix, iy), self.color, self.brush_size)
        elif self.tool == ToolType.ERASER:
            draw_brush_line(layer, (ix, iy), (ix, iy), (0, 0, 0, 0), self.brush_size)
            self._gesture_changed = True
            self._invalidate()
        elif self.tool == ToolType.EYEDROPPER:
            sample = self._render_region((ix, iy, ix + 1, iy + 1)).getpixel((0, 0))
            self.set_color(sample, keep_alpha=False)
        elif self.tool == ToolType.FILL:
            self._gesture_changed = flood_fill(layer, (ix, iy), self.color, tolerance=self.fill_tolerance)
            self._invalidate()
        elif self.tool == ToolType.MAGIC_ERASER:
            self._gesture_changed = erase_region(layer, (ix, iy), tolerance=self.fill_tolerance)
            self._invalidate()
        elif self.tool == ToolType.SELECTION:
            # Like Paint: dragging on the selection moves it; anywhere else starts a new selection
            if not self._start_moving_selection(ix, iy):
                self._commit_floating_selection()
                self.sel_active = True
                self.sel_start = (ix, iy)
                self.sel_rect = None  # created on drag; a plain click clears the selection
        elif self.tool == ToolType.MOVE:
            # A floating selection follows the drag from anywhere; otherwise start on the selection
            if self.sel_floating is not None:
                self._moving_selection = True
            else:
                self._start_moving_selection(ix, iy)
        elif self.tool in SHAPE_TOOLS:
            self.shape_start = (ix, iy)
            self._update_shape_preview(self.shape_start, (ix, iy))
        elif self.tool == ToolType.TEXT:
            self._gesture = False
            txt = simpledialog.askstring("Text", "Enter text:", parent=self)
            if txt:
                sz = simpledialog.askinteger("Text size", "Font size (px):", initialvalue=16,
                                             minvalue=6, maxvalue=512, parent=self)
                if sz:
                    self._draw_text(ix, iy, txt, sz)
            return

        self._refresh_display()

    def _drag_resize_handle(self, event):
        x = self.canvas.canvasx(event.x)
        y = self.canvas.canvasy(event.y)
        w, h = self.width(), self.height()
        if self._resize_handle in ("e", "se"):
            w = clamp(round(x / self.zoom), 1, MAX_CANVAS_SIDE)
        if self._resize_handle in ("s", "se"):
            h = clamp(round(y / self.zoom), 1, MAX_CANVAS_SIDE)
        self._resize_target = (w, h)
        self.canvas.delete("resize_outline")
        self.canvas.create_rectangle(
            0, 0, w * self.zoom, h * self.zoom,
            outline="#00c8ff", dash=(4, 3), width=1, tags="resize_outline",
        )
        self.on_status(f"Canvas: {self.width()}x{self.height()} \u2192 {w}x{h}")

    def _on_mouse_drag(self, event):
        if not self.layers:
            return
        if self._space_pan_active:
            self.canvas.scan_dragto(event.x, event.y, gain=1)
            return
        if not self._gesture:
            return
        if self._resize_handle:
            self._drag_resize_handle(event)
            return

        ix, iy = self._canvas_to_image(event.x, event.y)
        ix = clamp(ix, 0, self.width() - 1)
        iy = clamp(iy, 0, self.height() - 1)
        if (ix, iy) == self.last_pos:
            return

        if self._moving_selection and self.sel_floating is not None:
            dx = ix - self.last_pos[0]
            dy = iy - self.last_pos[1]
            ox, oy = self.sel_offset[0] + dx, self.sel_offset[1] + dy
            self.sel_offset = (ox, oy)
            self.sel_rect = (ox, oy, ox + self.sel_floating.width - 1, oy + self.sel_floating.height - 1)
            self._gesture_changed = True
        elif self.tool == ToolType.PENCIL and self._stroke is not None:
            draw_brush_line(self._stroke, self.last_pos, (ix, iy), self.color, self.brush_size)
        elif self.tool == ToolType.ERASER:
            draw_brush_line(self.layers[self.active_layer], self.last_pos, (ix, iy), (0, 0, 0, 0), self.brush_size)
            self._gesture_changed = True
            self._invalidate()
        elif self.tool == ToolType.SELECTION and self.sel_start:
            x0, y0 = self.sel_start
            self.sel_rect = self._norm_rect((x0, y0, ix, iy))
        elif self.tool in SHAPE_TOOLS and self.shape_start:
            self._update_shape_preview(self.shape_start, (ix, iy))

        self.last_pos = (ix, iy)
        self._refresh_display()

    def _on_mouse_up(self, event):
        if not self.layers or not self._gesture:
            return
        self._gesture = False

        if self._resize_handle:
            self._resize_handle = None
            self.canvas.delete("resize_outline")
            target, self._resize_target = self._resize_target, None
            if target and not self.resize_canvas(*target):
                self.on_status(f"Canvas: {self.width()}x{self.height()}")
            self._on_mouse_move(event)  # refresh the hover cursor
            return

        if self._moving_selection:
            self._moving_selection = False
        elif self.tool == ToolType.SELECTION:
            if self.sel_rect is None:
                self.clear_selection()
            else:
                x0, y0, x1, y1 = self.sel_rect
                self.on_status(f"Selected {x1 - x0 + 1}x{y1 - y0 + 1}")

        if self.tool == ToolType.PENCIL or self.tool in SHAPE_TOOLS:
            if self._stroke is not None:
                self.layers[self.active_layer] = self._stroke
                self._stroke = None
                self._gesture_changed = True
                if self.tool in SHAPE_TOOLS:
                    self.on_status({
                        ToolType.SHAPE_LINE: "Line drawn",
                        ToolType.SHAPE_RECT: "Rectangle drawn",
                        ToolType.SHAPE_ELLIPSE: "Ellipse drawn",
                    }[self.tool])
            self.shape_start = None

        if self._gesture_changed:
            self._gesture_changed = False
            self._mark_dirty()
            self._push_state()

        if self.tool == ToolType.EYEDROPPER:
            # Like Paint: after picking a color, go back to the tool used before the Eyedropper
            self.set_tool(self._tool_before_eyedropper or ToolType.PENCIL)

        self._refresh_display()
        self._on_mouse_move(event)  # refresh the hover cursor

    def _on_mouse_wheel(self, event):
        ctrl = (event.state & 0x4) != 0
        shift = (event.state & 0x1) != 0
        num = getattr(event, "num", 0)
        delta_attr = getattr(event, "delta", 0)

        if not ctrl:
            if shift or num in (6, 7):
                if delta_attr:
                    self.canvas.xview_scroll(-1 if delta_attr > 0 else 1, "units")
                elif num in (4, 6):
                    self.canvas.xview_scroll(-1, "units")
                elif num in (5, 7):
                    self.canvas.xview_scroll(1, "units")
            else:
                if delta_attr:
                    self.canvas.yview_scroll(-1 if delta_attr > 0 else 1, "units")
                elif num == 4:
                    self.canvas.yview_scroll(-1, "units")
                elif num == 5:
                    self.canvas.yview_scroll(1, "units")
            return

        if delta_attr:
            delta = 1 if delta_attr > 0 else -1
        else:
            delta = 1 if num == 4 else (-1 if num == 5 else 0)
        if delta == 0:
            return

        new_zoom = clamp(self.zoom + delta, 1, 16)
        if new_zoom == self.zoom:
            return

        cx = self.canvas.canvasx(event.x)
        cy = self.canvas.canvasy(event.y)
        old_zoom = self.zoom

        # Update the zoom without painting; we paint once after repositioning
        # the view so no intermediate frame (flicker) is shown.
        self.zoom = new_zoom
        self.on_status(f"Zoom: {self.zoom}x")
        self.on_zoom_change(self.zoom)

        scale = new_zoom / old_zoom
        new_cx = cx * scale
        new_cy = cy * scale

        total_w = self.width() * new_zoom + self._handle_pad
        total_h = self.height() * new_zoom + self._handle_pad
        cw = max(1, self.canvas.winfo_width())
        ch = max(1, self.canvas.winfo_height())
        sr_w = max(total_w, cw)
        sr_h = max(total_h, ch)

        # Hold the refresh lock so the scroll callbacks fired by moveto don't
        # each render; then render the settled view once.
        self._is_refreshing = True
        try:
            self.canvas.config(scrollregion=(0, 0, sr_w, sr_h))
            if total_w > cw:
                self.canvas.xview_moveto((new_cx - event.x) / sr_w)
            if total_h > ch:
                self.canvas.yview_moveto((new_cy - event.y) / sr_h)
        finally:
            self._is_refreshing = False

        self._refresh_display()

    # ---------- Drawing helpers ----------
    def _draw_text(self, x, y, text, size_px):
        font = None
        for font_name in ["arial.ttf", "calibri.ttf", "Helvetica.ttf", "DejaVuSans.ttf"]:
            try:
                font = ImageFont.truetype(font_name, size_px)
                break
            except IOError:
                continue
        if font is None:
            font = ImageFont.load_default()

        self._commit_floating_selection()
        ImageDraw.Draw(self.layers[self.active_layer]).text((x, y), text, fill=self.color, font=font)
        self._mark_dirty()
        self._push_state()
        self._refresh_display()
        self.on_status("Text added")

    def _point_in_rect(self, pt, rect):
        x0, y0, x1, y1 = self._norm_rect(rect)
        x, y = pt
        return x0 <= x <= x1 and y0 <= y <= y1

    @staticmethod
    def _norm_rect(rect):
        x0, y0, x1, y1 = rect
        if x0 > x1:
            x0, x1 = x1, x0
        if y0 > y1:
            y0, y1 = y1, y0
        return x0, y0, x1, y1

    def _commit_floating_selection(self):
        """Drop a floating selection onto the active layer. Not recorded in history: the
        last snapshot already holds the floating selection, which looks the same."""
        if self.sel_floating is None:
            return
        _composite_at(self.layers[self.active_layer], self.sel_floating, *self.sel_offset)
        self._reset_selection()
        self._mark_dirty()
        self._refresh_display()
        self.on_status("Selection placed")

    def _update_shape_preview(self, start, end):
        self._stroke = self._new_stroke_layer()
        draw = ImageDraw.Draw(self._stroke)
        x0, y0, x1, y1 = self._norm_rect((start[0], start[1], end[0], end[1]))
        width = self.brush_size
        fill = self.color if self.shape_fill else None
        if self.tool == ToolType.SHAPE_LINE:
            draw.line([start[0], start[1], end[0], end[1]], fill=self.color, width=width)
        elif self.tool == ToolType.SHAPE_RECT:
            draw.rectangle([x0, y0, x1, y1], fill=fill, outline=self.color, width=width)
        elif self.tool == ToolType.SHAPE_ELLIPSE:
            draw.ellipse([x0, y0, x1, y1], fill=fill, outline=self.color, width=width)

    # ---------- Undo / Redo ----------
    def _push_state(self):
        snapshot = {
            "layers": [ly.copy() for ly in self.layers],
            "visible": list(self.layer_visible),
            "names": list(self.layer_names),
            "active": self.active_layer,
            "selection": (self.sel_active, self.sel_rect,
                          self.sel_floating.copy() if self.sel_floating is not None else None,
                          self.sel_offset),
        }
        self.history.push(snapshot)

    def _restore_state(self, snapshot):
        self.layers = [ly.copy() for ly in snapshot["layers"]]
        self.layer_visible = list(snapshot["visible"])
        self.layer_names = list(snapshot["names"])
        self.active_layer = snapshot["active"]
        s_active, s_rect, s_float, s_off = snapshot["selection"]
        self.sel_active = s_active
        self.sel_rect = s_rect
        self.sel_floating = s_float.copy() if s_float is not None else None
        self.sel_offset = s_off
        self._stroke = None
        self._gesture = False
        self.shape_start = None
        self._mark_dirty()
        self._refresh_display()
        self.on_layers_changed()
        self.on_size_change(self.width(), self.height())

    def undo(self):
        snap = self.history.undo()
        if snap is not None:
            self._restore_state(snap)
            self.on_status("Undo")
        else:
            self.on_status("Nothing to undo")

    def redo(self):
        snap = self.history.redo()
        if snap is not None:
            self._restore_state(snap)
            self.on_status("Redo")
        else:
            self.on_status("Nothing to redo")

    # ---------- Rendering ----------
    def _compose_display_image(self, ix0=0, iy0=0, ix1=None, iy1=None):
        if not self.layers:
            return None
        w, h = self.width(), self.height()
        if ix1 is None:
            ix1 = w
        if iy1 is None:
            iy1 = h
        ix0 = max(0, min(ix0, w))
        iy0 = max(0, min(iy0, h))
        ix1 = max(0, min(ix1, w))
        iy1 = max(0, min(iy1, h))
        if ix0 >= ix1 or iy0 >= iy1:
            return Image.new("RGBA", (1, 1), (0, 0, 0, 0))

        box = (ix0, iy0, ix1, iy1)

        # Composite only the visible region over the checkerboard
        if self._bg_cache is None or self._bg_cache.size != (w, h):
            self._bg_cache = create_checkerboard((w, h), square_size=8).convert("RGBA")
        composed = self._bg_cache.crop(box)
        composed.alpha_composite(self._render_region(box))

        z = self.zoom
        scaled = composed.resize((composed.width * z, composed.height * z), Image.NEAREST) if z != 1 else composed

        draw = ImageDraw.Draw(scaled)

        # Selection marquee around the inclusive pixel bounds
        bounds = self._sel_bounds() if self.sel_active or self.sel_floating is not None else None
        if bounds is not None:
            sx0, sy0, sx1, sy1 = bounds
            rx0 = (sx0 - ix0) * z
            ry0 = (sy0 - iy0) * z
            rx1 = (sx1 - ix0 + 1) * z - 1
            ry1 = (sy1 - iy0 + 1) * z - 1
            draw.rectangle([rx0, ry0, rx1, ry1], outline=(0, 200, 255, 255), width=1)

        if self.show_grid and z >= 4:
            sw, sh = scaled.size
            for x in range(0, sw, z):
                draw.line([(x, 0), (x, sh)], fill=(0, 0, 0, 40))
            for y in range(0, sh, z):
                draw.line([(0, y), (sw, y)], fill=(0, 0, 0, 40))

        return scaled

    def _view_tile(self, cw, ch):
        """Image-pixel box to render for the current view (exclusive end)."""
        # Visible viewport in scaled pixels
        vx0 = max(0, int(self.canvas.canvasx(0)))
        vy0 = max(0, int(self.canvas.canvasy(0)))
        vx1 = vx0 + cw
        vy1 = vy0 + ch

        # Render ~48 screen px beyond the viewport so small scroll/zoom
        # shifts never show unpainted edges before the next refresh.
        margin = (48 // self.zoom) + 2
        ix0 = max(0, vx0 // self.zoom - margin)
        iy0 = max(0, vy0 // self.zoom - margin)
        ix1 = (vx1 // self.zoom) + margin + 1
        iy1 = (vy1 // self.zoom) + margin + 1
        return ix0, iy0, ix1, iy1

    def _on_view_scrolled(self):
        """
        Scrollbar callback. Tk calls it (once for x, once for y) shortly after
        any view change, including right after a zoom step that has already
        been rendered. Render only if the view really moved; edits call
        _refresh_display directly, so they are never skipped.
        """
        if self._is_refreshing or not self.layers:
            return
        cw = max(1, self.canvas.winfo_width())
        ch = max(1, self.canvas.winfo_height())
        if (self.zoom, self._view_tile(cw, ch)) == self._last_view:
            return
        self._refresh_display()

    def _refresh_display(self):
        # Prevent recursive calls caused by config(scrollregion=...)
        if self._is_refreshing:
            return
        self._is_refreshing = True

        try:
            if not self.layers:
                return

            # Leave a margin right/below the image for the canvas-size handles
            total_w = self.width() * self.zoom + self._handle_pad
            total_h = self.height() * self.zoom + self._handle_pad

            cw = max(1, self.canvas.winfo_width())
            ch = max(1, self.canvas.winfo_height())

            sr_w = max(total_w, cw)
            sr_h = max(total_h, ch)

            # Update the scroll bounds only if they changed, to avoid event flooding
            current_sr = self.canvas.cget("scrollregion")
            needs_sr_update = True
            if current_sr:
                try:
                    if tuple(map(int, str(current_sr).split())) == (0, 0, sr_w, sr_h):
                        needs_sr_update = False
                except Exception:
                    pass
            if needs_sr_update:
                self.canvas.config(scrollregion=(0, 0, sr_w, sr_h))

            ix0, iy0, ix1, iy1 = self._view_tile(cw, ch)
            self._last_view = (self.zoom, (ix0, iy0, ix1, iy1))

            composed = self._compose_display_image(ix0, iy0, ix1, iy1)
            if composed is None:
                return

            self._display_image = ImageTk.PhotoImage(composed)

            anchor_x = ix0 * self.zoom
            anchor_y = iy0 * self.zoom

            if self._canvas_image_id is None:
                self._canvas_image_id = self.canvas.create_image(anchor_x, anchor_y, image=self._display_image, anchor="nw")
            else:
                self.canvas.itemconfig(self._canvas_image_id, image=self._display_image)
                self.canvas.coords(self._canvas_image_id, anchor_x, anchor_y)

            self._draw_handles()
        finally:
            self._is_refreshing = False

    def _draw_handles(self):
        """Small squares on the right edge, bottom edge and corner for resizing the canvas (like Paint)."""
        for name, box in self._handle_boxes().items():
            tag = f"handle_{name}"
            if self.canvas.find_withtag(tag):
                self.canvas.coords(tag, *box)
            else:
                self.canvas.create_rectangle(*box, fill="#ffffff", outline="#3c3c3c", width=1, tags=("handle", tag))
        self.canvas.tag_raise("handle")
        self.canvas.tag_raise("resize_outline")
