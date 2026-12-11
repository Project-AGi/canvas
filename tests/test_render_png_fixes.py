"""render_png follow-ups from the v3 comparison (PR #7):

1. Text ignored its requested size: Pillow's `ImageFont.load_default()`
   renders ~10px no matter what `size` the action asked for, so "GALA"
   at size 72 came out ~10px tall in PNG while the SVG export was right.
2. Polygons ignored `smooth`: the SVG emitter rounds contours with
   quadratic midpoint curves, but `draw_object_pil` drew the raw points,
   so apples/leaves rendered angular in PNG and rounded in SVG.
"""
import io

import pytest
from PIL import Image, ImageChops, ImageFont

from canvas import render_png
from canvas import raster as raster_mod
from canvas.stroke import smooth_points


def _ink_bbox(png, box=(0, 0, 1000, 650)):
    """Bounding box of non-black pixels in a crop of the PNG."""
    img = Image.open(io.BytesIO(png)).convert('RGB').crop(box)
    bg = Image.new('RGB', img.size, (0, 0, 0))
    diff = ImageChops.difference(img, bg).convert('L')
    return diff.point(lambda v: 255 if v > 30 else 0).getbbox()


def _fill_count(png, color):
    img = Image.open(io.BytesIO(png)).convert('RGB')
    return img.tobytes().count(bytes(color))


def _text_action(size):
    return {'kind': 'text', 'x': 100, 'y': 100, 'text': 'GALA',
            'size': size, 'color': '#ffffff'}


# ------------------------------------------------------------------ text --
def test_text_size_72_renders_tall_not_10px():
    bbox = _ink_bbox(render_png([_text_action(72)]), box=(100, 80, 400, 220))
    assert bbox is not None
    assert bbox[3] - bbox[1] > 40  # was ~10px with load_default()


def test_text_size_scales_with_requested_size():
    small = _ink_bbox(render_png([_text_action(24)]), box=(100, 80, 400, 220))
    large = _ink_bbox(render_png([_text_action(72)]), box=(100, 80, 400, 220))
    assert small is not None and large is not None
    assert (large[3] - large[1]) > 2 * (small[3] - small[1])


def test_load_font_falls_back_without_system_fonts(monkeypatch):
    monkeypatch.setattr(raster_mod, '_FONT_DIRS', ())
    font = raster_mod._load_font(72)
    assert font is not None  # bitmap default, never a crash
    png = render_png([_text_action(72)])
    assert png[:8] == b'\x89PNG\r\n\x1a\n'


def test_load_font_returns_requested_size():
    font = raster_mod._load_font(72)
    if isinstance(font, ImageFont.FreeTypeFont):
        assert font.size == 72
    else:
        pytest.skip('no system TTF available; bitmap fallback in use')


# ---------------------------------------------------------------- smooth --
def test_smooth_points_rounds_corners():
    square = [(100, 100), (300, 100), (300, 300), (100, 300)]
    samples = smooth_points(square, closed=True)
    assert len(samples) > 20  # dense quadratic samples, not the raw 4 points
    assert samples[0] == (100.0, 100.0)
    assert samples[-1] == (100.0, 300.0)
    # The curve cuts the corner: no sample sits at the sharp vertex (300, 100).
    assert (300.0, 100.0) not in samples
    assert all(100 <= x <= 300 and 100 <= y <= 300 for x, y in samples)


def test_smooth_points_short_input_unchanged():
    assert smooth_points([(0, 0), (10, 10)]) == [(0.0, 0.0), (10.0, 10.0)]


def _square_polygon(smooth):
    return {'kind': 'polygon', 'fill': True, 'fill_color': '#ff0000',
            'stroke': False, 'smooth': smooth,
            'points': [[100, 100], [300, 100], [300, 300], [100, 300]]}


def test_smooth_polygon_png_differs_and_rounds_corners():
    plain = render_png([_square_polygon(False)])
    smooth = render_png([_square_polygon(True)])
    assert plain != smooth
    plain_count = _fill_count(plain, (255, 0, 0))
    smooth_count = _fill_count(smooth, (255, 0, 0))
    assert plain_count > 39500  # ~200x200 square, corners intact
    assert 35000 < smooth_count < plain_count  # corners rounded off


def test_smooth_diamond_vertex_cut_in_png():
    diamond = {'kind': 'polygon', 'fill': True, 'fill_color': '#ff0000',
               'stroke': False, 'smooth': True,
               'points': [[500, 100], [700, 325], [500, 550], [300, 325]]}
    img = Image.open(io.BytesIO(render_png([diamond]))).convert('RGB')
    # Just inside the sharp top vertex: filled without smoothing, cut with it.
    assert img.getpixel((520, 120)) != (255, 0, 0)
    # The middle of the diamond is still filled.
    assert img.getpixel((500, 325)) == (255, 0, 0)
