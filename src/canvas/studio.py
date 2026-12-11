"""v3 painting studio: director plan, worker assignment, merge.

No LLM call lives here — this is the plan data model and the harness merge.
The art-director (AIVA's backend agentic model, per DRAW_INSTRUCTIONS) plans the composition and
assigns regions/layers to three workers; each worker only emits its own
toolset inside its assigned region; the harness merges in layer order.

* `plan_painting(brief)` builds a Plan: regions (name, layer, worker,
  bounds, palette, description) and passes (ordered worker groups).
* `assign_workers(plan)` turns a Plan into one task dict per worker.
* `merge_worker_ops(ops_by_worker, region_map=...)` validates every op,
  rejects ops outside their worker's region/layer (clamping a partially
  overlapping op is recorded, never silent), merges in layer order, and
  returns (merged_actions, rejections, attribution).
"""
import re
from dataclasses import dataclass, field

from .engine import (LAYERS, WORKER_LAYERS, validate_actions)

W, H = 1000, 650
_HEX = re.compile(r'#[0-9a-fA-F]{6}')


# ------------------------------------------------------------------ plan --
@dataclass
class Region:
    """One assigned patch of the canvas: name, layer, worker, bounds, palette."""
    name: str
    layer: str
    worker: str
    bounds: list  # [x, y, width, height] in canvas coordinates
    palette: list = field(default_factory=list)
    description: str = ''

    def __post_init__(self):
        if self.layer not in LAYERS:
            raise ValueError(f"Region '{self.name}': invalid layer '{self.layer}'")
        if WORKER_LAYERS.get(self.worker) != self.layer:
            raise ValueError(
                f"Region '{self.name}': worker '{self.worker}' paints layer "
                f"'{WORKER_LAYERS.get(self.worker)}', not '{self.layer}'")
        if (not isinstance(self.bounds, (list, tuple)) or len(self.bounds) != 4
                or any(not isinstance(v, (int, float)) for v in self.bounds)):
            raise ValueError(f"Region '{self.name}': bounds must be [x, y, width, height]")
        x, y, w, h = (float(v) for v in self.bounds)
        if w <= 0 or h <= 0 or x < 0 or y < 0 or x + w > W or y + h > H:
            raise ValueError(f"Region '{self.name}': bounds must fit inside {W}x{H}")
        self.bounds = [x, y, w, h]
        for color in self.palette:
            if not isinstance(color, str) or not _HEX.fullmatch(color):
                raise ValueError(f"Region '{self.name}': invalid palette color '{color}'")

    def rect(self):
        x, y, w, h = self.bounds
        return (x, y, x + w, y + h)

    def to_dict(self):
        return {'name': self.name, 'layer': self.layer, 'worker': self.worker,
                'bounds': list(self.bounds), 'palette': list(self.palette),
                'description': self.description}

    @classmethod
    def from_dict(cls, data):
        return cls(name=data['name'], layer=data['layer'], worker=data['worker'],
                   bounds=list(data['bounds']), palette=list(data.get('palette') or []),
                   description=data.get('description', ''))


@dataclass
class Pass:
    """One studio pass: a named step run by an ordered group of workers."""
    name: str
    workers: list
    description: str = ''

    def __post_init__(self):
        for worker in self.workers:
            if worker not in WORKER_LAYERS:
                raise ValueError(f"Pass '{self.name}': unknown worker '{worker}'")

    def to_dict(self):
        return {'name': self.name, 'workers': list(self.workers),
                'description': self.description}

    @classmethod
    def from_dict(cls, data):
        return cls(name=data['name'], workers=list(data['workers']),
                   description=data.get('description', ''))


@dataclass
class Plan:
    """A painting plan: brief, regions, and the passes that paint them."""
    brief: str
    regions: list
    passes: list

    def to_dict(self):
        return {'brief': self.brief,
                'regions': [r.to_dict() for r in self.regions],
                'passes': [p.to_dict() for p in self.passes]}

    @classmethod
    def from_dict(cls, data):
        return cls(brief=data['brief'],
                   regions=[Region.from_dict(r) for r in data['regions']],
                   passes=[Pass.from_dict(p) for p in data['passes']])


