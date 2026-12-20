"""
Tests that drive the real CanvasEditor and MainWindow (needs a display; skipped without one).
Run: python -m unittest discover tests
"""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "icon_editor"))

import tkinter as tk  # noqa: E402
from PIL import Image  # noqa: E402

from core.editor_tools import ToolType  # noqa: E402

try:
    _probe = tk.Tk()
    _probe.destroy()
    HAVE_DISPLAY = True
except tk.TclError:
    HAVE_DISPLAY = False

RED = (255, 0, 0, 255)
BLUE = (0, 0, 255, 255)


def ev(x, y, state=0):
    return SimpleNamespace(x=x, y=y, state=state)


@unittest.skipUnless(HAVE_DISPLAY, "needs a display")
class CanvasEditorTests(unittest.TestCase):
    def setUp(self):
        from gui.canvas_editor import CanvasEditor
        self.root = tk.Tk()
        self.root.withdraw()
        self.ed = CanvasEditor(self.root)
        self.ed.pack(fill="both", expand=True)
        self.root.update_idletasks()
        img = Image.new("RGBA", (10, 10), RED)
        self.ed.load_image(img)
        self.ed.set_zoom(1)  # canvas pixel == image pixel
        self.ed.reset_scroll()

    def tearDown(self):
        self.root.destroy()

    def drag(self, tool, start, end):
        self.ed.set_tool(tool)
        self.ed._on_mouse_down(ev(*start))
        self.ed._on_mouse_drag(ev(*end))
        self.ed._on_mouse_up(ev(*end))

    def layer(self):
        return self.ed.layers[self.ed.active_layer]

    def count(self, img, pred):
        return sum(1 for p in img.getdata() if pred(p))

    # --- selection ---
    def test_selection_copy_delete_and_move_cover_same_pixels(self):
        self.drag(ToolType.SELECTION, (2, 2), (5, 5))
        self.assertEqual(self.ed.sel_rect, (2, 2, 5, 5))
        self.ed.copy_selection()
        self.assertEqual(self.ed.clipboard_image.size, (4, 4))

        # Move the 4x4 block right by 3: exactly 16 pixels lifted and 16 placed
        self.layer().paste(BLUE, (2, 2, 6, 6))
        self.ed._invalidate()
        self.drag(ToolType.MOVE, (3, 3), (6, 3))
        self.ed.clear_selection()
        out = self.ed.get_composite()
        self.assertEqual(self.count(out, lambda p: p == BLUE), 16)
        self.assertEqual(self.count(out, lambda p: p[3] == 0), 3 * 4)  # uncovered strip
        self.assertEqual(out.getpixel((8, 5)), BLUE)
        self.assertEqual(out.getpixel((9, 5)), RED)

    def test_delete_selection_clears_selected_pixels_only(self):
        self.drag(ToolType.SELECTION, (5, 5), (2, 2))  # reversed drag
        self.ed.delete_selection()
        self.assertEqual(self.count(self.layer(), lambda p: p[3] == 0), 16)

    def test_select_all_covers_canvas(self):
        self.ed.select_all()
        self.ed.copy_selection()
        self.assertEqual(self.ed.clipboard_image.size, (10, 10))

    # --- alpha ---
    def test_translucent_brush_blends(self):
        self.ed.set_brush_size(1)
        self.ed.set_alpha(128)
        self.ed.set_color((0, 0, 255, 255))
        self.drag(ToolType.PENCIL, (1, 1), (4, 1))
        r, g, b, a = self.layer().getpixel((2, 1))
        self.assertEqual(a, 255)
        self.assertTrue(100 < r < 160 and 100 < b < 160, (r, g, b))

    def test_translucent_stroke_does_not_stack_on_itself(self):
        self.ed.set_brush_size(5)
        self.ed.set_alpha(128)
        self.ed.set_color((0, 0, 255, 255))
        self.drag(ToolType.PENCIL, (2, 5), (7, 5))  # overlapping dots
        self.assertEqual(self.layer().getpixel((4, 5)), self.layer().getpixel((5, 5)))

    def test_eyedropper_picks_alpha(self):
        self.layer().putpixel((0, 0), (10, 20, 30, 77))
        self.ed._invalidate()
        self.ed.set_tool(ToolType.EYEDROPPER)
        self.ed._on_mouse_down(ev(0, 0))
        self.ed._on_mouse_up(ev(0, 0))
        self.assertEqual(self.ed.color, (10, 20, 30, 77))
        self.assertEqual(self.ed.alpha, 77)

    # --- undo ---
    def test_quick_action_undo_redo(self):
        self.ed.quick_invert()
        self.assertEqual(self.layer().getpixel((0, 0)), (0, 255, 255, 255))
        self.ed.undo()
        self.assertEqual(self.layer().getpixel((0, 0)), RED)
        self.ed.redo()
        self.assertEqual(self.layer().getpixel((0, 0)), (0, 255, 255, 255))

    def test_undo_stroke_after_quick_action_keeps_action(self):
        self.ed.quick_invert()
        self.ed.set_brush_size(1)
        self.ed.set_color((0, 0, 0, 255))
        self.drag(ToolType.PENCIL, (0, 0), (0, 0))
        self.ed.undo()
        self.assertEqual(self.layer().getpixel((0, 0)), (0, 255, 255, 255))

    def test_text_redo(self):
        before = self.layer().copy()
        self.ed.set_color((0, 0, 0, 255))
        self.ed._draw_text(0, 0, "Hi", 8)
        after = self.layer().copy()
        self.assertNotEqual(list(before.getdata()), list(after.getdata()))
        self.ed.undo()
        self.assertEqual(list(self.layer().getdata()), list(before.getdata()))
        self.ed.redo()
        self.assertEqual(list(self.layer().getdata()), list(after.getdata()))

    def test_clicks_that_change_nothing_add_no_history(self):
        n = len(self.ed.history)
        self.ed.set_tool(ToolType.EYEDROPPER)
        self.ed._on_mouse_down(ev(1, 1))
        self.ed._on_mouse_up(ev(1, 1))
        self.drag(ToolType.SELECTION, (1, 1), (3, 3))
        self.drag(ToolType.MOVE, (8, 8), (9, 9))  # outside selection
        self.assertEqual(len(self.ed.history), n)

    def test_drag_started_outside_canvas_is_ignored(self):
        self.ed.set_tool(ToolType.PENCIL)
        self.ed._on_mouse_down(ev(500, 500))
        self.ed._on_mouse_drag(ev(2, 2))
        self.ed._on_mouse_up(ev(2, 2))
        self.assertEqual(self.layer().getpixel((2, 2)), RED)

    def test_click_right_after_window_resize_is_ignored(self):
        # Title-bar double-click maximize: Tk reports a click on the canvas right after the resize
        self.ed.set_tool(ToolType.PENCIL)
        self.ed._on_window_configure(SimpleNamespace(widget=self.root, width=1700, height=1000))
        self.drag(ToolType.PENCIL, (2, 2), (2, 2))
        self.assertEqual(self.layer().getpixel((2, 2)), RED)
        self.assertEqual(len(self.ed.history), 1)

        # Once the guard time has passed, clicks paint again
        self.ed._window_resized_at -= 1.0
        self.ed.set_color((0, 0, 0, 255))
        self.drag(ToolType.PENCIL, (2, 2), (2, 2))
        self.assertEqual(self.layer().getpixel((2, 2)), (0, 0, 0, 255))

    def test_child_widget_configure_does_not_trigger_guard(self):
        self.ed._window_resized_at = float("-inf")
        self.ed._on_window_configure(SimpleNamespace(widget=self.ed.canvas, width=5, height=5))
        self.assertEqual(self.ed._window_resized_at, float("-inf"))

    # --- quick actions ---
    def test_grayscale_keeps_transparency(self):
        self.layer().putpixel((0, 0), (0, 0, 0, 0))
        self.ed.quick_grayscale()
        self.assertEqual(self.layer().getpixel((0, 0))[3], 0)
        self.assertEqual(self.layer().getpixel((5, 5))[3], 255)

    def test_make_background_transparent(self):
        self.layer().paste(BLUE, (3, 3, 6, 6))
        self.ed.make_background_transparent()
        self.assertEqual(self.count(self.layer(), lambda p: p[3] == 0), 100 - 9)

    def test_trim(self):
        self.ed.new_blank((10, 10))
        self.layer().paste(RED, (2, 3, 5, 7))
        self.ed.quick_trim_transparent()
        self.assertEqual((self.ed.width(), self.ed.height()), (3, 4))
        self.ed.undo()
        self.assertEqual((self.ed.width(), self.ed.height()), (10, 10))

    # --- layers ---
    def test_layers_composite_and_undo(self):
        self.ed.layer_add()
        self.assertEqual(len(self.ed.layers), 2)
        self.assertEqual(self.ed.active_layer, 1)
        self.layer().paste(BLUE, (0, 0, 2, 2))
        self.ed._mark_dirty()
        self.assertEqual(self.ed.get_composite().getpixel((0, 0)), BLUE)
        self.ed.layer_toggle_visibility()
        self.assertEqual(self.ed.get_composite().getpixel((0, 0)), RED)
        self.ed.layer_rename(1, "Top")
        self.assertEqual(self.ed.layer_names[1], "Top")
        self.ed.undo()  # rename
        self.ed.undo()  # visibility
        self.ed.undo()  # add
        self.assertEqual(len(self.ed.layers), 1)

    def test_floating_selection_drawn_at_active_layer_position(self):
        self.ed.layer_add()          # layer 1 (top)
        self.layer().paste(BLUE, (0, 0, 10, 10))
        self.ed.set_active_layer(0)  # paste onto the bottom layer
        self.ed.clipboard_image = Image.new("RGBA", (2, 2), (0, 255, 0, 255))
        import PIL.ImageGrab
        orig = PIL.ImageGrab.grabclipboard
        PIL.ImageGrab.grabclipboard = lambda: None
        try:
            self.ed.paste_selection()
        finally:
            PIL.ImageGrab.grabclipboard = orig
        # The top (blue) layer covers the pasted pixels
        self.assertEqual(self.ed._render_region((0, 0, 1, 1)).getpixel((0, 0)), BLUE)


