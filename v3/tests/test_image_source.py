"""Image sources: MossImage generation or file import (canvas.image_source)."""
import base64
import hashlib
import io
import json

import pytest

from canvas import validate_actions, render, render_png, build_draw_schema
from canvas import studio as studio_mod
from canvas.cli import main
from canvas.image_source import (
    MossUnavailableError, ImageSourceError, detect_image_format,
    register_image_kind, resolve_image_action)

register_image_kind()


def make_png(color=(255, 0, 0), size=(8, 6)):
    from PIL import Image
    buffer = io.BytesIO()
    Image.new('RGB', size, color).save(buffer, format='PNG')
    return buffer.getvalue()


def make_jpeg(color=(0, 0, 255), size=(8, 6)):
    from PIL import Image
    buffer = io.BytesIO()
    Image.new('RGB', size, color).save(buffer, format='JPEG')
    return buffer.getvalue()


class FakeMoss:
    """Stand-in for imagegen.moss.MossClient (never import the real one here)."""

    def __init__(self, png, available=True):
        self._png = png
        self._available = available
        self.calls = []

    def available(self):
        return self._available

    def generate(self, prompt, width, height, **kwargs):
        self.calls.append((prompt, width, height, kwargs))
        return self._png


class FailingMoss(FakeMoss):
    def generate(self, prompt, width, height, **kwargs):
        raise RuntimeError('moss-server stopped')


# ------------------------------------------------------------ validation ---
def test_prompt_only_moss_action_defaults_source():
    action = validate_actions([{'kind': 'image', 'prompt': 'a red apple',
                                'x': 10, 'y': 10, 'width': 500, 'height': 400}])[0]
    assert action['source'] == 'moss'
    assert action['prompt'] == 'a red apple'


def test_file_action_needs_file_not_prompt():
    action = validate_actions([{'kind': 'image', 'source': 'file', 'file': 'pic.png',
                                'x': 0, 'y': 0, 'width': 500, 'height': 400}])[0]
    assert action['source'] == 'file'
    assert 'prompt' not in action


def test_bad_source_rejected():
    with pytest.raises(ValueError):
        validate_actions([{'kind': 'image', 'source': 'sidecar',
                           'prompt': 'x', 'width': 100, 'height': 100}])


def test_moss_action_without_prompt_rejected():
    with pytest.raises(ValueError):
        validate_actions([{'kind': 'image', 'source': 'moss',
                           'width': 100, 'height': 100}])


def test_file_action_without_file_rejected():
    with pytest.raises(ValueError):
        validate_actions([{'kind': 'image', 'source': 'file',
                           'width': 100, 'height': 100}])


def test_resolved_action_validates_and_renders():
    png = make_png()
    action = validate_actions([{'kind': 'image', 'source': 'moss',
                                'prompt': 'a red apple', 'x': 10, 'y': 20,
                                'width': 100, 'height': 80,
                                'png_b64': base64.b64encode(png).decode()}])[0]
    svg = render([action], validate=False)
    assert 'data:image/png;base64,' in svg
    assert '<image x="10" y="20" width="100" height="80"' in svg


def test_unresolved_action_renders_placeholder():
    action = validate_actions([{'kind': 'image', 'source': 'file', 'file': 'pic.png',
                                'x': 10, 'y': 20, 'width': 100, 'height': 80}])[0]
    assert 'stroke-dasharray' in render([action], validate=False)


def test_bad_png_b64_rejected():
    with pytest.raises(ValueError):
        validate_actions([{'kind': 'image', 'source': 'moss', 'prompt': 'x',
                           'width': 100, 'height': 100,
                           'png_b64': 'not-base64!!'}])
    with pytest.raises(ValueError):
        validate_actions([{'kind': 'image', 'source': 'moss', 'prompt': 'x',
                           'width': 100, 'height': 100,
                           'png_b64': base64.b64encode(b'hello').decode()}])


def test_bad_asset_and_sha256_rejected():
    with pytest.raises(ValueError):
        validate_actions([{'kind': 'image', 'source': 'file', 'file': 'pic.png',
                           'width': 100, 'height': 100, 'asset': '../evil.png'}])
    with pytest.raises(ValueError):
        validate_actions([{'kind': 'image', 'source': 'file', 'file': 'pic.png',
                           'width': 100, 'height': 100, 'sha256': 'xyz'}])


