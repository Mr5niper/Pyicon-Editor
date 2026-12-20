"""Tests for the image helpers that don't need a window. Run: python -m unittest discover tests"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "icon_editor"))

from PIL import Image  # noqa: E402

from core.editor_tools import UndoRedoStack, flood_fill, flood_fill_mask, erase_region, color_mask  # noqa: E402
from core.icon_generator import prepare_image_for_size, save_ico_from_images  # noqa: E402
from core.transparency import create_checkerboard  # noqa: E402
from utils.helpers import parse_sizes_list  # noqa: E402


class UndoStackTests(unittest.TestCase):
    def test_undo_redo_walk(self):
        s = UndoRedoStack(limit=10)
        for v in "abc":
            s.push(v)
        self.assertEqual(s.undo(), "b")
        self.assertEqual(s.undo(), "a")
        self.assertIsNone(s.undo())
        self.assertEqual(s.redo(), "b")
        s.push("d")  # drops the redo branch
        self.assertIsNone(s.redo())
        self.assertEqual(s.undo(), "b")

    def test_entry_limit(self):
        s = UndoRedoStack(limit=3)
        for v in range(10):
            s.push(v)
        self.assertEqual(len(s), 3)

    def test_memory_budget_keeps_at_least_two(self):
        s = UndoRedoStack(limit=50, max_bytes=250, size_of=lambda v: 100)
        for v in range(10):
            s.push(v)
        self.assertEqual(len(s), 2)
        s = UndoRedoStack(limit=50, max_bytes=10, size_of=lambda v: 100)
        for v in range(5):
            s.push(v)
        self.assertEqual(len(s), 2)


class FloodFillTests(unittest.TestCase):
    def _two_halves(self):
        im = Image.new("RGBA", (10, 10), (255, 0, 0, 255))
        im.paste((0, 0, 255, 255), (5, 0, 10, 10))
        return im

    def test_mask_covers_only_region(self):
        mask = flood_fill_mask(self._two_halves(), (0, 0))
        self.assertEqual(mask.getbbox(), (0, 0, 5, 10))
        self.assertEqual(sum(1 for v in mask.getdata() if v), 50)

    def test_tolerance(self):
        im = Image.new("RGBA", (4, 1), (100, 100, 100, 255))
        im.putpixel((2, 0), (110, 100, 100, 255))
        self.assertEqual(flood_fill_mask(im, (0, 0), 5).getbbox(), (0, 0, 2, 1))
        self.assertEqual(flood_fill_mask(im, (0, 0), 10).getbbox(), (0, 0, 4, 1))

    def test_concave_region(self):
        # U shape: fill must reach both arms through the bottom
        im = Image.new("RGBA", (5, 5), (0, 0, 0, 255))
        im.paste((255, 255, 255, 255), (1, 0, 4, 4))
        mask = flood_fill_mask(im, (0, 0))
        self.assertEqual(sum(1 for v in mask.getdata() if v), 25 - 12)

    def test_opaque_fill_replaces(self):
        im = self._two_halves()
        self.assertTrue(flood_fill(im, (0, 0), (0, 255, 0, 255)))
        self.assertEqual(im.getpixel((0, 0)), (0, 255, 0, 255))
        self.assertEqual(im.getpixel((9, 9)), (0, 0, 255, 255))

    def test_translucent_fill_replaces(self):
        im = self._two_halves()
        flood_fill(im, (0, 0), (0, 0, 255, 128))
        self.assertEqual(im.getpixel((0, 0)), (0, 0, 255, 128))
        self.assertEqual(im.getpixel((9, 9)), (0, 0, 255, 255))

    def test_alpha_zero_fill_makes_transparent(self):
        im = self._two_halves()
        self.assertTrue(flood_fill(im, (0, 0), (0, 0, 0, 0)))
        self.assertEqual(im.getpixel((0, 0))[3], 0)
        self.assertEqual(im.getpixel((9, 9)), (0, 0, 255, 255))

    def test_erase_region_keeps_other_pixels(self):
        im = self._two_halves()
        self.assertTrue(erase_region(im, (9, 0)))
        self.assertEqual(im.getpixel((9, 0))[3], 0)
        self.assertEqual(im.getpixel((0, 0)), (255, 0, 0, 255))

    def test_matches_reference_fill_on_random_images(self):
        import random

        def reference(im, seed, tol):
            w, h = im.size
            px = im.load()
            t = px[seed]
            seen = {seed}
            stack = [seed]
            while stack:
                x, y = stack.pop()
                for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                    if (0 <= nx < w and 0 <= ny < h and (nx, ny) not in seen
                            and all(abs(a - b) <= tol for a, b in zip(px[nx, ny], t))):
                        seen.add((nx, ny))
                        stack.append((nx, ny))
            return seen

        rng = random.Random(7)
        for _ in range(150):
            w, h = rng.randint(1, 30), rng.randint(1, 30)
            im = Image.new("RGBA", (w, h))
            pal = [(rng.randint(0, 255),) * 3 + (255,) for _ in range(3)]
            im.putdata([rng.choice(pal) if rng.random() < 0.4 else pal[0] for _ in range(w * h)])
            seed = (rng.randrange(w), rng.randrange(h))
            tol = rng.choice([0, 0, 30, 120])
            mask = flood_fill_mask(im, seed, tol)
            got = {(i % w, i // w) for i, v in enumerate(mask.getdata()) if v}
            self.assertEqual(got, reference(im, seed, tol), (w, h, seed, tol))

    def test_large_small_fill_is_fast(self):
        import time
        im = Image.new("RGBA", (3072, 3072), (255, 255, 255, 255))
        im.paste((0, 0, 0, 255), (10, 10, 31, 11))
        im.paste((0, 0, 0, 255), (10, 30, 31, 31))
        im.paste((0, 0, 0, 255), (10, 10, 11, 31))
        im.paste((0, 0, 0, 255), (30, 10, 31, 31))
        t = time.perf_counter()
        self.assertTrue(flood_fill(im, (20, 20), (255, 0, 0, 255)))
        self.assertLess(time.perf_counter() - t, 1.0)  # was ~0.9 s with the per-pixel Python version
        self.assertEqual(im.getpixel((20, 20)), (255, 0, 0, 255))
        self.assertEqual(im.getpixel((40, 40)), (255, 255, 255, 255))

    def test_seed_outside(self):
        self.assertIsNone(flood_fill_mask(self._two_halves(), (20, 0)))

    def test_color_mask(self):
        im = self._two_halves()
        im.putpixel((0, 0), (254, 0, 0, 255))
        mask = color_mask(im, (255, 0, 0))
        self.assertEqual(sum(1 for v in mask.getdata() if v), 49)


class CheckerboardTests(unittest.TestCase):
    def test_pattern_and_size(self):
        cb = create_checkerboard((20, 13), square_size=8)
        self.assertEqual(cb.size, (20, 13))
        self.assertEqual(cb.getpixel((0, 0)), (220, 220, 220))
        self.assertEqual(cb.getpixel((8, 0)), (180, 180, 180))
        self.assertEqual(cb.getpixel((8, 8)), (220, 220, 220))
        self.assertEqual(cb.getpixel((19, 12)), (180, 180, 180))


class IconTests(unittest.TestCase):
    def test_prepare_keeps_aspect_and_size(self):
        im = Image.new("RGBA", (100, 50), (255, 0, 0, 255))
        out = prepare_image_for_size(im, 32, "lanczos", maintain_aspect=True, pad_to_square=True)
        self.assertEqual(out.size, (32, 32))
        self.assertEqual(out.getpixel((0, 0))[3], 0)
        self.assertEqual(out.getpixel((16, 16))[3], 255)

    def test_ico_round_trip(self):
        im = Image.new("RGBA", (64, 64), (0, 128, 255, 255))
        sizes = [16, 32, 48]
        frames = [(s, prepare_image_for_size(im, s, "lanczos", True, True)) for s in sizes]
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "x.ico"
            save_ico_from_images(frames, out)
            with Image.open(out) as ico:
                self.assertEqual(sorted(ico.info["sizes"]), [(16, 16), (32, 32), (48, 48)])

    def test_parse_sizes(self):
        self.assertEqual(parse_sizes_list("16, 32;bad,0,2000,48"), [16, 32, 48])


if __name__ == "__main__":
    unittest.main()
