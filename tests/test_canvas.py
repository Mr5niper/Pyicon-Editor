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

    def paste_app_clipboard(self):
        """Paste ed.clipboard_image, ignoring whatever is on the OS clipboard."""
        from unittest import mock
        with mock.patch("gui.canvas_editor._read_png_from_os_clipboard", return_value=None), \
                mock.patch("PIL.ImageGrab.grabclipboard", return_value=None):
            self.ed.paste_selection()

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

    @unittest.skipUnless(sys.platform == "win32", "Windows clipboard")
    def test_copy_paste_keeps_alpha(self):
        self.layer().putpixel((1, 1), (0, 0, 255, 100))
        self.layer().putpixel((2, 1), (0, 0, 0, 0))
        self.ed._invalidate()
        self.drag(ToolType.SELECTION, (1, 1), (2, 2))
        self.ed.copy_selection()
        self.ed.clipboard_image = None  # make paste read the OS clipboard
        self.ed.paste_selection()
        self.assertEqual(self.ed.sel_floating.getpixel((0, 0)), (0, 0, 255, 100))
        self.assertEqual(self.ed.sel_floating.getpixel((1, 0)), (0, 0, 0, 0))

    def test_moved_selection_transparent_parts_show_what_is_under(self):
        # A transparent layer with a blue dot at (1,1) and a green dot at (7,7)
        self.ed.load_image(Image.new("RGBA", (10, 10), (0, 0, 0, 0)))
        self.layer().putpixel((1, 1), BLUE)
        self.layer().putpixel((7, 7), (0, 255, 0, 255))
        self.ed._invalidate()
        self.drag(ToolType.SELECTION, (0, 0), (2, 2))  # 3x3 box: mostly transparent around the blue dot
        self.drag(ToolType.SELECTION, (1, 1), (6, 6))  # drag it so its transparent corner sits on the green dot
        # While dragging: the green dot shows through the transparent part
        self.assertEqual(self.ed._render_region((0, 0, 10, 10)).getpixel((7, 7)), (0, 255, 0, 255))
        self.assertEqual(self.ed._render_region((0, 0, 10, 10)).getpixel((6, 6)), BLUE)
        self.ed.set_tool(ToolType.PENCIL)  # place it
        self.assertIsNone(self.ed.sel_floating)
        self.assertEqual(self.layer().getpixel((7, 7)), (0, 255, 0, 255))
        self.assertEqual(self.layer().getpixel((6, 6)), BLUE)

    # --- alpha ---
    def test_alpha_zero_fill_makes_transparent(self):
        self.ed.color = (0, 0, 0, 0)
        self.ed.set_tool(ToolType.FILL)
        self.ed._on_mouse_down(ev(3, 3))
        self.ed._on_mouse_up(ev(3, 3))
        self.assertEqual(self.count(self.layer(), lambda p: p[3] == 0), 100)
        self.ed.undo()
        self.assertEqual(self.layer().getpixel((3, 3)), RED)

    def test_translucent_brush_replaces(self):
        self.ed.set_brush_size(1)
        self.ed.set_alpha(128)
        self.ed.set_color((0, 0, 255, 255))
        self.drag(ToolType.PENCIL, (1, 1), (4, 1))
        self.assertEqual(self.layer().getpixel((2, 1)), (0, 0, 255, 128))

    def test_alpha_zero_brush_paints_transparency(self):
        self.ed.set_brush_size(1)
        self.ed.set_alpha(0)
        self.drag(ToolType.PENCIL, (1, 1), (4, 1))
        self.assertEqual(self.layer().getpixel((2, 1))[3], 0)
        self.assertEqual(self.layer().getpixel((2, 5)), RED)

    def test_alpha_zero_rectangle_paints_transparency(self):
        self.ed.set_alpha(0)
        self.ed.shape_fill = True
        self.drag(ToolType.SHAPE_RECT, (2, 2), (5, 5))
        self.assertEqual(self.count(self.layer(), lambda p: p[3] == 0), 16)

    def test_alpha_zero_text_paints_transparency(self):
        self.ed.load_image(Image.new("RGBA", (60, 30), RED))
        self.ed.set_alpha(0)
        self.ed._draw_text(2, 2, "MM", 20)
        self.assertGreater(self.count(self.layer(), lambda p: p[3] == 0), 20)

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

    # --- Paint-style tools ---
    def test_select_tool_drags_selection_when_started_on_it(self):
        self.layer().paste(BLUE, (2, 2, 4, 4))  # 2x2 blue block
        self.ed._mark_dirty()
        self.ed._push_state()
        self.drag(ToolType.SELECTION, (2, 2), (3, 3))
        self.drag(ToolType.SELECTION, (2, 2), (6, 6))  # starts on the selection -> moves it
        self.assertEqual(self.ed.tool, ToolType.SELECTION)
        self.assertIsNotNone(self.ed.sel_floating)
        self.ed.clear_selection()
        out = self.ed.get_composite()
        self.assertEqual(out.getpixel((6, 6)), BLUE)
        self.assertEqual(out.getpixel((7, 7)), BLUE)
        self.assertEqual(out.getpixel((2, 2))[3], 0)
        self.ed.undo()  # one undo step puts the block back
        self.assertEqual(self.ed.get_composite().getpixel((2, 2)), BLUE)

    def test_select_tool_drag_off_selection_starts_new_one(self):
        self.drag(ToolType.SELECTION, (1, 1), (2, 2))
        self.drag(ToolType.SELECTION, (1, 1), (5, 5))  # lift + move
        self.drag(ToolType.SELECTION, (0, 8), (2, 9))  # outside -> places the move, new selection
        self.assertIsNone(self.ed.sel_floating)
        self.assertEqual(self.ed.sel_rect, (0, 8, 2, 9))
        self.assertEqual(self.layer().getpixel((1, 1))[3], 0)  # the move was placed

    def test_hover_cursor_over_selection(self):
        self.drag(ToolType.SELECTION, (2, 2), (5, 5))
        self.ed._on_mouse_move(ev(3, 3))
        self.assertEqual(self.ed.canvas.cget("cursor"), "fleur")
        self.ed._on_mouse_move(ev(8, 8))
        self.assertEqual(self.ed.canvas.cget("cursor"), "cross")
        self.ed.set_tool(ToolType.PENCIL)
        self.ed._on_mouse_move(ev(3, 3))
        self.assertEqual(self.ed.canvas.cget("cursor"), "cross")

    def test_eyedropper_returns_to_previous_tool(self):
        seen = []
        self.ed.on_tool_change = seen.append
        for previous in (ToolType.FILL, ToolType.SHAPE_RECT, ToolType.PENCIL):
            self.ed.set_tool(previous)
            self.ed.set_tool(ToolType.EYEDROPPER)
            self.ed._on_mouse_down(ev(1, 1))
            self.ed._on_mouse_up(ev(1, 1))
            self.assertEqual(self.ed.tool, previous)
            self.assertEqual(self.ed.color[:3], RED[:3])
            self.assertEqual(seen[-1], previous)

    def test_paste_switches_to_select_tool(self):
        seen = []
        self.ed.on_tool_change = seen.append
        self.ed.set_tool(ToolType.PENCIL)
        self.ed.clipboard_image = Image.new("RGBA", (2, 2), BLUE)
        self.paste_app_clipboard()
        self.assertEqual(self.ed.tool, ToolType.SELECTION)
        self.assertEqual(seen[-1], ToolType.SELECTION)
        self.drag(ToolType.SELECTION, (0, 0), (4, 4))  # drag the pasted image
        self.ed.clear_selection()
        self.assertEqual(self.ed.get_composite().getpixel((5, 5)), BLUE)

    # --- canvas size ---
    def test_resize_canvas_extend_and_crop(self):
        self.ed.resize_canvas(15, 12)
        self.assertEqual((self.ed.width(), self.ed.height()), (15, 12))
        self.assertEqual(self.layer().getpixel((9, 9)), RED)
        self.assertEqual(self.layer().getpixel((12, 11))[3], 0)
        self.ed.resize_canvas(4, 3)
        self.assertEqual(self.layer().size, (4, 3))
        self.ed.undo()
        self.ed.undo()
        self.assertEqual((self.ed.width(), self.ed.height()), (10, 10))

    def test_resize_canvas_scale(self):
        self.layer().paste(BLUE, (0, 0, 5, 10))  # left half blue
        self.ed.resize_canvas(20, 20, scale=True, smooth=False)
        self.assertEqual(self.layer().getpixel((9, 5)), BLUE)
        self.assertEqual(self.layer().getpixel((10, 5)), RED)

    def test_resize_canvas_all_layers_and_limits(self):
        self.ed.layer_add()
        self.ed.resize_canvas(99999, 0)
        self.assertEqual({ly.size for ly in self.ed.layers}, {(4096, 1)})
        self.assertFalse(self.ed.resize_canvas(4096, 1))  # unchanged size

    def test_drag_corner_handle_resizes_canvas(self):
        # 10x10 at zoom 1: corner handle sits just past (10, 10)
        x0, y0, x1, y1 = self.ed._handle_boxes()["se"]
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        self.ed._on_mouse_move(ev(cx, cy))
        self.assertEqual(self.ed.canvas.cget("cursor"), "size_nw_se" if sys.platform == "win32" else "bottom_right_corner")
        self.ed._on_mouse_down(ev(cx, cy))
        self.ed._on_mouse_drag(ev(20, 25))
        self.assertTrue(self.ed.canvas.find_withtag("resize_outline"))
        self.ed._on_mouse_up(ev(20, 25))
        self.assertFalse(self.ed.canvas.find_withtag("resize_outline"))
        self.assertEqual((self.ed.width(), self.ed.height()), (20, 25))
        self.assertEqual(self.layer().getpixel((0, 0)), RED)  # no paint from the handle drag

    def test_painting_at_image_edge_does_not_grab_handle(self):
        self.ed.set_brush_size(1)
        self.ed.set_color((0, 0, 0, 255))
        self.drag(ToolType.PENCIL, (9, 9), (9, 9))  # bottom-right pixel, next to the corner handle
        self.assertEqual((self.ed.width(), self.ed.height()), (10, 10))
        self.assertEqual(self.layer().getpixel((9, 9)), (0, 0, 0, 255))

    def test_drag_side_handles_change_one_dimension(self):
        x0, y0, x1, y1 = self.ed._handle_boxes()["e"]
        self.ed._on_mouse_down(ev(x0 + 2, y0 + 2))
        self.ed._on_mouse_drag(ev(6, 40))
        self.ed._on_mouse_up(ev(6, 40))
        self.assertEqual((self.ed.width(), self.ed.height()), (6, 10))
        x0, y0, x1, y1 = self.ed._handle_boxes()["s"]
        self.ed._on_mouse_down(ev(x0 + 2, y0 + 2))
        self.ed._on_mouse_drag(ev(40, 14))
        self.ed._on_mouse_up(ev(40, 14))
        self.assertEqual((self.ed.width(), self.ed.height()), (6, 14))

    # --- rendering ---
    def _count_renders(self):
        calls = []
        original = self.ed._compose_display_image
        def counting(*a, **k):
            calls.append(1)
            return original(*a, **k)
        self.ed._compose_display_image = counting
        return calls

    def test_zoom_step_renders_once(self):
        self.root.deiconify()
        self.root.geometry("400x300")
        self.ed.load_image(Image.new("RGBA", (300, 300), RED))
        self.root.update()  # first show: the canvas fits the image to the window
        self.ed.set_zoom(4)
        self.root.update()
        calls = self._count_renders()
        self.ed._on_mouse_wheel(SimpleNamespace(x=100, y=100, state=0x4, delta=120, num=0))
        self.root.update()  # lets Tk's delayed scrollbar callbacks run
        self.assertEqual(self.ed.zoom, 5)
        self.assertEqual(len(calls), 1)

    def test_scrolling_still_redraws(self):
        self.root.deiconify()
        self.root.geometry("400x300")
        self.ed.load_image(Image.new("RGBA", (300, 300), RED))
        self.root.update()  # first show: the canvas fits the image to the window
        self.ed.set_zoom(8)
        self.root.update()
        calls = self._count_renders()
        before = self.ed._last_view
        self.ed.canvas.yview_scroll(10, "units")
        self.root.update()
        self.assertNotEqual(self.ed._last_view, before)
        self.assertGreaterEqual(len(calls), 1)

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
        self.paste_app_clipboard()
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