def test_schema_requires_source_when_registered():
    schema = build_draw_schema(allow_paints=True)
    variants = schema['properties']['actions']['items']['anyOf']
    image_variant = [v for v in variants
                     if v['properties']['kind']['enum'] == ['image']]
    assert len(image_variant) == 1
    required = image_variant[0]['required']
    assert 'source' in required
    for name in ('x', 'y', 'width', 'height'):
        assert name in required


def test_schema_hides_image_without_paints():
    schema = build_draw_schema(allow_paints=False)
    variants = schema['properties']['actions']['items']['anyOf']
    kinds = [v['properties']['kind']['enum'][0] for v in variants]
    assert 'image' not in kinds


# ------------------------------------------------------------------- moss --
def test_moss_missing_is_graceful_unavailable(monkeypatch):
    # Force the engine binary to be absent: resolution must fail with
    # MossUnavailableError, never an import traceback.
    monkeypatch.setenv('MOSS_PAINT_SERVER_BIN', '/nonexistent/moss-server')
    action = validate_actions([{'kind': 'image', 'source': 'moss',
                                'prompt': 'a red apple',
                                'width': 100, 'height': 100}])[0]
    with pytest.raises(MossUnavailableError):
        resolve_image_action(action)


def test_moss_stub_generates_and_embeds():
    png = make_png()
    client = FakeMoss(png)
    action = validate_actions([{'kind': 'image', 'source': 'moss',
                                'prompt': 'a red apple',
                                'width': 500, 'height': 400}])[0]
    resolved = resolve_image_action(action, moss_client=client)
    assert resolved['png_b64'] == base64.b64encode(png).decode()
    assert resolved['source'] == 'moss'
    assert client.calls[0][0] == 'a red apple'
    # generation size stays on the 16-pixel grid, 256..704 per side
    assert all(256 <= v <= 704 and v % 16 == 0 for v in client.calls[0][1:3])
    assert client.calls[0][3] == {}
    assert 'data:image/png;base64,' in render([resolved], validate=False)


def test_moss_reference_img2img_passes_init_image(tmp_path):
    png = make_png()
    ref = tmp_path / 'ref.png'
    ref.write_bytes(make_png(color=(0, 255, 0)))
    client = FakeMoss(png)
    action = validate_actions([{
        'kind': 'image', 'source': 'moss', 'prompt': 'a red apple',
        'reference': 'ref.png', 'strength': 0.35, 'resize': 'fit',
        'width': 500, 'height': 400}])[0]
    assert action['reference'] == 'ref.png' and action['strength'] == 0.35
    resolved = resolve_image_action(action, moss_client=client,
                                    project_dir=tmp_path)
    assert resolved['png_b64'] == base64.b64encode(png).decode()
    prompt, width, height, kwargs = client.calls[0]
    assert prompt == 'a red apple'
    assert kwargs == {'init_image': str(ref.resolve()),
                      'strength': 0.35, 'resize': 'fit'}


def test_moss_reference_with_mask_passes_both(tmp_path):
    client = FakeMoss(make_png())
    (tmp_path / 'ref.jpg').write_bytes(make_jpeg())
    (tmp_path / 'mask.png').write_bytes(make_png())
    action = validate_actions([{
        'kind': 'image', 'source': 'moss', 'prompt': 'a red apple',
        'reference': 'ref.jpg', 'mask': 'mask.png',
        'width': 500, 'height': 400}])[0]
    resolve_image_action(action, moss_client=client, project_dir=tmp_path)
    kwargs = client.calls[0][3]
    assert kwargs['init_image'] == str((tmp_path / 'ref.jpg').resolve())
    assert kwargs['mask'] == str((tmp_path / 'mask.png').resolve())


def test_moss_edit_mode_passes_reference(tmp_path):
    png = make_png()
    ref = tmp_path / 'ref.png'
    ref.write_bytes(make_png(color=(0, 255, 0)))
    client = FakeMoss(png)
    action = validate_actions([{
        'kind': 'image', 'source': 'moss', 'mode': 'edit',
        'prompt': 'Change only the background to a bright gym.',
        'reference': 'ref.png', 'width': 500, 'height': 400}])[0]
    assert action['mode'] == 'edit'
    resolved = resolve_image_action(action, moss_client=client,
                                    project_dir=tmp_path)
    assert resolved['png_b64'] == base64.b64encode(png).decode()
    _, width, height, kwargs = client.calls[0]
    assert kwargs == {'mode': 'edit', 'reference': str(ref.resolve())}
    # an edit runs at about 1 MP even though the placement is small
    assert max(width, height) == 1024
    assert width % 16 == 0 and height % 16 == 0


