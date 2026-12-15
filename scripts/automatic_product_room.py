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


def verify_placement(master, plate, jpg, points):
    """Check the placed print against the PSD's saved visible composite."""
    import cv2
    import numpy as np
    with Image.open(master) as im:
        reference = np.asarray(im.convert('L'))
    with Image.open(jpg) as im:
        result = np.asarray(im.convert('L'))
    with Image.open(plate) as im:
        blank = np.asarray(im.convert('L'))
    h, w = reference.shape
    transform = cv2.getPerspectiveTransform(np.float32([[0,0],[w-1,0],[w-1,h-1],[0,h-1]]), np.float32(points))
    expected = cv2.warpPerspective(reference, transform, (blank.shape[1], blank.shape[0]))
    mask = (expected.astype('int16') - blank > 65)
    if mask.sum() > 300 and np.mean(result[mask].astype('int16') - blank[mask] > 25) < .45:
        raise ValueError('Missing visible artwork inside frame')


def approval_mode(config, ticket):
    """The paired upload worker binds a server ticket to its active job and chat.
    Queue approval applies only to that workflow, never to arbitrary sync files.
    """
    job = ticket.get('job')
    if job and job in config.get('excluded_upload_jobs', []):
        return None
    psd = ticket['psd']
    if psd['content_hash'] in config.get('sources', []):
        return 'owner-approved-source'
    if config.get('approve_queued_product_mockups') is not True:
        return None
    if not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', job or ''):
        return None
    if not all(re.fullmatch('[a-f0-9]{64}', value or '') for value in
               (ticket.get('package'), ticket.get('stage'), psd.get('content_hash'))):
        return None
    if not (re.fullmatch(r'id:[A-Za-z0-9_-]+', psd.get('id') or '')
            and re.fullmatch('[a-f0-9]+', psd.get('rev') or '')
            and ticket.get('failure') in ('refusal', 'fault', 'plate_only')
            and (ticket['index'] or ticket['failure'] != 'plate_only')
            and (ticket.get('scene') or {}).get('Selected room')
            and ticket['scene'].get('Selected camera angle')):
        return None
    return 'owner-approved-product-queue'


def run(plan, base, render):
    ticket = plan['ticket']
    nonce, name, i = ticket['nonce'], ticket['filename'], ticket['index']
    if (not re.fullmatch('[a-f0-9]{32}', nonce) or type(i) is not int or i not in range(3)
            or ticket['role'] != ('man-cave', 'office', 'living-room')[i]
            or not re.fullmatch(r'[^/\\:]+\.webp', name) or not plan['path'].lower().endswith('.psd')):
        raise ValueError('Unexpected slot')
    config = json.loads((base/'authorized.json').read_text(encoding='utf8'))
    mode = approval_mode(config, ticket)
    if not mode:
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
    record(root/'approval.json', dict(ticket=ticket,plate=fingerprint,mode=mode))
    if not result.exists():
        if (Path.home()/'Documents/SportsCavePrintJobs/processor.lock').exists():
            return dict(state='busy')
        jpg = work/'placed.jpg'
        def dispatch(psd, room, output, corners):
            # Only reserve a Photoshop call after the pane is validated.
            work.mkdir()
            # Match the saved PSD composite used by Product Uploads. Photoshop
            # may recompose third-party PSD layers differently when placing.
            composite = work/'composite.png'
            with Image.open(psd) as original:
                if original.format != 'PSD' or original.mode not in ('RGB','RGBA'):
                    raise ValueError('Review saved PSD composite')
                original.save(composite,'PNG',compress_level=1)
                with Image.open(composite) as decoded:
                    if decoded.tobytes() != original.tobytes():
                        raise ValueError('Composite decode failed')
            render(composite, room, output, corners)
            verify_placement(psd, room, output, corners)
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
