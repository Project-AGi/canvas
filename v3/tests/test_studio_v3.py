"""v3 painting studio tests: brush raster, layer compositing, worker schemas,
region rejection, merge attribution, history undo/redo/replay, project files.
"""
import base64
import io
import json

import pytest

from canvas import (render, render_png, validate_actions, repair_model_actions,
                    build_draw_schema, brush_worker_schema, shapes_worker_schema,
                    svg_worker_schema, plan_painting, assign_workers,
                    merge_worker_ops, StudioHistory, Region, raster_data_uri)
from canvas import raster as raster_mod


BRUSH = {'kind': 'brush_stroke', 'layer': 'raster', 'brush': 'soft_round',
         'color': '#cc2222', 'size': 20, 'opacity': 0.9,
         'points': [[100, 100], [200, 150], [300, 100], [400, 180]]}
RECT = {'kind': 'rectangle', 'layer': 'shapes', 'x': 200, 'y': 100,
        'width': 200, 'height': 150, 'fill': True, 'fill_color': '#2c6b5a'}
SVG_IMPORT = {'kind': 'svg', 'layer': 'svg',
              'svg': '<svg xmlns="http://www.w3.org/2000/svg">'
                     '<circle cx="500" cy="325" r="40" fill="#e8b4c8"/></svg>'}


def _schema_kinds(schema):
    return {v['properties']['kind']['enum'][0]
            for v in schema['properties']['actions']['items']['anyOf']}


def _schema_layer(schema, kind):
    for variant in schema['properties']['actions']['items']['anyOf']:
        if variant['properties']['kind']['enum'][0] == kind:
            return variant['properties']['layer']['enum']
    raise AssertionError(f'{kind} not in schema')


# ------------------------------------------------------- brush + raster --
def test_brush_stroke_renders_valid_png():
    png = render_png([BRUSH, RECT])
    assert png[:8] == b'\x89PNG\r\n\x1a\n'
    image = raster_mod.Image.open(io.BytesIO(png))
    assert image.size == (1000, 650)
    assert image.mode == 'RGB'


def test_brush_stroke_embeds_raster_png_in_svg():
    svg = render([BRUSH, RECT])
    assert 'data:image/png;base64,' in svg
    encoded = svg.split('data:image/png;base64,', 1)[1].split('"', 1)[0]
    assert base64.b64decode(encoded)[:8] == b'\x89PNG\r\n\x1a\n'


def test_each_brush_renders():
    for brush in ('soft_round', 'ink', 'marker', 'chalk'):
        stroke = {**BRUSH, 'brush': brush}
        png = render_png([stroke])
        assert png[:8] == b'\x89PNG\r\n\x1a\n'


def test_raster_erase_cuts_a_hole():
    from PIL import Image
    painted = raster_mod.render_raster_image([BRUSH])
    assert painted.split()[3].getextrema()[1] > 0  # some paint present
    erased = raster_mod.render_raster_image(
        [BRUSH, {'kind': 'erase', 'layer': 'raster',
                 'points': BRUSH['points'], 'size': 60}])
    assert erased.split()[3].getextrema()[1] < painted.split()[3].getextrema()[1]


def test_no_pillow_falls_back_to_tapered_svg(monkeypatch):
    monkeypatch.setattr(raster_mod, 'PIL_AVAILABLE', False)
    svg = render([BRUSH, RECT])
    assert 'data:image/png;base64,' not in svg
    assert '#cc2222' in svg  # the stroke still renders, as a tapered outline
    with pytest.raises(RuntimeError, match='Pillow'):
        render_png([BRUSH])


def test_raster_data_uri_none_without_raster_ops():
    assert raster_data_uri([RECT]) is None


# ------------------------------------------------- layer compositing order --
def test_layer_order_raster_shapes_svg():
    svg = render([SVG_IMPORT, RECT, BRUSH])  # input order shuffled on purpose
    raster_at = svg.index('data:image/png;base64,')
    shapes_at = svg.index('#2c6b5a')
    svg_at = svg.index('#e8b4c8')
    assert raster_at < shapes_at < svg_at


def test_svg_import_sanitized_and_nested():
    dirty = {'kind': 'svg', 'layer': 'svg',
             'svg': '<svg xmlns="http://www.w3.org/2000/svg">'
                    '<script>alert(1)</script>'
                    '<rect x="10" y="10" width="50" height="50" fill="#123456"/></svg>'}
    svg = render([dirty])
    assert '<script>' not in svg and 'alert' not in svg
    assert '#123456' in svg


