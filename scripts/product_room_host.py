"""Companion only. No network, generation calls or path discovery."""
import hashlib
import json
import os
import re
import shutil
import struct
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps


def digest(path, dropbox=False):
    with path.open('rb') as stream:
        if not dropbox:
            return hashlib.file_digest(stream, 'sha256').hexdigest()
        result = hashlib.sha256()
        for block in iter(lambda: stream.read(4 * 1024**2), b''):
            result.update(hashlib.sha256(block).digest())
        return result.hexdigest()


@contextmanager
def processor(folder):
    # Same exclusive processor fence as the Product Uploads PSD renderer.
    folder.mkdir(parents=True, exist_ok=True)
    lock = folder/'processor.lock'
    owner = uuid4().hex
    with lock.open('x') as f:
        json.dump(dict(owner=owner, pid=os.getpid(), created_at=time.time()), f)
    try:
        yield
    finally:
        if json.loads(lock.read_text()).get('owner') == owner:
            lock.unlink()


def place(source, plate, output, render):
    import mockup_corners
    import numpy as np
    with source.open('rb') as stream:
        header = stream.read(26)
    if header[:6] != b'8BPS\x00\x01' or header[22:] != b'\0\x08\0\x03':
        raise ValueError('Expected approved RGB8 PSD')
    h, w = struct.unpack('>II', header[14:22])
    with Image.open(plate) as room:
        if (room.format != 'PNG' or room.mode != 'RGB' or room.is_animated or
                not 1024 <= room.width == room.height <= 4096):
            raise ValueError('Review room format')
        gray = np.asarray(room.convert('L'))
        points = mockup_corners.detect(gray, w/h)
        if points is None:
            if __package__:
                from .empty_frame_geometry import thin_frame
            else:
                from empty_frame_geometry import thin_frame
            points = thin_frame(gray, w/h, mockup_corners)
        if points is None and hasattr(mockup_corners, 'recover_ad_glass'):
            points = mockup_corners.recover_ad_glass(gray, w/h)
        if points is None or not mockup_corners.geometry(points, gray.shape, w/h):
            raise ValueError('Review glass geometry')
        # Require a dark opening, allowing minor glaze highlights.
        import cv2
        mask = np.zeros_like(gray)
        cv2.fillConvexPoly(mask, points.astype('int32'), 1)
        if np.percentile(gray[mask == 1], 80) > 45:
            raise ValueError('Review empty black opening')
    with processor(Path.home()/'Documents'/'SportsCavePrintJobs'):
        render(source, plate, output, points)


def process(ticket, base, render, *, placement=place):
    if (not re.fullmatch('[a-f0-9]{32}', ticket['nonce']) or type(ticket['index']) is not int
            or not 0 <= ticket['index'] < 3
            or ticket['role'] != ('man-cave', 'office', 'living-room')[ticket['index']]
            or not re.fullmatch(r'[^/\\:]+\.webp', ticket['filename'])):
        raise ValueError('Invalid slot')
    root = base / ticket['nonce']
    root.mkdir(parents=True, exist_ok=True)
    request = root/'request.json'
    if not request.exists():
        with request.open('x', encoding='utf8') as f:
            json.dump(ticket, f, indent=2)
    if json.loads(request.read_text(encoding='utf8')) != ticket:
        raise ValueError('Changed ticket')
    approval = root/'approval.json'
    if not approval.exists():
        return None
    approved = json.loads(approval.read_text(encoding='utf8'))
    if (approved.get('ticket') != ticket or not all(approved.get(k) is True for k in
            ('authorized', 'content_permitted', 'use_permitted', 'empty_black_frame',
             'scene_angle_and_standard_export_verified', 'processor_idle'))):
        return None
    plate = root/'empty.png'
    if digest(plate) != approved['plate']:
        return None
    work = root/'placement'
    result = work/'result.json'
    output = work/ticket['filename']
    if not result.exists():
        if work.exists() or digest(root/'source.psd', True) != ticket['psd']['content_hash']:
            return None
        if placement is place and (Path.home()/'Documents'/'SportsCavePrintJobs'/'processor.lock').exists():
            return None
        work.mkdir()  # exclusive intent, never redispatch after an uncertain Photoshop call
        source = work/'input.psd'
        room = work/'plate.png'
        shutil.copyfile(root/'source.psd', source)
        shutil.copyfile(plate, room)
        if digest(source, True) != ticket['psd']['content_hash'] or digest(room) != approved['plate']:
            raise ValueError('Inputs changed')
        native = work/'placed.jpg'
        placement(source, room, native, render)
        with Image.open(native) as im:
            rgb = ImageOps.exif_transpose(im).convert('RGB')
            rgb.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
            rgb.save(output, format='WEBP', lossless=True, method=1)
            with Image.open(output) as check:
                if (check.format != 'WEBP' or check.size != (1024, 1024)
                        or check.convert('RGB').tobytes() != rgb.tobytes()):
                    raise ValueError('WebP check failed')
        result.write_text(json.dumps(dict(ticket=ticket, plate=approved['plate'],
                               content_hash=digest(output, True)), indent=2), encoding='utf8')
    receipt = json.loads(result.read_text(encoding='utf8'))
    qa = root/'qa.json'
    if (receipt != dict(ticket=ticket, plate=approved['plate'], content_hash=digest(output, True))
            or not qa.exists() or json.loads(qa.read_text(encoding='utf8')) != dict(receipt, qa=True)):
        return None
    return dict(receipt, qa=True)