@unittest.skipUnless(HAVE_DISPLAY, "needs a display")
class MainWindowSmokeTests(unittest.TestCase):
    def test_window_builds_and_layer_panel_tracks_layers(self):
        from gui.main_window import MainWindow, APP_TITLE
        from utils.config import APP_VERSION
        app = MainWindow()
        try:
            app.withdraw()
            app.update()
            self.assertEqual(app.title(), f"{APP_TITLE} v{APP_VERSION}")
            self.assertEqual(app.layers_list.size(), 1)
            app.canvas_editor.layer_add()
            app.update()
            self.assertEqual(app.layers_list.size(), 2)
            self.assertEqual(app.layers_list.curselection(), (0,))  # new layer on top, selected
            app.layers_list.selection_clear(0, "end")
            app.layers_list.selection_set(1)
            app._on_layer_select()
            self.assertEqual(app.canvas_editor.active_layer, 0)
            for theme in ("Dark", "Light", "System"):
                app._apply_theme(theme)
            app.canvas_editor.set_color((1, 2, 3, 99), keep_alpha=False)
            app.update()
            self.assertEqual(int(float(app.alpha_scale.get())), 99)
            self.assertEqual(app.canvas_editor.alpha, 99)
        finally:
            app.destroy()


if __name__ == "__main__":
    unittest.main()