def test_moss_edit_requires_reference():
    with pytest.raises(ValueError, match="needs a 'reference'"):
        validate_actions([{'kind': 'image', 'source': 'moss', 'mode': 'edit',
                           'prompt': 'x', 'width': 100, 'height': 100}])


def test_moss_edit_rejects_img2img_options():
    for option in ({'strength': 0.5}, {'resize': 'fit'}, {'mask': 'mask.png'}):
        action = {'kind': 'image', 'source': 'moss', 'mode': 'edit',
                  'prompt': 'x', 'reference': 'ref.png',
                  'width': 100, 'height': 100, **option}
        with pytest.raises(ValueError, match='edit mode'):
            validate_actions([action])


class NoEditMoss(FakeMoss):
    edit_ready = False


def test_moss_edit_needs_lora(tmp_path):
    client = NoEditMoss(make_png())
    (tmp_path / 'ref.png').write_bytes(make_png())
    action = validate_actions([{
        'kind': 'image', 'source': 'moss', 'mode': 'edit',
        'prompt': 'Change only the background.', 'reference': 'ref.png',
        'width': 100, 'height': 100}])[0]
    with pytest.raises(MossUnavailableError, match='Edit LoRA'):
        resolve_image_action(action, moss_client=client,
                             project_dir=tmp_path)


def test_moss_reference_outside_project_rejected(tmp_path):
    outside = tmp_path.parent / 'outside.png'
    outside.write_bytes(make_png())
    client = FakeMoss(make_png())
    action = validate_actions([{
        'kind': 'image', 'source': 'moss', 'prompt': 'a red apple',
        'reference': '../outside.png', 'width': 500, 'height': 400}])[0]
    with pytest.raises(ImageSourceError):
        resolve_image_action(action, moss_client=client, project_dir=tmp_path)


def test_mask_without_reference_rejected():
    with pytest.raises(ValueError):
        validate_actions([{'kind': 'image', 'source': 'moss', 'prompt': 'x',
                           'mask': 'mask.png', 'width': 100, 'height': 100}])


def test_bad_strength_rejected():
    for value in (-0.1, 1.1, 'close', True):
        with pytest.raises(ValueError):
            validate_actions([{'kind': 'image', 'source': 'moss', 'prompt': 'x',
                               'reference': 'ref.png', 'strength': value,
                               'width': 100, 'height': 100}])


def test_moss_unavailable_client_is_graceful():
    client = FakeMoss(make_png(), available=False)
    action = validate_actions([{'kind': 'image', 'source': 'moss',
                                'prompt': 'a red apple',
                                'width': 100, 'height': 100}])[0]
    with pytest.raises(MossUnavailableError):
        resolve_image_action(action, moss_client=client)


def test_moss_generation_failure_is_imagesourceerror():
    action = validate_actions([{'kind': 'image', 'source': 'moss',
                                'prompt': 'a red apple',
                                'width': 100, 'height': 100}])[0]
    with pytest.raises(ImageSourceError):
        resolve_image_action(action, moss_client=FailingMoss(make_png()))


def test_resolve_does_not_mutate_input():
    png = make_png()
    action = validate_actions([{'kind': 'image', 'source': 'moss',
                                'prompt': 'a red apple',
                                'width': 100, 'height': 100}])[0]
    resolve_image_action(action, moss_client=FakeMoss(png))
    assert 'png_b64' not in action


# ------------------------------------------------------------------- file --
def test_file_import_png_copies_by_hash(tmp_path):
    data = make_png()
    (tmp_path / 'pic.png').write_bytes(data)
    action = validate_actions([{'kind': 'image', 'source': 'file', 'file': 'pic.png',
                                'x': 10, 'y': 20, 'width': 100, 'height': 80}])[0]
    resolved = resolve_image_action(action, project_dir=tmp_path)
    digest = hashlib.sha256(data).hexdigest()
    assert resolved['sha256'] == digest
    assert resolved['asset'] == f'assets/{digest}.png'
    assert (tmp_path / 'assets' / f'{digest}.png').read_bytes() == data
    assert resolved['png_b64'] == base64.b64encode(data).decode()
    assert 'data:image/png;base64,' in render([resolved], validate=False)


