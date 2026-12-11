"""canvas - AIVA's vector drawing engine.

The language: `canvas.engine` (validate/normalize actions)
The output:  `canvas.svg` (replay actions into standalone SVG/PNG)
The beauty:  `canvas.stroke` (pressure-tapered strokes), `canvas.palette`
             (hue harmonization - a deliberate beauty floor)
The studio (v3): `canvas.raster` (Pillow brush layer), `canvas.studio`
             (director plan, worker assignment, merge), `canvas.history`
             (ops history, replay, project files)
"""
from .engine import (KINDS, LAYERS, ACTION_SCHEMA, DRAW_TOOL, DRAW_INSTRUCTIONS,
                     validate_actions, repair_model_actions, canvas_context,
                     drawing_history, drawing_summary,
                     completed_stream_actions, register_action_kind,
                     build_draw_tool, build_draw_schema,
                     brush_worker_schema, shapes_worker_schema, svg_worker_schema,
                     DEFAULT_ACTION_LIMIT, MAX_ACTIONS, MAX_OBJECTS)
from .svg import render, render_png
from .palette import THEMES, theme_spec
from .svg_import import sanitize_svg
from .raster import PIL_AVAILABLE, render_raster_png, raster_data_uri
from .studio import Plan, Region, Pass, plan_painting, assign_workers, merge_worker_ops
from .history import StudioHistory, PROJECT_VERSION
from .image_source import (IMAGE_SOURCE_INSTRUCTIONS, MossUnavailableError,
                           ImageSourceError, register_image_kind,
                           resolve_image_action, generate_size,
                           detect_image_format)

__all__ = ['KINDS', 'LAYERS', 'ACTION_SCHEMA', 'DRAW_TOOL', 'DRAW_INSTRUCTIONS',
           'validate_actions', 'repair_model_actions', 'canvas_context',
           'drawing_history', 'drawing_summary', 'completed_stream_actions',
           'register_action_kind', 'build_draw_tool', 'build_draw_schema',
           'brush_worker_schema', 'shapes_worker_schema', 'svg_worker_schema',
           'render', 'render_png',
           'DEFAULT_ACTION_LIMIT', 'MAX_ACTIONS', 'MAX_OBJECTS', 'THEMES', 'theme_spec', 'sanitize_svg',
           'PIL_AVAILABLE', 'render_raster_png', 'raster_data_uri',
           'Plan', 'Region', 'Pass', 'plan_painting', 'assign_workers', 'merge_worker_ops',
           'StudioHistory', 'PROJECT_VERSION',
           'IMAGE_SOURCE_INSTRUCTIONS', 'MossUnavailableError', 'ImageSourceError',
           'register_image_kind', 'resolve_image_action', 'generate_size',
           'detect_image_format']
__version__ = '0.3.1'
