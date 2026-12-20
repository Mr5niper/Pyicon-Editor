from PIL import Image


def create_checkerboard(size: tuple[int, int], square_size: int = 8) -> Image.Image:
    """Light/dark gray checkerboard used behind transparent pixels."""
    w, h = size
    c1 = (220, 220, 220)
    c2 = (180, 180, 180)
    # Build one pixel per square, then scale up with NEAREST: fast even for large canvases
    cols = -(-w // square_size)
    rows = -(-h // square_size)
    small = Image.new("RGB", (cols, rows), c2)
    px = small.load()
    for y in range(rows):
        for x in range(y % 2, cols, 2):
            px[x, y] = c1
    big = small.resize((cols * square_size, rows * square_size), Image.NEAREST)
    return big.crop((0, 0, w, h))
