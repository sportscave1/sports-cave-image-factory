from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from PIL import Image

import ads_direct_post
import ads_page
import ads_preflight as gate
import design_publish_ad as ads
import product_upload_services


def jpg(color, size=(1024, 1024)):
    output = BytesIO()
    Image.new('RGB', size, color).save(output, 'JPEG')
    return output.getvalue()


class MemoryStore:
    token = 'fixture'
    context = dict(root_path='/ads')

    def __init__(self):
        self.api = self
        self.data = {}
        self.meta = {}

    def path_is_within_root(self, path, root):
        return path.startswith(root + '/')

    def get_metadata_if_exists(self, token, path, **kwargs):
        return self.metadata_if_present(path)

    def team_space_client(self, token):
        return self

    def ensure_folder_path(self, *args, **kwargs):
        pass

    def _metadata_to_dict(self, data):
        return data

    def files_upload(self, data, path, **kwargs):
        assert path not in self.data and not kwargs['autorename'] and kwargs['strict_conflict']
        self.data[path] = data
        self.meta[path] = dict(id=path, rev='rev', size=len(data), content_hash=gate.content_hash(data),
                               name=path.split('/')[-1], path_display=path)
        return self.meta[path]

    def metadata_if_present(self, path):
        return self.meta.get(path)

    def get_psd_file_response(self, token, path, rev):
        return self.meta[path], SimpleNamespace(iter_content=lambda **kw: [self.data[path]], close=lambda: None)


@pytest.fixture
def pack(monkeypatch):
    store = MemoryStore()
    monkeypatch.setattr(product_upload_services, 'Dropbox', lambda: store)
    monkeypatch.setattr(ads, 'write', Mock())
    monkeypatch.setattr(ads_direct_post, 'references', Mock(side_effect=AssertionError('Meta lookup')))
    job = str(uuid4())
    result = ads_page.build_ads_result_record('Collector Edition', 'Cricket', 'Australia', 'Instant Experience',
        product_url='https://sportscave.com.au/products/verified', variation_token='fixture',
        product_metadata={'edition_limit': 100})
    texts = ["This isn't wall art. A rivalry worth remembering.", "Bring your memories home.",
             "What belongs at the centre of your collection?"]
    notes = {key: [dict(primary_text=text,
                        headline='Claim Your Edition', cta='Claim Your Edition')] for key, text in zip(ads.COVERS, texts)}
    data = ads_page.build_instant_experience_copy_csv(result, concept_notes=notes)
    value = dict(upload=job, source='new_ads', folder='/ads/new-ads-' + job, result=result,
                 chat_url=ads.PROJECT.removesuffix('/project') + '/c/' + str(uuid4()))
    return value, store, [data, jpg('red', (1254, 1254)), jpg('green'), jpg('blue')]


@pytest.mark.parametrize('local', [True, False])
def test_pack(pack, local):
    value, store, originals = pack
    for i, (name, data) in enumerate(zip(gate.FILES, originals)):
        assert ads._post_request(value) is None
        studio = local and i == 3
        gate.save(value, name, 'studio-local' if studio else 'reply', data)
        if studio:
            value['studio_covers'] = {'2': dict(room='r', source='psd', rev='v')}
    assert value['preflight']['state'] == 'pending'
    assert originals[1] in store.data.values()
    final = store.data[value['folder'] + '/' + gate.FILES[1]]
    assert final == gate.cover(originals[1])
    assert Image.open(BytesIO(final)).size == (1024, 1024)
    assert len(gate.verify(value, store)) == 3
    assert len(gate.verify(value, store)) == 3 and len(store.data) == 5
    assert value['preflight']['state'] == 'verified'
    with pytest.raises(AssertionError, match='Meta lookup'):
        ads._post_request(value)
    assert ads_direct_post.references.call_count == 1


def test_invalid(pack):
    value, store, originals = pack
    for bad in (b'corrupt', jpg('red', (1254, 1200))):
        with pytest.raises(ValueError):
            gate.save(value, gate.FILES[1], 'reply', bad)
    with pytest.raises(ValueError):
        gate.save(value, gate.FILES[0], 'reply', originals[0].rsplit(b'\n', 2)[0])
    assert not store.data
    for name, data in zip(gate.FILES, originals):
        gate.save(value, name, 'reply', data)
    value['partial_posting'] = True
    with pytest.raises(ValueError):
        ads._post_request(value)
    del value['partial_posting']
    saved = value['artifacts'][gate.FILES[2]]
    saved['binding']['job'] = 'wrong'
    with pytest.raises(ValueError, match='Wrong job'):
        ads._post_request(value)
    saved['binding']['job'] = value['upload']
    store.data[saved['id']] = bytes(saved['size'])
    with pytest.raises(ValueError, match=gate.FILES[2]):
        ads._post_request(value)
    ads_direct_post.references.assert_not_called()


def test_interrupted_write_reuses_original_and_final(pack):
    from ads_attachment_repair import advance
    from ads_companion_transfer import ready
    value, store, originals = pack
    name = gate.FILES[1]
    gate.save(value, name, 'response', originals[1])
    saved = value.pop('artifacts')[name]
    gate.save(value, name, 'response', originals[1])
    assert value['artifacts'][name] == saved and len(store.data) == 2
    value.update(stage='generating')
    advance(value, dict(transfer_failed=True, complete_missing=True))
    repair = value['attachment_repair']
    assert 'mode' not in repair and name not in repair['names']
    assert set(repair['names']) == set(gate.FILES) - {name}
    assert not ready(value)
    value['posting_id'] = 'resume'
    assert ads._post_request(value) is None
    ads_direct_post.references.assert_not_called()