# ------------------------------------------------------------ validation --
def test_brush_stroke_validation():
    with pytest.raises(ValueError):
        validate_actions([{**BRUSH, 'points': [[0, 0]]}])  # too few points
    with pytest.raises(ValueError):
        validate_actions([{**BRUSH, 'size': 0}])
    with pytest.raises(ValueError):
        validate_actions([{**BRUSH, 'color': 'red'}])
    with pytest.raises(ValueError):
        validate_actions([{**BRUSH, 'brush': 'pencil'}])
    with pytest.raises(ValueError):
        validate_actions([{**BRUSH, 'layer': 'shapes'}])  # cross-layer
    with pytest.raises(ValueError):
        validate_actions([{**BRUSH, 'points': [[0, 0]] * 2001}])


def test_cross_layer_shapes_rejected():
    with pytest.raises(ValueError):
        validate_actions([{**RECT, 'layer': 'raster'}])
    with pytest.raises(ValueError):
        validate_actions([{**SVG_IMPORT, 'layer': 'shapes'}])
    with pytest.raises(ValueError):
        validate_actions([{'kind': 'erase', 'layer': 'svg',
                           'points': [[0, 0], [10, 10]]}])


def test_layer_defaults_to_shapes_and_worker_preserved():
    normalized = validate_actions([{'kind': 'rectangle', 'x': 0, 'y': 0,
                                    'width': 10, 'height': 10, 'worker': 'shapes'}])
    assert normalized[0]['layer'] == 'shapes'
    assert normalized[0]['worker'] == 'shapes'


def test_repair_truncates_long_brush_stroke():
    repaired = repair_model_actions([{**BRUSH, 'points': [[n % 1000, 100] for n in range(2500)]}])
    assert len(repaired) == 1 and len(repaired[0]['points']) == 2000


# --------------------------------------------------------- worker schemas --
def test_worker_schemas_are_subsets_of_draw_schema():
    full = _schema_kinds(build_draw_schema())
    for schema in (brush_worker_schema(), shapes_worker_schema(), svg_worker_schema()):
        assert _schema_kinds(schema) <= full


def test_brush_worker_schema():
    schema = brush_worker_schema()
    assert _schema_kinds(schema) == {'brush_stroke', 'erase'}
    assert _schema_layer(schema, 'brush_stroke') == ['raster']
    assert _schema_layer(schema, 'erase') == ['raster']
    assert 'layer' in next(v for v in schema['properties']['actions']['items']['anyOf']
                           if v['properties']['kind']['enum'] == ['brush_stroke'])['required']


def test_shapes_worker_schema():
    schema = shapes_worker_schema()
    assert _schema_kinds(schema) == {'curve', 'path', 'polygon', 'rectangle',
                                     'ellipse', 'line', 'text'}
    assert _schema_layer(schema, 'rectangle') == ['shapes']


def test_svg_worker_schema():
    schema = svg_worker_schema()
    assert _schema_kinds(schema) == {'curve', 'path', 'polygon', 'text', 'svg'}
    assert _schema_layer(schema, 'svg') == ['svg']


# ------------------------------------------------------- plan + assignment --
def test_plan_painting_defaults():
    plan = plan_painting('a red apple on a table')
    assert plan.brief == 'a red apple on a table'
    assert [(r.name, r.layer, r.worker) for r in plan.regions] == [
        ('background', 'raster', 'brush'),
        ('subject', 'shapes', 'shapes'),
        ('detail', 'svg', 'svg')]
    assert [p.workers for p in plan.passes] == [['brush'], ['shapes'], ['svg']]


def test_plan_rejects_worker_layer_mismatch():
    with pytest.raises(ValueError, match="paints layer"):
        Region(name='bad', layer='shapes', worker='brush', bounds=[0, 0, 10, 10])


def test_assign_workers_groups_regions():
    plan = plan_painting('x')
    tasks = assign_workers(plan)
    assert set(tasks) == {'brush', 'shapes', 'svg'}
    assert tasks['brush']['layer'] == 'raster'
    assert tasks['shapes']['regions'][0]['name'] == 'subject'
    assert tasks['brush']['bounds'] == [0, 0, 1000, 650]


# ------------------------------------------------------------- merge -----
def test_merge_orders_by_layer_and_attributes():
    plan = plan_painting('x')
    region_map = {r.name: r for r in plan.regions}
    merged, rejections, attribution = merge_worker_ops(
        {'svg': [SVG_IMPORT],
         'shapes': [RECT],
         'brush': [BRUSH]}, region_map=region_map)
    assert not rejections
    assert [a['kind'] for a in merged] == ['brush_stroke', 'rectangle', 'svg']
    assert attribution == {a['id']: a['worker'] for a in merged}
    assert attribution[merged[0]['id']] == 'brush'
    assert attribution[merged[1]['id']] == 'shapes'
    assert attribution[merged[2]['id']] == 'svg'
    assert all('worker' in a for a in merged)


