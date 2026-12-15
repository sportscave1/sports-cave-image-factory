"""Local-only placement of a blank room for a source approved by its owner."""
import base64
import json
import re
import shutil
import struct
from io import BytesIO
from pathlib import Path, PurePosixPath

from PIL import Image, ImageOps

if __package__:
    from .product_room_host import digest, place
    from .review_product_room import deliver, record
else:
    from product_room_host import digest, place
    from review_product_room import deliver, record


def scoped(sync, name, prefix):
    path = PurePosixPath(name)
    if (not name.startswith(prefix) or '..' in path.parts or '\\' in name or ':' in name
            or any(part.endswith((' ', '.')) for part in path.parts[1:])):
        raise ValueError('Unexpected sync path')
    item = sync.joinpath(*path.parts[1:])
    if item.resolve(strict=True) != item or not item.is_relative_to(sync):
        raise ValueError('Unverified sync path')
    return item


def run(plan, base, render):
    ticket = plan['ticket']
    nonce, name, i = ticket['nonce'], ticket['filename'], ticket['index']
    if (not re.fullmatch('[a-f0-9]{32}', nonce) or type(i) is not int or i not in range(3)
            or ticket['role'] != ('man-cave', 'office', 'living-room')[i]
            or not re.fullmatch(r'[^/\\:]+\.webp', name) or not plan['path'].lower().endswith('.psd')):
        raise ValueError('Unexpected slot')
    config = json.loads((base/'authorized.json').read_text(encoding='utf8'))
    if ticket['psd']['content_hash'] not in config['sources']:
        return dict(state='permission')
    sync = Path(config['sync']).resolve(strict=True)
    source = scoped(sync, plan['path'], '/Sportscave Team Folder/')
    folder = scoped(sync, ticket['folder'], '/Sportscave Team Folder/04_OUTPUT/product-images/')
    if folder.name != 'WEBP':
        raise ValueError('Unexpected destination')
    root = base/nonce
    root.mkdir(exist_ok=True)
    record(root/'request.json', ticket)
    work = root/'placement'
    result = work/'result.json'
    if (folder/name).exists() and not result.exists():
        raise ValueError('Occupied destination')
    if plan.get('receipt_only'):
        if not result.exists() or not (root/'qa.json').exists():
            return dict(state='review')
        deliver(root,ticket,sync)
        return dict(state='saved',receipt=dict(json.loads((root/'qa.json').read_text()),empty_frame=True))
    master = root/'source.psd'
    if not master.exists():
        if digest(source, True) != ticket['psd']['content_hash']:
            raise ValueError('Changed source')
        with master.open('xb') as dst, source.open('rb') as src:
            shutil.copyfileobj(src, dst, 4*1024**2)
    if digest(master, True) != ticket['psd']['content_hash']:
        raise ValueError('Wrong PSD revision')
    with master.open('rb') as f:
        header = f.read(26)
    if header[:6] != b'8BPS\x00\x01' or header[22:] != b'\0\x08\0\x03':
        raise ValueError('Unexpected PSD format')
    h,w = struct.unpack('>II', header[14:22])
    if not plan.get('bytes'):
        return dict(state='ready', width=w, height=h)
    plate = root/'empty.png'
    if not plate.exists():
        raw = base64.b64decode(plan['bytes'], validate=True)
        with Image.open(BytesIO(raw)) as im:
            if im.is_animated or not 1024 <= im.width == im.height <= 4096:
                raise ValueError('Review room size')
            with plate.open('xb') as dst:
                ImageOps.exif_transpose(im).convert('RGB').save(dst, 'PNG')
    fingerprint = digest(plate)
    record(root/'approval.json', dict(ticket=ticket,plate=fingerprint,mode='owner-approved-source'))
    if not result.exists():
        if (Path.home()/'Documents/SportsCavePrintJobs/processor.lock').exists():
            return dict(state='busy')
        jpg = work/'placed.jpg'
        def dispatch(*args):
            # Only reserve a Photoshop call after the pane is validated.
            work.mkdir()
            render(*args)
        place(master, plate, jpg, dispatch)
        with Image.open(jpg) as image:
            rgb = image.convert('RGB').resize((1024,1024),Image.Resampling.LANCZOS)
            rgb.save(work/name, 'WEBP', lossless=True, method=1)
        with Image.open(work/name) as check:
            if check.format != 'WEBP' or check.mode != 'RGB' or check.tobytes() != rgb.tobytes():
                raise ValueError('Invalid WebP')
        record(result,dict(ticket=ticket,plate=fingerprint,content_hash=digest(work/name,True)))
    deliver(root,ticket,sync)
    return dict(state='saved',receipt=dict(json.loads((root/'qa.json').read_text()),empty_frame=True))
