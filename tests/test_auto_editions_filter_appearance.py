from copy import deepcopy
import json

import pytest
from PIL import Image

from auto_editions_preflight import checked_filter_layer, verify_filter_appearance, verify_resize
from auto_editions_role_evidence import REGISTRY


def stack():
    entry, = [e for e in json.loads(REGISTRY.read_text())['resolutions']
              if e['source']['product_gid'] == 'gid://shopify/Product/8181409382707']
    rows = [dict(deepcopy(e), path=[dict(name=e['name'])], visible=True)
            for e in (entry['native_filter_layer'], entry['filter_backing'])]
    rows.append(dict(layer_id=214, visible=True, path=[dict(name='Generative Fill')]))
    return entry, dict(layers=rows)


def test_reviewed_filter_only():
    entry, report = stack()
    assert checked_filter_layer(entry, entry['source_sha256'], report, dict(layer_id=214))['layer_id'] == 183
    for digest, background in [('0'*64, dict(layer_id=214)), (entry['source_sha256'], None),
                               (entry['source_sha256'], dict(layer_id=225))]:
        with pytest.raises(ValueError):
            checked_filter_layer(entry, digest, report, background)


@pytest.mark.parametrize('index', [0, 1])
@pytest.mark.parametrize('change', [dict(layer_id=221), dict(bounds_px=[]), dict(kind='raster'),
                                    dict(visible=False), dict(locked=True), dict(path=[dict(name='changed')])])
def test_changed_stack_is_held(index, change):
    entry, report = stack()
    report['layers'][index].update(change)
    with pytest.raises(ValueError):
        checked_filter_layer(entry, entry['source_sha256'], report, dict(layer_id=214))


def test_filter_proof_rejects_colour_shift_and_keeps_exact_native_check(tmp_path):
    native = Image.new('RGB', (160, 100), (40, 26, 12))
    native.save(tmp_path/'preflight-original.png')
    native.save(tmp_path/'resize-original.png')
    enlarged = native.resize((320, 200))
    for name in ('original.png', 'master.png'):
        enlarged.save(tmp_path/name)
    bounds = [60, 1, 95, 110]
    assert verify_resize(tmp_path)['native_pixels_exact']
    verify_filter_appearance(tmp_path, bounds)
    enlarged.paste((110, 90, 64), (130, 20, 184, 195))
    enlarged.save(tmp_path/'original.png')
    with pytest.raises(ValueError, match='Filtered artwork'):
        verify_filter_appearance(tmp_path, bounds)
    native.putpixel((72, 56), (41, 26, 12))
    native.save(tmp_path/'resize-original.png')
    with pytest.raises(ValueError, match='changed native artwork'):
        verify_resize(tmp_path)
