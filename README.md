# AIVA Canvas

Python drawing language and renderer used by AIVA. This package is a
library and command-line tool; it does not start a ROS node.

The runnable versions live side by side, each self-contained with its own
`src/`, `tests/`, `setup.py`, `demo_paint.py`, README and LICENSE. A new
version is added as a new directory; older versions are frozen snapshots,
not evolved in place and not left only as a branch or commit.

| Directory | What it is | Provenance commit |
| --- | --- | --- |
| `v1/` | Single vector canvas: 16 actions per pass, strict geometry by default, white background assumed with a warm fallback pen. No themes, no SVG import, no routing, no image source. | `b5ba12c7278921567bb05adfdfab4b86785c9046` (pre-PR #6) |
| `v2/` | Loose drawing by default with harness-assigned IDs, 128 actions per pass and a 500-object document ceiling (ceilings, not quotas), dark/light themes, safe SVG import, and the MossImage/file image source. Pure pre-studio: no painting studio. | `c66510d288e34768b607313da58ed9435f0e0b54` |
| `v3/` | Current version: the painting studio (raster/shapes/svg layers, brush raster, director plan, worker schemas, history), plus the image source including reference/strength/resize/mask for img2img and inpainting. | `99a1784a8db3c3678424eca8834d1dbe95d74bfe` (dev at the time of the move) |

`v1/` and `v2/` are byte-for-byte copies of their provenance commits,
including their original README text. `v3/` is that dev tree moved under
`v3/` unchanged; the only new files are this README and the root
`setup.py`, and the root `.gitignore`/`LICENSE` are copies of v3's.

In v3, AIVA's backend agentic model is the art director. The worker
schemas and director plan are an interface and data model only — no live
worker model is bundled or called here. Live MossImage generation needs
the optional imaging package, a MossInfer engine and weights; without
them the image source raises a clear unavailable error and file import
still works. Pillow is optional for the v3 raster layer: without it brush
strokes fall back to tapered vector paths and `render_png` raises.

## Install (current version)

The repository root packages v3, so from the root:

```sh
python -m pip install .
canvas render actions.json -o drawing.svg
```

## Run a specific version

Every version provides the same package name, `canvas`, so run one version
per environment (or per process, via `PYTHONPATH`). Install the version
directory itself:

```sh
python -m pip install ./v1     # or ./v2, or ./v3
canvas render actions.json -o drawing.svg
```

Or run it in place without installing, from that version's directory:

```sh
cd v2
PYTHONPATH=src python -m canvas.cli render actions.json -o drawing.svg
```

See each version's own README for its action language, CLI flags and
limits — they differ, and the frozen READMEs describe the code they ship
with.

## Tests

Test each version in isolation, from its own directory, so the shared
package name cannot cross versions:

```sh
cd v3
python -m pip install -e '.[test]'   # pytest + jsonschema; add Pillow for raster tests
python -m pytest
```

The same two commands work in `v1/` and `v2/` (in a separate environment,
or with `PYTHONPATH=src python -m pytest` in a fresh process).