def test_merge_rejects_outside_region():
    plan = plan_painting('x')
    region_map = {r.name: r for r in plan.regions}
    far_rect = {'kind': 'rectangle', 'layer': 'shapes', 'x': 0, 'y': 0,
                'width': 50, 'height': 50, 'fill': True, 'fill_color': '#111111'}
    merged, rejections, _ = merge_worker_ops({'shapes': [far_rect]},
                                            region_map=region_map)
    assert merged == []
    assert len(rejections) == 1 and rejections[0]['reason'] == 'outside_region'


def test_merge_rejects_layer_mismatch():
    plan = plan_painting('x')
    region_map = {r.name: r for r in plan.regions}
    merged, rejections, _ = merge_worker_ops(
        {'shapes': [{**BRUSH}]}, region_map=region_map)
    assert merged == []
    assert rejections[0]['reason'] in ('layer_mismatch', 'invalid')


def test_merge_clamps_partial_overlap_and_records_it():
    plan = plan_painting('x')
    region_map = {r.name: r for r in plan.regions}
    # Subject region is [150, 80, 700, 490]: this rect straddles its left edge.
    rect = {'kind': 'rectangle', 'layer': 'shapes', 'x': 100, 'y': 100,
            'width': 100, 'height': 100, 'fill': True, 'fill_color': '#111111'}
    merged, rejections, _ = merge_worker_ops({'shapes': [rect]},
                                            region_map=region_map)
    assert len(merged) == 1
    assert merged[0]['x'] == 150 and merged[0]['width'] == 50
    assert len(rejections) == 1 and rejections[0]['reason'] == 'clamped'


def test_merge_rejects_invalid_and_unassigned_worker():
    plan = plan_painting('x')
    region_map = {r.name: r for r in plan.regions}
    merged, rejections, _ = merge_worker_ops(
        {'shapes': [{'kind': 'rectangle', 'layer': 'shapes', 'x': 0, 'y': 0,
                     'width': 0, 'height': 10}],
         'ghost': [RECT]}, region_map=region_map)
    assert merged == []
    assert {r['reason'] for r in rejections} == {'invalid', 'unassigned_worker'}


# ------------------------------------------------------------- history ----
def test_history_undo_redo_replay():
    history = StudioHistory(brief='apple')
    history.apply([BRUSH], worker='brush')
    history.apply([RECT], worker='shapes')
    assert len(history.ops) == 2
    assert history.undo() is True
    assert len(history.ops) == 1
    assert history.redo() is True
    assert len(history.ops) == 2
    assert history.undo() is True and history.undo() is True
    assert history.undo() is False
    assert history.ops == []
    svg = history.replay()
    assert 'data:image/png;base64,' not in svg  # empty canvas, no raster ops


def test_history_replay_matches_render():
    history = StudioHistory(brief='apple')
    history.apply([BRUSH, RECT])
    assert history.replay() == render([BRUSH, RECT])
    assert history.replay_png() == render_png([BRUSH, RECT])


def test_history_save_load_round_trip(tmp_path):
    plan = plan_painting('an apple')
    history = StudioHistory(brief='an apple', plan=plan)
    history.apply([BRUSH], worker='brush')
    history.apply([RECT], worker='shapes')
    path = tmp_path / 'project.json'
    history.save(path)
    data = json.loads(path.read_text())
    assert data['version'] == 3
    assert data['brief'] == 'an apple'
    assert data['plan']['regions'][0]['name'] == 'background'
    assert data['attribution'] == history.attribution
    loaded = StudioHistory.load(path)
    assert loaded.brief == history.brief
    assert loaded.plan.to_dict() == plan.to_dict()
    assert loaded.ops == history.ops
    assert loaded.attribution == history.attribution
    assert loaded.replay() == history.replay()


def test_history_load_rejects_wrong_version(tmp_path):
    path = tmp_path / 'old.json'
    path.write_text(json.dumps({'version': 2, 'brief': '', 'ops': []}))
    with pytest.raises(ValueError, match='version 3'):
        StudioHistory.load(path)


def test_instructions_mention_studio():
    from canvas import DRAW_INSTRUCTIONS
    for word in ('v3 painting studio', 'brush worker', 'shapes worker',
                 'SVG worker', 'ceiling, not a quota'):
        assert word in DRAW_INSTRUCTIONS