def test_file_import_jpeg_converts_to_png(tmp_path):
    data = make_jpeg()
    (tmp_path / 'photo.jpg').write_bytes(data)
    action = validate_actions([{'kind': 'image', 'source': 'file', 'file': 'photo.jpg',
                                'width': 100, 'height': 80}])[0]
    resolved = resolve_image_action(action, project_dir=tmp_path)
    assert resolved['asset'].endswith('.jpg')
    assert resolved['png_b64'] != base64.b64encode(data).decode()
    assert base64.b64decode(resolved['png_b64']).startswith(b'\x89PNG')
    # render_png pastes the picture: a blue pixel lands inside the placement
    from PIL import Image
    pixels = Image.open(io.BytesIO(render_png([resolved], validate=False)))
    assert pixels.getpixel((10, 10))[2] > 200


def test_file_import_uses_magic_not_extension(tmp_path):
    (tmp_path / 'pic.jpg').write_bytes(make_png())
    action = validate_actions([{'kind': 'image', 'source': 'file', 'file': 'pic.jpg',
                                'width': 100, 'height': 80}])[0]
    resolved = resolve_image_action(action, project_dir=tmp_path)
    assert resolved['asset'].endswith('.png')


def test_file_import_rejects_traversal(tmp_path):
    project = tmp_path / 'proj'
    project.mkdir()
    (tmp_path / 'secret.png').write_bytes(make_png())
    action = validate_actions([{'kind': 'image', 'source': 'file',
                                'file': '../secret.png',
                                'width': 100, 'height': 80}])[0]
    with pytest.raises(ImageSourceError):
        resolve_image_action(action, project_dir=project)


def test_file_import_rejects_absolute_outside(tmp_path):
    outside = tmp_path / 'outside.png'
    outside.write_bytes(make_png())
    project = tmp_path / 'proj'
    project.mkdir()
    action = validate_actions([{'kind': 'image', 'source': 'file',
                                'file': str(outside),
                                'width': 100, 'height': 80}])[0]
    with pytest.raises(ImageSourceError):
        resolve_image_action(action, project_dir=project)


def test_file_import_missing_and_bad_type(tmp_path):
    missing = validate_actions([{'kind': 'image', 'source': 'file', 'file': 'nope.png',
                                 'width': 100, 'height': 80}])[0]
    with pytest.raises(ImageSourceError):
        resolve_image_action(missing, project_dir=tmp_path)
    (tmp_path / 'notes.txt').write_text('hello', encoding='utf-8')
    bad = validate_actions([{'kind': 'image', 'source': 'file', 'file': 'notes.txt',
                             'width': 100, 'height': 80}])[0]
    with pytest.raises(ImageSourceError):
        resolve_image_action(bad, project_dir=tmp_path)


def test_file_import_oversize(tmp_path):
    (tmp_path / 'big.png').write_bytes(make_png())
    action = validate_actions([{'kind': 'image', 'source': 'file', 'file': 'big.png',
                                'width': 100, 'height': 80}])[0]
    with pytest.raises(ImageSourceError):
        resolve_image_action(action, project_dir=tmp_path, max_file_bytes=10)


def test_detect_image_format():
    assert detect_image_format(make_png()) == 'PNG'
    assert detect_image_format(make_jpeg()) == 'JPEG'
    assert detect_image_format(b'RIFF\x10\x00\x00\x00WEBPxxxx') == 'WEBP'
    assert detect_image_format(b'hello world!') is None
    assert detect_image_format(b'') is None


# ------------------------------------------------------- v3 render/studio --
def test_raster_layer_image_pastes_into_composite():
    png = make_png(color=(0, 255, 0))
    action = validate_actions([{'kind': 'image', 'source': 'moss',
                                'prompt': 'green', 'layer': 'raster',
                                'x': 100, 'y': 100, 'width': 50, 'height': 40,
                                'png_b64': base64.b64encode(png).decode()}])[0]
    svg = render([action], validate=False)
    assert 'data:image/png;base64,' in svg
    from PIL import Image
    pixels = Image.open(io.BytesIO(render_png([action], validate=False)))
    assert pixels.getpixel((110, 110))[1] > 200


def test_studio_merge_accepts_image_on_matching_layer():
    plan = studio_mod.plan_painting('test')
    region_map = {r.name: r for r in plan.regions}
    image = validate_actions([{'kind': 'image', 'source': 'file', 'file': 'pic.png',
                               'layer': 'shapes', 'x': 200, 'y': 100,
                               'width': 100, 'height': 80}])[0]
    merged, rejections, attribution = studio_mod.merge_worker_ops(
        {'shapes': [image]}, region_map=region_map)
    assert len(merged) == 1
    assert merged[0]['kind'] == 'image'
    assert not [r for r in rejections if r['reason'] != 'clamped']


