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

## v3 painting studio

One 1000×650 coordinate system, three layers composited in order: raster
(bottom, painted), shapes (middle, vector), svg (top, imported). Every
action carries a `layer` field (`raster`|`shapes`|`svg`, default `shapes`).

- **Brush worker** (`brush_worker_schema`): `brush_stroke` + `erase` only,
  raster layer. A stroke is `{kind, layer:'raster', brush:
  soft_round|ink|marker|chalk, color #RRGGBB, size 1..120, opacity 0..1,
  points [[x,y]...]}` (2..2000 points). Pillow paints the raster layer
  (`canvas.raster`); the SVG export embeds it as a PNG data URI, and
  `render_png(actions)` returns the composited result as PNG bytes. Without
  Pillow, brush strokes fall back to tapered vector paths
  (`canvas.stroke.taper_outline`) and `render_png` raises.
- **Shapes worker** (`shapes_worker_schema`): curve/path/polygon/rectangle/
  ellipse/line/text, shapes layer. The v2 vector language, unchanged.
- **SVG worker** (`svg_worker_schema`): curve/path/polygon/text plus the
  `svg` action kind (raw SVG text, sanitized on validate), svg layer.
- **Director** (`canvas.studio`): `plan_painting(brief)` builds a Plan
  (regions + passes — a plan data model, not an LLM call);
  `assign_workers(plan)` returns one task dict per worker;
  `merge_worker_ops(ops_by_worker, region_map=...)` validates every op,
  rejects ops outside their worker's region/layer (partially overlapping ops
  are clamped into their region and the clamp is recorded, never silent),
  merges in layer order, and returns `(merged_actions, rejections,
  attribution)` with per-action worker attribution stored on the action.
- **History** (`canvas.history.StudioHistory`): ops-level apply/undo/redo,
  `replay()` to SVG, `replay_png()` to PNG, and JSON project files
  `{version: 3, brief, plan, ops, attribution}` via `save`/`load`.

`DRAW_INSTRUCTIONS` carries the v3 studio section: AIVA's backend agentic model
plans the composition, assigns regions/layers to the three workers, workers
only emit their toolset inside their region, the harness merges; 128 actions
per pass is a ceiling, not a quota — stop when the painting is complete.

```sh
canvas render actions.json -o drawing.svg        # SVG (raster embedded as PNG)
canvas render-png actions.json -o drawing.png    # composited PNG
```

Install test dependencies with `pip install -e '.[test]'` and run `pytest`
(143 tests, including `tests/test_studio_v3.py` and `tests/test_image_source.py`).

## Image source: MossImage generation or file import

One `image` action kind, two sources, resolved the same way
(`canvas.image_source`):

- **MossImage generation** (`source: 'moss'`): `{"kind":"image","source":"moss","prompt":"<detailed English scene description>","x":0,"y":0,"width":500,"height":400}`. Rendered by the Project-AGi/imaging `MossClient` (MossInfer `moss-server` sidecar) when that optional package is installed; generation size is picked from the placement (256..704 px per side, 16-pixel grid). Device/VRAM/timeout come from the `MOSS_PAINT_DEVICE` / `MOSS_PAINT_VRAM_MIB` / `MOSS_PAINT_TIMEOUT_SECONDS` environment variables, or the `canvas image` flags below. Without imaging or weights, resolution raises `MossUnavailableError` — a clear error, never a traceback — and the caller falls back to vector drawing or file import.
- **MossImage with a reference** (img2img/inpaint): add `"reference":"<project-relative PNG/JPG path>"` to a `source: 'moss'` action, plus optional `"strength": 0..1` (default 0.75; 0.25–0.45 stays close to the reference, 0.5–0.7 lets the prompt change the scene), `"resize": "crop" | "fit" | "stretch"` (default `crop`), and `"mask": "<project-relative PNG/JPG path>"` (white regenerates, black keeps the reference pixel-exact outside the mask). The reference and mask are resolved inside the project directory and passed to `MossClient.generate(init_image=..., strength=..., resize=..., mask=...)`; img2img needs the 4-step turbo LoRA (`MOSS_PAINT_TURBO=1`), and uses `MOSS_PAINT_I2I_STEPS` (default 8) because `strength` samples only the tail of the schedule. The engine has no identity lock: expect a look-alike, not the same face.
- **MossImage edit** (`"mode":"edit"`): add `"mode":"edit"` and a `"reference"` image, and phrase the prompt as an instruction that names only the change, e.g. `"Change only the background to a bright modern gym with large windows. Keep the character, face, hair, pose, outfit and composition unchanged."`. Runs the Moss-Image-Edit LoRA (30 steps, CFG 4, ~1 MP) instead of the turbo LoRA and holds the rest of the frame; it does not take `"strength"`/`"mask"`/`"resize"`. Use it for background/outfit/material changes to a supplied photo. It still paints a look-alike, not an exact copy of the face, so generate at about 1024 px: at 768 the adapter drifts to a different person.
- **File import** (`source: 'file'`): `{"kind":"image","source":"file","file":"<project-relative PNG/JPG/WebP path>","x":0,"y":0,"width":500,"height":400}`. The file is validated by magic bytes (not extension), size-checked (10 MB limit), copied into `assets/<sha256>.<ext>` by content hash, and embedded as base64 PNG (`png_b64`) so the resolved action renders anywhere. Paths must stay inside the project directory — `..` escapes and absolute paths outside it are rejected.

```sh
canvas image --source moss --prompt "a red apple on a wooden table" --width 500 --height 400 -o action.json
canvas image --source moss --prompt "the same portrait in a bright gym" \
  --reference ref.png --strength 0.45 --resize fit --width 500 --height 400 -o action.json
canvas image --source moss --mode edit \
  --prompt "Change only the background to a bright gym. Keep the character, face, hair, pose, outfit and composition unchanged." \
  --reference ref.png --width 500 --height 400 -o action.json
canvas image --source moss --prompt "a new background" \
  --reference ref.png --mask mask.png --strength 1.0 --width 500 --height 400 -o action.json
canvas image --source file --file pic.png --x 10 --y 20 --width 500 --height 400 -o action.json
canvas render action.json -o drawing.svg        # the picture is embedded
```

`resolve_image_action(action, project_dir=..., moss_client=...)` does the
same in-process (a client can be injected; tests use a stub, never the real
engine). An action that already carries `png_b64` is resolved and renders
as-is; an unresolved one renders as a dashed placeholder rect in SVG/PNG
until resolved. Images may sit on any layer (`raster` pastes into the brush
composite, `shapes`/`svg` draw in place) and pass through the studio merge
like any placed rect. `build_draw_schema(allow_paints=True)` requires
`source` on image actions; `register_image_kind()` registers the kind
(the `canvas image` command does it for you) and supersedes imagegen's
prompt-only bridge registration when called after it. The action's
`reference` is img2img (`--init-image`) by default and the edit adapter's
source when `"mode":"edit"`; the engine's protocol-only `vision_references`
conditioning is not exposed here.

A raster backend such as MOSS-Image (5B DiT, layout-JSON) belongs beside
this vector canvas as an optional image layer, not copied into it.

Medium routing: canvas polygons/curves by default for editable illustration,
diagrams and icons; raw SVG via `sanitize_svg` when SVG is supplied or precise
paths/text/gradients matter; MOSS raster paint for photoreal, texture,
painterly work, person likeness or complex scenes, with optional canvas
overlay afterwards. AIVA's backend agentic model runs 128K ctx q4 KV, so 500 actions fit
across passes (caller max_tokens still applies).