def plan_painting(brief, *, regions=None, passes=None):
    """Build a Plan for a brief (a plan data model, not an LLM call).

    With no regions/passes given, the starter plan covers the canvas in three
    regions: a full-canvas raster ground for the brush worker, a central
    shapes region for the main subject, and a full-canvas svg region for focal
    detail on top. The director refines bounds/palettes per brief; pass the
    explicit regions/passes to use them instead.
    """
    if regions is None:
        regions = [
            Region(name='background', layer='raster', worker='brush',
                   bounds=[0, 0, 1000, 650], palette=[],
                   description='Full-canvas painted ground: sky, land, atmosphere.'),
            Region(name='subject', layer='shapes', worker='shapes',
                   bounds=[150, 80, 700, 490], palette=[],
                   description='Main subject: editable vector forms, silhouette and anatomy.'),
            Region(name='detail', layer='svg', worker='svg',
                   bounds=[0, 0, 1000, 650], palette=[],
                   description='Focal detail and imported SVG accents on top.'),
        ]
    if passes is None:
        passes = [
            Pass(name='underpainting', workers=['brush'],
                 description='Brush worker lays the painted ground.'),
            Pass(name='forms', workers=['shapes'],
                 description='Shapes worker draws the main subject.'),
            Pass(name='detail', workers=['svg'],
                 description='SVG worker adds focal detail on top.'),
        ]
    if not regions:
        raise ValueError('A plan needs at least one region')
    if not passes:
        raise ValueError('A plan needs at least one pass')
    return Plan(brief=brief, regions=list(regions), passes=list(passes))


def assign_workers(plan):
    """Turn a Plan into one task dict per worker.

    Each task carries the worker's layer, its regions (name, bounds, palette,
    description), the union bounds of those regions, and the merged palette —
    everything a worker needs, and nothing outside its assignment.
    """
    tasks = {}
    for region in plan.regions:
        task = tasks.setdefault(region.worker, {
            'worker': region.worker, 'layer': region.layer, 'brief': plan.brief,
            'regions': [], 'palette': [], 'bounds': None})
        task['regions'].append(region.to_dict())
        for color in region.palette:
            if color not in task['palette']:
                task['palette'].append(color)
        x0, y0, x1, y1 = region.rect()
        if task['bounds'] is None:
            task['bounds'] = [x0, y0, x1 - x0, y1 - y0]
        else:
            bx, by, bw, bh = task['bounds']
            nx0, ny0 = min(bx, x0), min(by, y0)
            nx1, ny1 = max(bx + bw, x1), max(by + bh, y1)
            task['bounds'] = [nx0, ny0, nx1 - nx0, ny1 - ny0]
    return tasks


# ----------------------------------------------------------------- merge --
def _op_bounds(op):
    """Bounding box [x0, y0, x1, y1] of an action, or None if it has none."""
    if op.get('points'):
        xs = [p[0] for p in op['points']]
        ys = [p[1] for p in op['points']]
        return [min(xs), min(ys), max(xs), max(ys)]
    if all(k in op for k in ('x', 'y', 'width', 'height')):
        return [op['x'], op['y'], op['x'] + op['width'], op['y'] + op['height']]
    if 'x' in op and 'y' in op:
        size = float(op.get('size', 24))
        width = len(str(op.get('text', ''))) * size * 0.6 if op.get('text') else 0
        return [op['x'], op['y'], op['x'] + width, op['y'] + size]
    return None


