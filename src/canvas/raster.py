"""Raster layer for the v3 painting studio.

Brush strokes live on the raster layer (bottom of the composite) and are
painted with Pillow into a transparent RGBA image, which the SVG renderer
embeds as a PNG data URI.  Output is deterministic: same actions, same bytes
(no timestamps, no randomness — chalk texture is a fixed dash pattern).

When Pillow is unavailable (`PIL_AVAILABLE` False) the SVG renderer falls
back to tapered vector paths (`canvas.stroke.taper_outline`); raster-only
features (soft blur, chalk texture, true erase) degrade to that outline.
"""
import base64
import io
import math
import os

try:
    from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont
    PIL_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised by the fallback test
    Image = ImageChops = ImageDraw = ImageFilter = ImageFont = None
    PIL_AVAILABLE = False

W, H = 1000, 650

# Real TTFs for `render_png` text, by the canvas font names (see svg.py
# _FONT_STACKS). First existing file wins; when none is found (minimal
# container, no system fonts) fall back to Pillow's bitmap default, which
# ignores the requested size — same degradation as before, never a crash.
_FONT_DIRS = (
    '/usr/share/fonts/truetype/dejavu',
    '/usr/share/fonts/truetype/liberation',
    '/usr/share/fonts/truetype/noto',
    '/usr/share/fonts/truetype',
    '/usr/local/share/fonts',
    os.path.expanduser('~/.fonts'),
)
_FONT_FILES = {
    'sans': ('DejaVuSans.ttf', 'LiberationSans-Regular.ttf', 'NotoSans-Regular.ttf'),
    'serif': ('DejaVuSerif.ttf', 'LiberationSerif-Regular.ttf', 'NotoSerif-Regular.ttf'),
    'mono': ('DejaVuSansMono.ttf', 'LiberationMono-Regular.ttf', 'NotoSansMono-Regular.ttf'),
    'handwritten': ('DejaVuSerif-Italic.ttf', 'LiberationSerif-Italic.ttf', 'DejaVuSerif.ttf'),
}


def _load_font(size, font_name='sans'):
    """A Pillow font at the requested pixel size, or the bitmap default."""
    size = max(1, int(round(float(size))))
    for name in _FONT_FILES.get(font_name, _FONT_FILES['sans']):
        for directory in _FONT_DIRS:
            path = os.path.join(directory, name)
            if os.path.isfile(path):
                try:
                    return ImageFont.truetype(path, size)
                except (OSError, ValueError):
                    continue
    return ImageFont.load_default()


def _require_pil():
    if not PIL_AVAILABLE:
        raise RuntimeError('raster layer needs Pillow (pip install pillow)')


def _hex_rgb(hex_color):
    hex_color = (hex_color or '#000000').lstrip('#')
    return tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4))


def _round_line(draw, points, *, width, fill):
    """Polyline with round caps and round joins (circles at each vertex)."""
    radius = max(width / 2.0, 0.5)
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        draw.line([(x0, y0), (x1, y1)], fill=fill, width=max(1, int(round(width))))
        draw.ellipse([x0 - radius, y0 - radius, x0 + radius, y0 + radius], fill=fill)
    x1, y1 = points[-1]
    draw.ellipse([x1 - radius, y1 - radius, x1 + radius, y1 + radius], fill=fill)


def _tapered_stroke(layer, points, *, color, size, opacity):
    """Ink brush: width swells mid-stroke and tapers at both ends."""
    from .stroke import _width_envelope, sample_points
    samples = sample_points(points, cubic=False)
    if len(samples) > 2000:  # bound draw calls on very dense strokes
        step = len(samples) / 2000
        samples = [samples[int(i * step)] for i in range(2000)]
    if len(samples) < 2:
        return
    lengths = [0.0]
    for (x0, y0), (x1, y1) in zip(samples, samples[1:]):
        lengths.append(lengths[-1] + math.hypot(x1 - x0, y1 - y0))
    total = lengths[-1] or 1.0
    draw = ImageDraw.Draw(layer)
    rgb = _hex_rgb(color)
    for i, ((x0, y0), (x1, y1)) in enumerate(zip(samples, samples[1:])):
        t = lengths[i] / total
        width = _width_envelope(t, size, taper=0.55)
        alpha = int(round(255 * opacity))
        draw.line([(x0, y0), (x1, y1)], fill=rgb + (alpha,), width=max(1, int(round(width))))
        radius = max(width / 2.0, 0.5)
        draw.ellipse([x0 - radius, y0 - radius, x0 + radius, y0 + radius],
                     fill=rgb + (alpha,))


