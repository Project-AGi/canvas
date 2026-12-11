"""canvas - AIVA's vector drawing engine.

The language: `canvas.engine` (validate/normalize actions)
The output:  `canvas.svg` (replay actions into standalone SVG)
The beauty:  `canvas.stroke` (pressure-tapered strokes), `canvas.palette`
             (hue harmonization - a deliberate beauty floor)
"""
from .engine import (KINDS, ACTION_SCHEMA, DRAW_TOOL, DRAW_INSTRUCTIONS,
                     validate_actions, repair_model_actions, canvas_context,
                     drawing_history, drawing_summary,
                     completed_stream_actions, register_action_kind,
                     build_draw_tool, build_draw_schema, DEFAULT_ACTION_LIMIT, MAX_ACTIONS, MAX_OBJECTS)
from .svg import render
from .palette import THEMES, theme_spec
from .svg_import import sanitize_svg
from .image_source import (IMAGE_SOURCE_INSTRUCTIONS, MossUnavailableError,
                           ImageSourceError, register_image_kind,
                           resolve_image_action, generate_size,
                           detect_image_format)

__all__ = ['KINDS', 'ACTION_SCHEMA', 'DRAW_TOOL', 'DRAW_INSTRUCTIONS',
           'validate_actions', 'repair_model_actions', 'canvas_context',
           'drawing_history', 'drawing_summary', 'completed_stream_actions',
           'register_action_kind', 'build_draw_tool', 'build_draw_schema', 'render',
           'DEFAULT_ACTION_LIMIT', 'MAX_ACTIONS', 'MAX_OBJECTS', 'THEMES', 'theme_spec', 'sanitize_svg',
           'IMAGE_SOURCE_INSTRUCTIONS', 'MossUnavailableError', 'ImageSourceError',
           'register_image_kind', 'resolve_image_action', 'generate_size',
           'detect_image_format']
__version__ = '0.2.1'
