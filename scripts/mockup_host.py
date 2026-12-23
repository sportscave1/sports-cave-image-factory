"""On-demand native messaging host for Mockup Studio. No browser or Dropbox credentials."""
import base64
import hashlib
import json
from pathlib import Path
import re
import struct
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ORIGIN = 'chrome-extension://cakljpcnjfimphkifglkhhilafmkpnmc/'


def read():
    prefix = sys.stdin.buffer.read(4)
    if len(prefix) != 4:
        raise EOFError
    length, = struct.unpack('<I', prefix)
    if not 1 <= length <= 65536:
        raise ValueError('Bad input size')
    return json.loads(sys.stdin.buffer.read(length))


def send(**message):
    payload = json.dumps(message, separators=(',', ':')).encode('ascii')
    sys.stdout.buffer.write(struct.pack('<I', len(payload))+payload)
    sys.stdout.buffer.flush()


def download(item, path, limit):
    import requests
    parsed = urlsplit(item['url'])
    if (parsed.scheme != 'https' or parsed.username or parsed.password or parsed.port
            or not re.fullmatch(r'(?:[a-z0-9-]+\.)*dl\.dropbox(?:usercontent)?\.com', parsed.hostname or '')
            or not 0 < item['size'] <= limit):
        raise ValueError('Invalid transfer')
    digest = hashlib.sha256()
    with requests.get(item['url'], stream=True, timeout=(12, 90), allow_redirects=False) as response:
        if response.status_code != 200:
            raise ValueError('Download failed')
        with path.open('xb') as output:
            block = 4*1024*1024
            pending = bytearray()
            for chunk in response.iter_content(128*1024):
                if len(chunk)+output.tell() > item['size']:
                    raise ValueError('Wrong size')
                output.write(chunk)
                pending.extend(chunk)
                if len(pending) >= block:
                    digest.update(hashlib.sha256(pending[:block]).digest())
                    del pending[:block]
            if pending:
                digest.update(hashlib.sha256(pending).digest())
            if output.tell() != item['size'] or digest.hexdigest() != item['hash']:
                raise ValueError('File changed')


def render(psd, room, output, points):
    from photoshop_dispatch import run
    from PIL import Image, ImageChops
    job = dict(source=psd.as_posix(), room=room.as_posix(), output=output.as_posix(),
               corners=points.flatten().tolist())
    script = (HERE/'photoshop'/'mockup_studio.jsx').read_text(encoding='utf-8')
    if run('var StudioJob='+json.dumps(job)+';\n'+script) != 'aligned' or not output.is_file():
        raise ValueError('Placement failed')
    with Image.open(output) as result, Image.open(room) as original:
        if result.format != 'JPEG' or original.size != result.size:
            raise ValueError('Wrong format')
        box = tuple(int(v) for v in [*points.min(axis=0), *points.max(axis=0)])
        diff = ImageChops.difference(original.convert('RGB').crop(box), result.convert('RGB').crop(box))
        if max(pair[1] for pair in diff.getextrema()) < 18:
            raise ValueError('No visible change')


def process(plan, root):
    import mockup_corners as corners
    import numpy as np
    from PIL import Image
    if len(plan['rooms']) != 3 or plan['first'] not in (0, 1, 2):
        raise ValueError('No complete set')
    psd = root/'master.psd'
    download(plan['source'], psd, 2*1024**3)
    with psd.open('rb') as source:
        header = source.read(26)
    if header[:6] != b'8BPS\x00\x01':
        raise ValueError('Not a PSD')
    height, width = struct.unpack('>II', header[14:22])
    if (height > width) != plan['portrait'] or not height or not width:
        raise ValueError('Orientation mismatch')
    ratio = width/height
    single_ad = plan.get('ad_frame') is True and plan['first'] == 2 and plan['rooms'][:2] == [None, None]
    for index in range(plan['first'], 3):
        if read() != {'next': index}:
            return
        raw = root/f'room-{index}.bin'
        download(plan['rooms'][index], raw, 15*1024**2)
        with Image.open(raw) as im:
            if abs(im.width-im.height) > 1 or not 768 <= im.width <= 4096:
                raise ValueError('Wrong image size')
            suffix = {'JPEG': '.jpg', 'PNG': '.png', 'WEBP': '.webp'}[im.format]
            gray = np.asarray(im.convert('L'))
            if single_ad:
                import ad_frame
                points = ad_frame.locate(gray, ratio, corners)
            else:
                points = corners.detect(gray, ratio)
        room = raw.with_suffix(suffix)
        raw.rename(room)
        if single_ad and points is None and not plan['review']:
            send(type='error', reason='glass')
            return
        if points is None or plan['review']:
            send(type='review', slot=index)
            if read() != {'review': index}:
                return
            points = corners.adjust(room, ratio, index+1, points)
            if points is None:
                send(type='error', reason='glass')
                return
        output = root/f'finished-{index}.jpg'
        try:
            render(psd, room, output, points)
            if single_ad:
                ad_frame.verify_output(room, output, points)
        except Exception:
            send(type='error', reason='photoshop')
            return
        with output.open('rb') as result:
            while chunk := result.read(384*1024):
                send(type='chunk', slot=index, data=base64.b64encode(chunk).decode('ascii'))
        send(type='ready', slot=index)
    # Keep the native port alive until Edge has its last Dropbox receipt.
    read()


def main():
    if sys.argv[1:2] != [ORIGIN]:
        return
    sys.path[:0] = [str(HERE), str(HERE/'vendor')]
    try:
        plan = read()
        if set(plan) == {'product_room'}:
            from product_room_host import process as product_room
            receipt = product_room(plan['product_room'], HERE.parent/'ProductUploadRooms', render)
            send(type='product_room', receipt=receipt)
            return
        if plan == {'ping': True}:
            import mockup_corners, requests, PIL, tkinter
            from photoshop_dispatch import photoshop_registration
            photoshop_registration()
            send(type='ready', version=1)
            return
        with TemporaryDirectory(prefix='SportsCave-Studio-') as root:
            process(plan, Path(root))
    except (EOFError, BrokenPipeError):
        return
    except Exception:
        send(type='error', reason='source')


if __name__ == '__main__':
    main()
