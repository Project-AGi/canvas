"""Validate canvas actions, render them as standalone SVG/PNG, or resolve
one image action (MossImage generation or file import)."""
import argparse
import json
from pathlib import Path
import sys

from .engine import validate_actions
from .image_source import register_image_kind
from .svg import render, render_png


def read_actions(source):
    text = sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
    payload = json.loads(text)
    actions = payload.get("actions") if isinstance(payload, dict) else payload
    if not isinstance(actions, list):
        raise ValueError('Expected an action list or an object containing an "actions" list')
    return validate_actions(actions)


def _image_command(args, parser):
    """Build one image action, resolve its source, emit {"actions": [...]}.

    Moss generation needs the imaging package and MossInfer weights;
    without them the command fails with a clear error (exit 2) instead of
    a traceback. File import copies the image into the project's assets/
    by content hash. Output is a renderable action: `canvas render` on the
    emitted file draws the picture.
    """
    from .image_source import (ImageSourceError, apply_moss_options,
                               resolve_image_action)
    try:
        spec = {"kind": "image", "source": args.source,
                "x": args.x, "y": args.y, "width": args.width, "height": args.height}
        if args.source == "moss":
            if not args.prompt:
                raise ImageSourceError("source 'moss' needs --prompt")
            spec["prompt"] = args.prompt
            if args.mode:
                spec["mode"] = args.mode
                if args.mode == "edit" and not args.reference:
                    raise ImageSourceError("--mode edit needs --reference")
            if args.reference:
                spec["reference"] = args.reference
                if args.strength is not None:
                    spec["strength"] = args.strength
                if args.resize:
                    spec["resize"] = args.resize
                if args.mask:
                    spec["mask"] = args.mask
            elif args.mask or args.strength is not None or args.resize:
                raise ImageSourceError(
                    "--mask/--strength/--resize need --reference")
            apply_moss_options(device=args.device, vram_mib=args.vram_mib,
                               timeout_seconds=args.timeout)
        else:
            if not args.file:
                raise ImageSourceError("source 'file' needs --file")
            if (args.reference or args.mask or args.strength is not None
                    or args.resize or args.mode):
                raise ImageSourceError(
                    "--reference/--mask/--strength/--resize/--mode are for "
                    "source 'moss'")
            spec["file"] = args.file
        action = validate_actions([spec])[0]
        resolved = validate_actions(
            [resolve_image_action(action, project_dir=args.project_dir)])[0]
        output = json.dumps({"actions": [resolved]}, ensure_ascii=False, indent=2)
        if args.output == "-":
            sys.stdout.write(output + "\n")
        else:
            Path(args.output).write_text(output + "\n", encoding="utf-8")
    except (OSError, ValueError, TypeError, RuntimeError) as error:
        parser.exit(2, f"canvas: {error}\n")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="AIVA's vector canvas tools")
    commands = parser.add_subparsers(dest="command", required=True)
    for command, description in (
        ("render", "render JSON actions as SVG"),
        ("render-png", "render JSON actions as composited PNG (v3 studio)"),
        ("validate", "validate JSON actions and output normalized JSON"),
    ):
        subparser = commands.add_parser(command, help=description)
        subparser.add_argument("input", nargs="?", default="-", help="input JSON file (default: stdin)")
        subparser.add_argument("-o", "--output", default="-", help="output file (default: stdout)")
        if command in ("render", "render-png"):
            subparser.add_argument("--no-grain", action="store_true", help="omit the paper grain overlay")
            subparser.add_argument("--theme", choices=("dark", "light"), default="dark",
                                   help="dark: black background, mint pen; light: white, warm orange")
            subparser.add_argument("--background", help="explicit background #RRGGBB, overrides theme")
            subparser.add_argument("--pen-color", help="explicit default pen #RRGGBB, overrides theme")
    image_parser = commands.add_parser(
        "image", help="resolve one image action: MossImage generation or file import")
    image_parser.add_argument("--source", choices=("moss", "file"), required=True,
                              help="moss: generate with MossImage from --prompt; file: import --file")
    image_parser.add_argument("--prompt", help="scene description for MossImage generation")
    image_parser.add_argument("--reference",
                              help="project-relative PNG/JPG reference for img2img or --mode edit (source moss)")
    image_parser.add_argument("--mode", choices=("paint", "edit"), default=None,
                              help="MossImage path: paint from the prompt (default) "
                                   "or edit only what the prompt names in --reference")
    image_parser.add_argument("--strength", type=float, default=None,
                              help="img2img strength 0..1 (default 0.75; lower stays closer to the reference)")
    image_parser.add_argument("--mask",
                              help="project-relative PNG/JPG mask for inpainting (white regenerates, black keeps)")
    image_parser.add_argument("--resize", choices=("crop", "fit", "stretch"), default=None,
                              help="how the reference is fitted to the generation size (default crop)")
    image_parser.add_argument("--file", help="project-relative PNG/JPG/WebP path to import")
    image_parser.add_argument("--x", type=float, default=0, help="placement x (default 0)")
    image_parser.add_argument("--y", type=float, default=0, help="placement y (default 0)")
    image_parser.add_argument("--width", type=float, default=500, help="placement width (default 500)")
    image_parser.add_argument("--height", type=float, default=400, help="placement height (default 400)")
    image_parser.add_argument("--project-dir", default=None,
                              help="project directory for file import (default: current directory)")
    image_parser.add_argument("--device", default=None,
                              help="MossImage GPU device (sets MOSS_PAINT_DEVICE)")
    image_parser.add_argument("--vram-mib", type=int, default=None,
                              help="MossImage VRAM budget in MiB (sets MOSS_PAINT_VRAM_MIB)")
    image_parser.add_argument("--timeout", type=float, default=None,
                              help="MossImage timeout in seconds (sets MOSS_PAINT_TIMEOUT_SECONDS)")
    image_parser.add_argument("-o", "--output", default="-", help="output file (default: stdout)")
    args = parser.parse_args(argv)
    register_image_kind()
    if args.command == "image":
        return _image_command(args, parser)
    try:
        actions = read_actions(args.input)
        if args.command == "render":
            output = render(actions, validate=False, grain=not args.no_grain, theme=args.theme, background=args.background, pen_color=args.pen_color)
            if args.output == "-":
                sys.stdout.write(output + "\n")
            else:
                Path(args.output).write_text(output + "\n", encoding="utf-8")
        elif args.command == "render-png":
            output = render_png(actions, validate=False, theme=args.theme, background=args.background, pen_color=args.pen_color)
            if args.output == "-":
                sys.stdout.buffer.write(output)
            else:
                Path(args.output).write_bytes(output)
        else:
            output = json.dumps(actions, ensure_ascii=False, indent=2)
            if args.output == "-":
                sys.stdout.write(output + "\n")
            else:
                Path(args.output).write_text(output + "\n", encoding="utf-8")
    except (OSError, ValueError, TypeError) as error:
        parser.exit(2, f"canvas: {error}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
