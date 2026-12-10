"""Attach the pinned original through the existing paired-desktop protocol."""
import base64
import hashlib
from io import BytesIO
from pathlib import PurePosixPath

from PIL import Image


def opening_reference(value):
    from ads_companion_transfer import content_hash
    from design_publish_ad import _download
    from product_upload_services import Dropbox

    saved = value['upload_reference']
    name, path = saved['filename'], saved['path']
    provider = Dropbox()
    if (PurePosixPath(name).name != name or '\\' in name or not name.endswith('.webp')
            or not path.endswith('/' + name)
            or not provider.api.path_is_within_root(path, provider.context['root_path'])):
        raise ValueError('The ad product reference is outside the exact upload folder.')
    current = provider.metadata_if_present(path)
    if not current or current.get('path_display') != path or any(
            current.get(field) != saved[pinned] for field, pinned in
            (('id', 'file_id'), ('rev', 'revision'), ('size', 'size_bytes'), ('content_hash', 'content_hash'))):
        raise ValueError('The original product reference changed after upload verification.')
    payload = _download(provider, current, 16 * 1024**2)
    if len(payload) != saved['size_bytes'] or content_hash(payload) != saved['content_hash']:
        raise ValueError('The original product reference bytes did not match their verified receipt.')
    with Image.open(BytesIO(payload)) as image:
        if image.format != 'WEBP' or image.width * image.height > 20_000_000 or getattr(image, 'n_frames', 1) != 1:
            raise ValueError('The ad requires one supported original black-frame WebP.')
        image.verify()
    # Keep the exact original bytes. No conversion, resizing or public image URL.
    return dict(name=name, type='image/webp', size=len(payload),
                sha256=hashlib.sha256(payload).hexdigest(), data=base64.b64encode(payload).decode('ascii'))
