import pytest
from canvas import render, validate_actions, build_draw_schema, sanitize_svg, THEMES
from canvas.palette import ensure_paint
from canvas.engine import DRAW_INSTRUCTIONS, DEFAULT_ACTION_LIMIT

ELLIPSE = [{'kind': 'ellipse', 'x': 100, 'y': 100, 'width': 200, 'height': 200, 'fill': True}]

def test_dark_default_black_mint():
    svg = render(ELLIPSE, validate=False)
    assert 'fill="#000000"' in svg and '#7be0b8' in svg

def test_light_white_orange():
    svg = render(ELLIPSE, validate=False, theme='light')
    assert 'fill="#ffffff"' in svg and '#e8a87c' in svg

def test_explicit_background_and_pen_override_theme():
    svg = render(ELLIPSE, validate=False, theme='dark',
                 background='#ffffff', pen_color='#cc2222')
    assert 'fill="#ffffff"' in svg

def test_ensure_paint_theme_not_hardcoded_warm():
    assert ensure_paint(ELLIPSE)[0]['fill_color'] == THEMES['dark']['palette'][0]
    assert ensure_paint(ELLIPSE, theme='light')[0]['fill_color'] == '#e8a87c'
    assert ensure_paint(ELLIPSE, mood='cool')[0]['fill_color'] == '#7ca8c9'

def test_action_limit_raised_and_configurable():
    assert DEFAULT_ACTION_LIMIT == 128
    assert build_draw_schema()['properties']['actions']['maxItems'] == 128
    assert build_draw_schema(10)['properties']['actions']['maxItems'] == 10
    with pytest.raises(ValueError):
        build_draw_schema(501)

def test_schema_theme_override_fields():
    props = build_draw_schema()['properties']
    assert props['theme']['enum'] == ['dark', 'light']
    assert 'background' in props and 'pen_color' in props
    assert 'override' in DRAW_INSTRUCTIONS and '128' in DRAW_INSTRUCTIONS

def test_sanitize_svg_strips_active_and_external():
    dirty = ('<svg xmlns="http://www.w3.org/2000/svg" onload="x()">'
             '<script>alert(1)</script><foreignObject><body/></foreignObject>'
             '<image href="https://example.com/x.png"/>'
             '<a href="javascript:x"><rect width="10" height="10" fill="red"/></a>'
             '<path d="M0 0L10 10" stroke="#7be0b8" onclick="y()"/>'
             '<defs><linearGradient id="g"><stop offset="0" stop-color="#fff"/></linearGradient></defs>'
             '<rect width="5" height="5" fill="url(#g)"/></svg>')
    clean = sanitize_svg(dirty)
    for bad in ('script', 'foreignObject', 'image', 'onload', 'onclick',
                'javascript', 'example.com', '<a '):
        assert bad not in clean
    assert 'url(#g)' in clean and '#7be0b8' in clean

def test_sanitize_svg_rejects_doctype_and_non_svg():
    with pytest.raises(ValueError):
        sanitize_svg('<!DOCTYPE svg [<!ENTITY x "y">]><svg/>')
    with pytest.raises(ValueError):
        sanitize_svg('<html/>')

def test_zero_size_and_negative_position_bugs():
    with pytest.raises(ValueError):
        validate_actions([{'kind': 'rectangle', 'x': 0, 'y': 0, 'width': 0, 'height': 10}])
    out = validate_actions([{'kind': 'ellipse', 'x': -50, 'y': -20, 'width': 100, 'height': 100}])[0]
    assert out['x'] == 0 and out['y'] == 0

def test_fill_none_not_rendered():
    svg = render([{'kind': 'polygon', 'points': [[0,0],[10,0],[5,10]], 'fill': True}],
                 validate=False, ensure_paint=False)
    assert 'fill="None"' not in svg

def test_500_action_ceiling_and_routing():
    assert build_draw_schema(500)['properties']['actions']['maxItems'] == 500
    many=[{'kind':'ellipse','x':i%900,'y':i%600,'width':5,'height':5,'fill':True,'fill_color':'#7be0b8'} for i in range(500)]
    assert len(validate_actions(many))==500
    for word in ('Medium routing','sanitize_svg','MOSS','ceiling, not a quota'):
        assert word in DRAW_INSTRUCTIONS
