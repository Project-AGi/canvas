# AIVA Canvas

Python drawing language and SVG renderer used by AIVA. This package is a
library and command-line tool; it does not start a ROS node.

## Install

From this repository, install into your Python environment:

```sh
python -m pip install .
```

## Command-line tools

Render an action file to standalone SVG:

```sh
canvas render actions.json -o drawing.svg
```

Check actions and write normalized JSON:

```sh
canvas validate actions.json -o normalized.json
```

Input can be a JSON array of actions or an object with an `actions` array.
For example:

```json
{"actions": [{"kind": "ellipse", "x": 100, "y": 100, "width": 200, "height": 150, "fill": true, "fill_color": "#cc2222"}]}
```

Omit the input filename or use `-` to read standard input. Output goes to
standard output unless `-o` is supplied. `canvas render --no-grain` omits the
paper grain overlay. Invalid input returns exit status 2 with an error on stderr.
The same commands are available as `python -m canvas.cli`.


The production drawing adapter and eval share `build_draw_schema`. Drawing
defaults to loose mode (`strict_geometry=False`): only geometry is required,
IDs and paint on new objects may be omitted — the harness auto-assigns stable
IDs (`obj-1`, `obj-2`, ...) in `validate_actions`/`repair_model_actions` and
`ensure_paint` fills missing paint from the theme, so loose drawings stay
editable by ID in later passes. Strict mode (`strict_geometry=True`, for
editing and eval) also requires stable IDs and explicit fill/stroke choices
for shapes. Edit operations always require a target ID in both modes, and any
supplied colors must be hex. 128 actions per pass is a ceiling, not a quota:
the prompt tells the model to use only the actions the image needs, never pad
to fill the budget, and set `more=false` and stop when the drawing is complete. `DRAW_TOOL` remains the
extensible action-language definition for clients that build their own schema.
Install test dependencies with
`pip install -e '.[test]'` and run `pytest`.

## Themes

Dark is the default: black background, mint default pen. Light: white
background, warm orange pen (`canvas render --theme light`). These are
defaults only — `render(..., background='#ffffff', pen_color='#cc2222')`,
the CLI `--background`/`--pen-color` flags, an explicit full-canvas
rectangle, or per-object `color`/`fill_color` override them whenever the
image calls for a specific background or pen colour. The draw schema
carries `theme`, `background` and `pen_color` fields for the same purpose,
and 128 actions per pass by default (configurable to 500; 500-object document ceiling, not a quota — simple images use few) for layered,
multi-pass complex paintings.

Raw SVG from a model can be imported safely with `sanitize_svg`, which
keeps drawing elements and internal gradient references while stripping
scripts, event handlers, foreignObject, images and external references.

A raster backend such as MOSS-Image (5B DiT, layout-JSON) belongs beside
this vector canvas as an optional image layer, not copied into it.

Medium routing: canvas polygons/curves by default for editable illustration,
diagrams and icons; raw SVG via `sanitize_svg` when SVG is supplied or precise
paths/text/gradients matter; MOSS raster paint for photoreal, texture,
painterly work, person likeness or complex scenes, with optional canvas
overlay afterwards. Grace back-end runs 128K ctx q4 KV, so 500 actions fit
across passes (caller max_tokens still applies).
