"""Lossless draft correction under the signed owner RGB8 missing-profile policy."""
import hashlib
from pathlib import Path
import shutil
import struct

from PIL import Image
import auto_editions as ae
from auto_editions_cloud import MAX_OUTPUT_BYTES
from auto_editions_colour_policy import resolve
from auto_editions_colour_source import inspect_psd, profile_info

GROUP = 'owner-missing-profile-srgb-20261122'


def approved_profile(job, assets, folder):
    source = job['identity']['source']
    icc, policy = resolve(source)
    scope = policy.get('scope') or {}
    if (policy.get('group') != GROUP or scope.get('kind') != 'owner_default'
            or scope.get('workflow_id') != GROUP or policy.get('pixels_converted') is not False
            or profile_info(icc)['description'] != 'sRGB IEC61966-2.1'
            or policy['icc_sha256'] != hashlib.sha256(icc).hexdigest()):
        raise ValueError('The approved missing-profile workflow does not cover this source.')
    path = Path(folder) / 'source.psd'
    metadata, response = assets.output_response(source)
    try:
        if (ae.source_identity(source['product_gid'], metadata) != source
                or not 0 < metadata['size'] <= 2 * 1024**3):
            raise ValueError('Source revision or size changed.')
        with path.open('xb') as target:
            for chunk in response.iter_content(1024 * 1024):
                if target.tell() + len(chunk) > metadata['size']:
                    raise ValueError('Source size changed.')
                target.write(chunk)
    finally:
        response.close()
    if path.stat().st_size != metadata['size'] or ae.file_hash(path, dropbox=True) != source['content_hash']:
        raise ValueError('Source download did not match its revision.')
    psd = inspect_psd(path)
    if ((psd['state'], psd['mode'], psd['depth']) != ('untagged', 3, 8)
            or any(rid == 1039 for rid, _ in psd['blocks'])
            or [psd['width'], psd['height']] != job['manifest']['source_dimensions']):
        raise ValueError('Independent untagged RGB8 inspection required.')
    return icc, policy


def embed(path, destination, dimensions, icc):
    """Insert one ICC APP2 segment after JFIF. No decoding or re-encoding."""
    with Image.open(path) as image:
        if (image.format != 'JPEG' or image.mode != 'RGB' or list(image.size) != dimensions
                or image.info.get('icc_profile') or any(k == 'APP2' for k, _ in image.applist)):
            raise ValueError('Only a verified missing JPEG profile can be corrected.')
    payload = b'ICC_PROFILE\0\1\1' + icc
    if len(payload) > 65533 or path.stat().st_size + len(payload) + 4 > MAX_OUTPUT_BYTES:
        raise ValueError('Profile or corrected JPEG is too large.')
    with path.open('rb') as src, destination.open('xb') as dst:
        header = src.read(6)
        if header[:4] != b'\xff\xd8\xff\xe0':
            raise ValueError('Expected a JFIF export.')
        size = int.from_bytes(header[4:], 'big') - 2
        jfif = src.read(size)
        if len(jfif) != size or not jfif.startswith(b'JFIF\0'):
            raise ValueError('Invalid JFIF segment.')
        dst.write(header + jfif)
        dst.write(b'\xff\xe2' + struct.pack('>H', len(payload) + 2) + payload)
        shutil.copyfileobj(src, dst, 1024 * 1024)
    with Image.open(destination) as image:
        if image.info.get('icc_profile') != icc or list(image.size) != dimensions:
            raise ValueError('Could not verify the corrected JPEG.')


def correct(job, assets, result, path):
    icc, policy = approved_profile(job, assets, path.parent)
    destination = path.with_name('corrected.jpg')
    embed(path, destination, result['dimensions'], icc)
    output = assets.publish_colour_copy(job, destination)
    if (output['sha256'] != ae.file_hash(destination) or output['identity'] != result['output']['identity']
            or output['file_id'] == result['output']['file_id'] or output['archive_status'] != 'TEST'):
        raise ValueError('Verified independent draft archive required.')
    return dict(result, output=output, filename=Path(output['path']).name, sha256=output['sha256'],
                icc_sha256=policy['icc_sha256'], colour_profile=profile_info(icc)['description'],
                archive_repair=dict(previous={k: result.get(k) for k in
                    ('filename', 'sha256', 'output', 'icc_sha256', 'colour_profile')},
                    policy=policy['group'], approval_hash=policy['approval_hash'], pixels_converted=False))
