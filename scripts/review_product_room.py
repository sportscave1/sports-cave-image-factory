"""Explicit operator review for one local Companion ticket, with no provider credentials."""
import argparse
import json
import os
import shutil
from pathlib import Path, PurePosixPath
from uuid import uuid4

if __package__:
    from .product_room_host import digest
else:
    from product_room_host import digest


def record(path, value):
    if path.exists() and json.loads(path.read_text(encoding='utf8')) == value:
        return
    with path.open('x', encoding='utf8') as f:
        json.dump(value, f, indent=2)


def deliver(root, ticket, sync):
    """Only the verified file, into the existing synced WEBP folder. Never replace."""
    result = root/'placement'
    receipt = json.loads((result/'result.json').read_text(encoding='utf8'))
    approval = json.loads((root/'approval.json').read_text(encoding='utf8'))
    if (receipt['ticket'] != ticket or approval['ticket'] != ticket
            or receipt['plate'] != approval['plate']):
        raise ValueError('Wrong room receipt')
    folder = PurePosixPath(ticket['folder'])
    name = ticket['filename']
    if (folder.anchor != '/' or '..' in folder.parts or folder.name != 'WEBP'
            or Path(name).name != name or ':' in name or not name.endswith('.webp')):
        raise ValueError('Unexpected room path')
    sync = sync.resolve(strict=True)
    target = sync.joinpath(*folder.parts[1:])
    if target.resolve(strict=True) != target or not target.is_relative_to(sync):
        raise ValueError('Unverified sync location')
    # Use the verified absolute path for both sides of the atomic rename.
    # A synced folder can fit MAX_PATH while its temporary or final filename does not.
    if os.name == 'nt' and not str(target).startswith('\\\\?\\'):
        path = str(target)
        target = Path('\\\\?\\UNC\\' + path[2:] if path.startswith('\\\\') else '\\\\?\\' + path)
    original = result/name
    expected = receipt['content_hash']
    if digest(original, True) != expected:
        raise ValueError('Changed WebP')
    final = target/name
    if not final.exists():
        tmp = target/('.room-'+uuid4().hex+'.tmp')
        with original.open('rb') as src, tmp.open('xb') as dst:
            shutil.copyfileobj(src, dst)
        if digest(tmp, True) != expected:
            raise ValueError('Incomplete local transfer')
        # Windows rename fails if the destination appeared during the copy.
        if os.name == 'nt':
            tmp.rename(final)
        else:
            os.link(tmp, final)
            tmp.unlink()
    if final.is_symlink() or digest(final, True) != expected:
        raise ValueError('Existing file differs. Review without overwriting.')
    record(root/'qa.json', dict(receipt, qa=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('request', type=Path)
    parser.add_argument('--sync-root', type=Path, help='After visual QA only, the local Dropbox sync root')
    args = parser.parse_args()
    root = args.request.resolve().parent
    ticket = json.loads((root/'request.json').read_text(encoding='utf8'))
    if ticket['nonce'] != root.name:
        raise ValueError('Wrong request folder')
    print(json.dumps(ticket, indent=2, ensure_ascii=False))
    if args.sync_root:
        print('Review', root/'placement'/ticket['filename'])
        if input('Exact artwork, perspective, glazing, scene, dimensions and destination verified? Type DELIVER ') == 'DELIVER':
            deliver(root, ticket, args.sync_root)
        return
    if digest(root/'source.psd', True) != ticket['psd']['content_hash']:
        raise ValueError('PSD differs from the selected revision')
    checks = {
        'authorized': 'Verified rights to this exact PSD and plate for this job?',
        'content_permitted': 'Content independently permitted after reviewing the failure?',
        'use_permitted': 'This specific use independently permitted?',
        'empty_black_frame': 'Black empty opening with no artwork, likeness, logo or product text?',
        'scene_angle_and_standard_export_verified': 'Exact scene and camera, standard 1024 square export?',
        'processor_idle': 'Photoshop processor idle and job still current?',
    }
    approval = dict(ticket=ticket, plate=digest(root/'empty.png'))
    for key, question in checks.items():
        if input(question+' Type YES ') != 'YES':
            return
        approval[key] = True
    record(root/'approval.json', approval)


if __name__ == '__main__':
    main()
