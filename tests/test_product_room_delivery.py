"""Exercise Windows sync paths where a UUID scratch filename exceeds MAX_PATH."""
import json
import os
from pathlib import Path

import pytest

from scripts.product_room_host import digest
from scripts.review_product_room import deliver


@pytest.mark.skipif(os.name != 'nt', reason='Windows extended-length path contract')
def test_deep_room_delivery_is_exclusive_and_idempotent(tmp_path):
    root = tmp_path/'job'
    work = root/'placement'
    work.mkdir(parents=True)
    sync = tmp_path/'sync'
    padding = 'x' * max(1, 235 - len(str(sync)) - len('/WEBP/'))
    target = sync/padding/'WEBP'
    target.mkdir(parents=True)
    assert len(str(target/('.room-'+'0'*32+'.tmp'))) >= 260
    ticket = dict(folder='/'+padding+'/WEBP', filename='living-room.webp')
    output = work/ticket['filename']
    output.write_bytes(b'synthetic verified output')
    approval = dict(ticket=ticket, plate='synthetic')
    (root/'approval.json').write_text(json.dumps(approval))
    (work/'result.json').write_text(json.dumps(dict(approval, content_hash=digest(output, True))))
    deliver(root, ticket, sync)
    deliver(root, ticket, sync)
    final = Path('\\\\?\\' + str(target.resolve()/ticket['filename']))
    assert final.read_bytes() == output.read_bytes()
    final.write_bytes(b'preserve existing')
    with pytest.raises(ValueError, match='differs'):
        deliver(root, ticket, sync)
    assert final.read_bytes() == b'preserve existing'