def _intersects(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _inside(inner, outer):
    return (inner[0] >= outer[0] and inner[1] >= outer[1]
            and inner[2] <= outer[2] and inner[3] <= outer[3])


def _clamp_op(op, rect):
    """Clamp an action's geometry into rect [x0, y0, x1, y1]; returns a copy."""
    op = dict(op)
    x0, y0, x1, y1 = rect
    if op.get('points'):
        op['points'] = [[max(x0, min(x1, px)), max(y0, min(y1, py))]
                        for px, py in op['points']]
    if all(k in op for k in ('x', 'y', 'width', 'height')):
        # Clip the rect to the region: keep the overlapping part, not a shift.
        x0c, y0c = max(x0, op['x']), max(y0, op['y'])
        x1c, y1c = min(x1, op['x'] + op['width']), min(y1, op['y'] + op['height'])
        op['x'], op['y'] = x0c, y0c
        op['width'] = max(1, x1c - x0c)
        op['height'] = max(1, y1c - y0c)
    elif 'x' in op and 'y' in op:
        op['x'] = max(x0, min(x1, op['x']))
        op['y'] = max(y0, min(y1, op['y']))
    return op


def merge_worker_ops(ops_by_worker, *, region_map):
    """Merge per-worker ops into one layered action list.

    ops_by_worker: {worker: [action, ...]}. region_map: {name: Region} (or
    region dicts) describing every assignment. Each op is validated, then
    checked against its worker's regions and layer:

    * invalid op -> rejected, reason 'invalid'
    * op on a layer its worker was not assigned -> rejected, 'layer_mismatch'
    * op fully outside all its worker's regions -> rejected, 'outside_region'
    * op partly outside one region -> clamped into that region and kept, with
      a 'clamped' rejection recording the change (never silently moved)
    * worker with no regions in region_map -> all its ops rejected,
      'unassigned_worker'

    Returns (merged_actions, rejections, attribution). merged_actions are in
    layer order (raster, shapes, svg), stable within a layer. attribution maps
    every merged action id -> worker and is stored on each action as `worker`.
    """
    regions = {}
    for name, region in (region_map or {}).items():
        regions[name] = region if isinstance(region, Region) else Region.from_dict(region)
    by_worker = {}
    for region in regions.values():
        by_worker.setdefault(region.worker, []).append(region)

    merged, rejections, attribution = [], [], {}
    accepted = []  # (layer_rank, sequence, action)
    used_ids = set()
    sequence = 0
    for worker, ops in (ops_by_worker or {}).items():
        worker_regions = by_worker.get(worker, [])
        if not worker_regions:
            for index, op in enumerate(ops or []):
                rejections.append({'worker': worker, 'index': index,
                                  'reason': 'unassigned_worker',
                                  'detail': f"worker '{worker}' has no assigned region",
                                  'action': op})
            continue
        allowed_layers = {region.layer for region in worker_regions}
        accepted_count = 0
        for index, op in enumerate(ops or []):
            try:
                normalized = validate_actions([op])
            except Exception as error:
                rejections.append({'worker': worker, 'index': index,
                                  'reason': 'invalid', 'detail': str(error),
                                  'action': op})
                continue
            action = normalized[0]
            if action.get('layer') not in allowed_layers:
                rejections.append({'worker': worker, 'index': index,
                                  'reason': 'layer_mismatch',
                                  'detail': (f"layer '{action.get('layer')}' not assigned to "
                                             f"worker '{worker}' (assigned: {sorted(allowed_layers)})"),
                                  'action': op})
                continue
            bounds = _op_bounds(action)
            if bounds is None:
                # Control ops (clear/undo/redo) carry no geometry: keep as-is.
                pass
            else:
                containing = [r for r in worker_regions if _inside(bounds, r.rect())]
                if not containing:
                    overlapping = [r for r in worker_regions if _intersects(bounds, r.rect())]
                    if not overlapping:
                        rejections.append({'worker': worker, 'index': index,
                                          'reason': 'outside_region',
                                          'detail': (f"bounds {bounds} outside worker '{worker}' "
                                                     f"regions {[r.name for r in worker_regions]}"),
                                          'action': op})
                        continue
                    region = overlapping[0]
                    action = _clamp_op(action, region.rect())
                    rejections.append({'worker': worker, 'index': index,
                                      'reason': 'clamped',
                                      'detail': f"clamped to region '{region.name}' bounds {region.bounds}",
                                      'action': op})
            # Ops are validated one at a time, so the auto-id counter
            # (obj-1, obj-2, ...) restarts per op: dedupe here so every
            # merged action has a unique id for attribution/editing.
            if not action.get('id') or action['id'] in used_ids:
                accepted_count += 1
                action['id'] = f'{worker}-{accepted_count}'
            used_ids.add(action['id'])
            action['worker'] = worker
            attribution[action['id']] = worker
            rank = {'raster': 0, 'shapes': 1, 'svg': 2}.get(action.get('layer'), 1)
            accepted.append((rank, sequence, action))
            sequence += 1
    accepted.sort(key=lambda item: (item[0], item[1]))
    merged = [action for _, _, action in accepted]
    return merged, rejections, attribution
