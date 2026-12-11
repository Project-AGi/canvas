"""v3 studio history: ops-level undo/redo, replay, project files.

StudioHistory keeps the merged action list of a painting plus its brief,
plan and per-action worker attribution. Undo/redo reuse the Renderer's
snapshot semantics (a stack of op lists) but at ops level, so history works
without re-rendering. A project file is plain JSON:

    {"version": 3, "brief": ..., "plan": {...} | null,
     "ops": [...], "attribution": {action_id: worker, ...}}

`save`/`load` round-trip through `to_dict`/`from_dict`; `replay` renders
the stored ops to SVG, `replay_png` to PNG bytes.
"""
import copy
import json
from pathlib import Path

from .engine import validate_actions
from .studio import Plan

PROJECT_VERSION = 3


class StudioHistory:
    """Ops history for one studio painting."""

    def __init__(self, brief='', plan=None, ops=None, attribution=None):
        self.brief = brief
        self.plan = plan
        self.ops = list(ops or [])
        self.attribution = dict(attribution or {})
        self._undo = []
        self._redo = []

    # ------------------------------------------------------------ editing --
    def _snapshot(self):
        self._undo.append(copy.deepcopy(self.ops))
        self._redo.clear()

    def apply(self, actions, *, worker=None):
        """Validate and append actions; returns the normalized actions.

        Actions without an id get a stable `op-N` id in apply order so
        attribution always has a key. When `worker` is given it is stored on
        each action and in `attribution`.
        """
        if isinstance(actions, dict):
            actions = [actions]
        normalized = validate_actions(actions)
        self._snapshot()
        for action in normalized:
            if not action.get('id'):
                action['id'] = f"op-{len(self.ops) + 1}"
            if worker:
                action['worker'] = worker
                self.attribution[action['id']] = worker
            self.ops.append(action)
        return normalized

    def undo(self):
        """Step back one apply; returns False when there is nothing to undo."""
        if not self._undo:
            return False
        self._redo.append(copy.deepcopy(self.ops))
        self.ops = self._undo.pop()
        return True

    def redo(self):
        """Step forward one undo; returns False when there is nothing to redo."""
        if not self._redo:
            return False
        self._undo.append(copy.deepcopy(self.ops))
        self.ops = self._redo.pop()
        return True

    # ------------------------------------------------------------ replay --
    def replay(self, ops=None, **render_kwargs):
        """Render ops (default: current ops) to an SVG string."""
        from .svg import render
        return render(list(self.ops if ops is None else ops),
                      validate=False, **render_kwargs)

    def replay_png(self, ops=None, **render_kwargs):
        """Render ops (default: current ops) to PNG bytes."""
        from .svg import render_png
        return render_png(list(self.ops if ops is None else ops),
                          validate=False, **render_kwargs)

    # ----------------------------------------------------------- project --
    def to_dict(self):
        return {'version': PROJECT_VERSION, 'brief': self.brief,
                'plan': self.plan.to_dict() if self.plan else None,
                'ops': copy.deepcopy(self.ops),
                'attribution': dict(self.attribution)}

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict) or data.get('version') != PROJECT_VERSION:
            raise ValueError(f'Expected a version {PROJECT_VERSION} studio project file')
        plan = Plan.from_dict(data['plan']) if data.get('plan') else None
        history = cls(brief=data.get('brief', ''), plan=plan,
                      ops=data.get('ops') or [],
                      attribution=data.get('attribution') or {})
        return history

    def save(self, path):
        Path(path).write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2)
                              + '\n', encoding='utf-8')
        return Path(path)

    @classmethod
    def load(cls, path):
        return cls.from_dict(json.loads(Path(path).read_text(encoding='utf-8')))