def _paint_stroke(points, *, color, size, brush, opacity):
    """Paint one brush stroke onto its own transparent layer; return it."""
    layer = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    if len(points) < 2:
        return layer
    rgb = _hex_rgb(color)
    if brush == 'ink':
        _tapered_stroke(layer, points, color=color, size=size, opacity=opacity)
        return layer
    draw = ImageDraw.Draw(layer)
    if brush == 'soft_round':
        # constant round stroke, then blur for the airbrush falloff
        _round_line(draw, points, width=size, fill=rgb + (255,))
        layer = layer.filter(ImageFilter.GaussianBlur(radius=max(1.0, size * 0.3)))
    elif brush == 'chalk':
        # fixed dash texture over a faint full line: deterministic, no RNG
        _round_line(draw, points, width=size, fill=rgb + (int(255 * 0.15 * opacity),))
        dash, gap = max(2.0, size * 1.2), max(2.0, size * 0.6)
        walked = 0.0
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            seg = math.hypot(x1 - x0, y1 - y0)
            if seg <= 0:
                continue
            t = 0.0
            while t < seg:
                end = min(t + dash, seg)
                ax, ay = x0 + (x1 - x0) * t / seg, y0 + (y1 - y0) * t / seg
                bx, by = x0 + (x1 - x0) * end / seg, y0 + (y1 - y0) * end / seg
                draw.line([(ax, ay), (bx, by)], fill=rgb + (int(255 * opacity),),
                          width=max(1, int(round(size))))
                t = end + gap
            walked += seg
    else:  # marker: constant width, translucent
        _round_line(draw, points, width=size, fill=rgb + (int(255 * 0.8 * opacity),))
    if brush != 'chalk':
        # scale the whole stroke alpha by the requested opacity
        alpha = layer.split()[3].point(lambda a: int(a * opacity))
        layer.putalpha(alpha)
    return layer


def _erase_stroke(layer, points, *, size):
    """Cut a stroke-shaped hole out of the raster layer's alpha channel."""
    mask = Image.new('L', (W, H), 0)
    draw = ImageDraw.Draw(mask)
    _round_line(draw, points, width=size, fill=255)
    alpha = ImageChops.subtract(layer.split()[3], mask)
    layer.putalpha(alpha)


def _paste_image(layer, action):
    """Paste a resolved raster-layer image (png_b64) at its placement rect.

    Unresolved images (no png_b64 yet) are skipped here — they show as a
    placeholder in the SVG export instead. A corrupt payload never breaks
    the whole raster layer.
    """
    png = action.get('png_b64') or action.get('_png_b64')
    if not png:
        return
    try:
        raw = base64.b64decode(png)
        with Image.open(io.BytesIO(raw)) as image:
            image.load()
            placed = image.convert('RGBA').resize(
                (max(1, int(float(action.get('width', 500)))),
                 max(1, int(float(action.get('height', 400))))))
            layer.alpha_composite(placed, (int(float(action.get('x', 0))),
                                           int(float(action.get('y', 0)))))
    except Exception:
        return


def render_raster_image(actions, *, width=W, height=H, pen_color='#7be0b8'):
    """Paint raster-layer actions into a transparent RGBA image.

    Only `brush_stroke` (and raster `erase`) are painted; other kinds are
    ignored here — they belong to the shapes/svg layers. `background` is not
    painted: the layer is transparent so the SVG background shows through.
    Resolved `image` actions on the raster layer are pasted at their
    placement rect (canvas.image_source).
    """
    _require_pil()
    layer = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    for action in actions or []:
        if action.get('layer') != 'raster':
            continue
        kind = action.get('kind')
        if kind == 'image':
            _paste_image(layer, action)
            continue
        points = [(float(x), float(y)) for x, y in action.get('points') or []]
        size = max(1.0, float(action.get('size', 12)))
        if kind == 'erase':
            if len(points) >= 2:
                _erase_stroke(layer, points, size=size)
        elif kind == 'brush_stroke' and len(points) >= 2:
            stroke = _paint_stroke(points, color=action.get('color') or pen_color,
                                   size=size, brush=action.get('brush', 'ink'),
                                   opacity=float(action.get('opacity', 1)))
            layer.alpha_composite(stroke)
    return layer


def render_raster_png(actions, *, width=W, height=H, pen_color='#7be0b8'):
    """Raster layer as PNG bytes (transparent background)."""
    image = render_raster_image(actions, width=width, height=height, pen_color=pen_color)
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    return buffer.getvalue()


def raster_data_uri(actions, *, width=W, height=H, pen_color='#7be0b8'):
    """Raster layer as a PNG data URI for embedding in SVG, or None if empty."""
    raster_ops = [a for a in (actions or []) if a.get('layer') == 'raster']
    if not raster_ops:
        return None
    encoded = base64.b64encode(render_raster_png(
        raster_ops, width=width, height=height, pen_color=pen_color)).decode('ascii')
    return f'data:image/png;base64,{encoded}'