def test_studio_merge_rejects_image_on_wrong_layer():
    plan = studio_mod.plan_painting('test')
    region_map = {r.name: r for r in plan.regions}
    image = validate_actions([{'kind': 'image', 'source': 'file', 'file': 'pic.png',
                               'layer': 'shapes', 'x': 200, 'y': 100,
                               'width': 100, 'height': 80}])[0]
    _, rejections, _ = studio_mod.merge_worker_ops(
        {'brush': [image]}, region_map=region_map)
    assert rejections and rejections[0]['reason'] == 'layer_mismatch'


# --------------------------------------------------------------------- CLI --
def test_cli_file_import_end_to_end(tmp_path, capsys):
    data = make_png()
    (tmp_path / 'pic.png').write_bytes(data)
    out = tmp_path / 'action.json'
    assert main(['image', '--source', 'file', '--file', 'pic.png',
                 '--x', '10', '--y', '20', '--width', '100', '--height', '80',
                 '--project-dir', str(tmp_path), '-o', str(out)]) == 0
    payload = json.loads(out.read_text(encoding='utf-8'))
    action = payload['actions'][0]
    assert action['kind'] == 'image' and action['source'] == 'file'
    assert action['asset'] == f"assets/{hashlib.sha256(data).hexdigest()}.png"
    assert action['png_b64'] == base64.b64encode(data).decode()
    assert 'data:image/png;base64,' in render(payload['actions'])


def test_cli_moss_missing_exits_2(monkeypatch, capsys):
    monkeypatch.setenv('MOSS_PAINT_SERVER_BIN', '/nonexistent/moss-server')
    with pytest.raises(SystemExit) as error:
        main(['image', '--source', 'moss', '--prompt', 'a red apple'])
    assert error.value.code == 2
    assert 'Moss' in capsys.readouterr().err


def test_cli_bad_file_exits_2(tmp_path, capsys):
    with pytest.raises(SystemExit) as error:
        main(['image', '--source', 'file', '--file', 'nope.png',
              '--project-dir', str(tmp_path)])
    assert error.value.code == 2
    assert capsys.readouterr().err.startswith('canvas: ')


def test_cli_moss_without_prompt_exits_2(capsys):
    with pytest.raises(SystemExit) as error:
        main(['image', '--source', 'moss'])
    assert error.value.code == 2


def test_cli_img2img_options_need_moss_reference(tmp_path, capsys):
    with pytest.raises(SystemExit) as error:
        main(['image', '--source', 'file', '--file', 'pic.png',
              '--reference', 'ref.png', '--project-dir', str(tmp_path)])
    assert error.value.code == 2
    assert "source 'moss'" in capsys.readouterr().err
    with pytest.raises(SystemExit) as error:
        main(['image', '--source', 'moss', '--prompt', 'x', '--strength', '0.5'])
    assert error.value.code == 2
    assert 'need --reference' in capsys.readouterr().err


def test_cli_edit_needs_reference(tmp_path, capsys):
    with pytest.raises(SystemExit) as error:
        main(['image', '--source', 'moss', '--prompt', 'x', '--mode', 'edit',
              '--project-dir', str(tmp_path)])
    assert error.value.code == 2
    assert 'needs --reference' in capsys.readouterr().err
    with pytest.raises(SystemExit) as error:
        main(['image', '--source', 'file', '--file', 'pic.png', '--mode', 'edit',
              '--project-dir', str(tmp_path)])
    assert error.value.code == 2
    assert "source 'moss'" in capsys.readouterr().err


def test_resolve_moss_rejects_bad_strength_and_resize(tmp_path):
    client = FakeMoss(make_png())
    (tmp_path / 'ref.png').write_bytes(make_png())
    for strength, resize, message in ((-0.1, None, 'strength'),
                                      (1.5, None, 'strength'),
                                      (0.5, 'zoom', 'resize')):
        action = {'kind': 'image', 'source': 'moss', 'prompt': 'x',
                  'reference': 'ref.png', 'strength': strength,
                  'width': 100, 'height': 100}
        if resize is not None:
            action['resize'] = resize
        with pytest.raises(ImageSourceError, match=message):
            resolve_image_action(action, moss_client=client,
                                 project_dir=tmp_path)
