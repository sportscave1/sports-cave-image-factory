"""Lossless JSON blocks for matching public links in job results and checkpoints."""
from base64 import b64decode, b64encode
import json
import zlib

PAGE_SIZE = 250
# Bound decoding, including escaping of the two public URLs, href and anchor.
MAX_BLOCK = PAGE_SIZE * 48_000


def pack(record):
    links = record.get('links', [])
    if len(links) <= PAGE_SIZE:
        return record
    blocks = []
    for offset in range(0, len(links), PAGE_SIZE):
        raw = json.dumps(links[offset:offset + PAGE_SIZE], ensure_ascii=False,
                         separators=(',', ':')).encode('utf-8')
        if len(raw) > MAX_BLOCK:
            raise ValueError('Invalid link evidence block size')
        blocks.append(b64encode(zlib.compress(raw, level=1)).decode('ascii'))
    return {**record, 'links': [], 'link_count': len(links), 'link_blocks_v1': blocks}


def count(record):
    return record['link_count'] if 'link_blocks_v1' in record else len(record['links'])


def page(record, index):
    start = index * PAGE_SIZE
    if 'link_blocks_v1' not in record:
        return record['links'][start:start + PAGE_SIZE]
    data = b64decode(record['link_blocks_v1'][index], validate=True)
    decoder = zlib.decompressobj()
    raw = decoder.decompress(data, MAX_BLOCK + 1)
    if not decoder.eof or decoder.unused_data or len(raw) > MAX_BLOCK:
        raise ValueError('Incomplete link evidence block')
    rows = json.loads(raw)
    if not isinstance(rows, list) or len(rows) != min(PAGE_SIZE, count(record) - start):
        raise ValueError('Incorrect link evidence count')
    return rows


def expand(record):
    if 'link_blocks_v1' not in record:
        return record
    output = dict(record)
    blocks = output.pop('link_blocks_v1')
    output['links'] = [row for i in range(len(blocks)) for row in page(record, i)]
    if len(output['links']) != output.pop('link_count'):
        raise ValueError('Incomplete link evidence')
    return output