def draw_object_pil(draw, obj, *, pen_color='#7be0b8', background='#000000', image=None):
    """Draw one vector (shapes/svg-layer) object onto a Pillow ImageDraw.

    Used by `canvas.svg.render_png` to produce a composited PNG. Covers the
    core vector kinds; raw `svg` imports cannot be rasterized without an SVG
    rasterizer and are skipped (they still appear in the SVG export).
    Resolved `image` actions are pasted at their placement rect when the
    base `image` is passed (render_png does); without it, or unresolved,
    a placeholder rect is drawn instead.
    """
    kind = obj.get('kind')
    if kind == 'image':
        x, y = float(obj.get('x', 0)), float(obj.get('y', 0))
        w, h = float(obj.get('width', 500)), float(obj.get('height', 400))
        png = obj.get('png_b64') or obj.get('_png_b64')
        if png and image is not None:
            try:
                raw = base64.b64decode(png)
                with Image.open(io.BytesIO(raw)) as placed:
                    placed.load()
                    resized = placed.convert('RGBA').resize(
                        (max(1, int(w)), max(1, int(h))))
                    # paste with the image as its own mask: works on the
                    # RGB base render_png uses, and keeps transparency.
                    image.paste(resized, (int(x), int(y)), resized)
                return
            except Exception:
                pass  # corrupt payload: fall through to the placeholder
        draw.rectangle([x, y, x + w, y + h], fill=(236, 233, 228, 255),
                       outline=(184, 180, 172, 255), width=2)
        return
    if kind in ('curve', 'path', 'polygon', 'line'):
        points = [(float(x), float(y)) for x, y in obj.get('points') or []]
        if len(points) < 2:
            return
        if kind == 'curve' and len(points) >= 4 and (len(points) - 1) % 3 == 0:
            from .stroke import sample_points
            points = sample_points(points, cubic=True)
        elif obj.get('smooth') and kind in ('path', 'polygon') and len(points) > 2:
            # Same quadratic midpoint rounding as the SVG emitter
            # (svg._path_from_points, smooth=True); without this, PNG
            # polygons rendered angular while the SVG export was rounded.
            from .stroke import smooth_points
            points = smooth_points(points, closed=(kind == 'polygon'))
        fill = obj.get('fill', kind == 'polygon')
        if fill and kind in ('curve', 'path', 'polygon'):
            fill_rgb = _hex_rgb(obj.get('fill_color') or pen_color)
            alpha = int(255 * float(obj.get('opacity', 1)))
            draw.polygon(points, fill=fill_rgb + (alpha,))
        if obj.get('stroke') is not False and obj.get('color'):
            rgb = _hex_rgb(obj['color'])
            alpha = int(255 * float(obj.get('opacity', 1)))
            width = max(1, int(round(float(obj.get('size', 4)))))
            draw.line(points, fill=rgb + (alpha,), width=width, joint='curve')
    elif kind in ('rectangle', 'ellipse'):
        x, y = float(obj.get('x', 0)), float(obj.get('y', 0))
        w, h = float(obj.get('width', 0)), float(obj.get('height', 0))
        box = [x, y, x + w, y + h]
        alpha = int(255 * float(obj.get('opacity', 1)))
        if obj.get('fill'):
            fill_rgb = _hex_rgb(obj.get('fill_color') or pen_color)
            shape = draw.rectangle if kind == 'rectangle' else draw.ellipse
            shape(box, fill=fill_rgb + (alpha,))
        if obj.get('stroke') is not False and obj.get('color'):
            rgb = _hex_rgb(obj['color'])
            width = max(1, int(round(float(obj.get('size', 4)))))
            shape = draw.rectangle if kind == 'rectangle' else draw.ellipse
            shape(box, outline=rgb + (alpha,), width=width)
    elif kind == 'text':
        # SVG text y is the baseline (y + size*0.8 in svg.py); Pillow
        # anchor 'ls' puts the same baseline at the given y. Previously
        # ImageFont.load_default() ignored size entirely, so size-72 text
        # rendered ~10px tall in PNG while the SVG export was correct.
        size = float(obj.get('size', 24))
        font = _load_font(size, obj.get('font', 'sans'))
        rgb = _hex_rgb(obj.get('color') or pen_color)
        alpha = int(255 * float(obj.get('opacity', 1)))
        draw.text((float(obj.get('x', 0)), float(obj.get('y', 0)) + size * 0.8),
                  str(obj.get('text', '')), fill=rgb + (alpha,), font=font,
                  anchor='ls')
    elif kind == 'letter':
        x, y = float(obj.get('x', 270)), float(obj.get('y', 20))
        w, h = float(obj.get('width', 460)), float(obj.get('height', 610))
        size = float(obj.get('size', 20))
        font = _load_font(size, obj.get('font', 'serif'))
        rgb = _hex_rgb(obj.get('color') or pen_color)
        draw.rectangle([x, y, x + w, y + h], fill=_hex_rgb(background) + (255,),
                       outline=rgb + (255,))
        line_height = float(obj.get('line_height', 1.5))
        margin = float(obj.get('margin', 40))
        for i, line in enumerate(str(obj.get('text', '')).split('\n')):
            draw.text((x + margin, y + margin + size * 0.8 + i * size * line_height),
                      line, fill=rgb + (255,), font=font, anchor='ls')
