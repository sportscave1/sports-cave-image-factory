"""Read-only recovery from an expired prepared PSD thumbnail cache."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
import pytest
import product_upload_api as api
import product_upload_artwork as artwork

@pytest.fixture
def setup_preview(monkeypatch):
    source = dict(id='id:offline-psd', rev='revision-a', content_hash='hash-a')
    row = dict(id='offline-intake', data=dict(workflow_version=3, source=source, server_artwork=dict(state='Ready')))
    provider = SimpleNamespace(token='offline', metadata_if_present=Mock(return_value=source.copy()), api=SimpleNamespace(get_psd_thumbnail_bytes=Mock(return_value=b'original-thumbnail')))
    store = Mock(); store.read.return_value = row
    monkeypatch.setattr(api, 'actor', AsyncMock(return_value={'id':'offline-owner'}))
    monkeypatch.setattr(api, 'Intakes', Mock(return_value=store))
    monkeypatch.setattr(api, 'Dropbox', Mock(return_value=provider))
    monkeypatch.setattr(artwork, 'ready', Mock(side_effect=ValueError('Prepared cache expired')))
    monkeypatch.setattr(artwork, 'prepare', Mock(side_effect=AssertionError('No rebuilding allowed')))
    return SimpleNamespace(request=SimpleNamespace(query_params={'id':'offline-intake'}), provider=provider, source=source, row=row)

def test_expired_cache_uses_exact_source_thumbnail_without_rebuild(setup_preview):
    f=setup_preview; response=asyncio.run(api.source_preview(f.request))
    assert response.status_code == 200 and response.body == b'original-thumbnail'
    assert response.media_type == 'image/jpeg'
    assert f.provider.metadata_if_present.call_count == 2
    f.provider.api.get_psd_thumbnail_bytes.assert_called_once_with('offline', 'id:offline-psd')
    artwork.prepare.assert_not_called()

@pytest.mark.parametrize('stage', ['before','after'])
def test_revision_change_refuses_thumbnail(setup_preview, stage):
    f=setup_preview; changed={**f.source,'rev':'revision-b'}
    f.provider.metadata_if_present.side_effect = [changed] if stage=='before' else [f.source.copy(),changed]
    response=asyncio.run(api.source_preview(f.request))
    assert response.status_code >= 400
    assert response.body != b'original-thumbnail'
    if stage=='before': f.provider.api.get_psd_thumbnail_bytes.assert_not_called()
    artwork.prepare.assert_not_called()

def test_missing_preview_file_falls_back(setup_preview, monkeypatch, tmp_path):
    f=setup_preview; monkeypatch.setattr(artwork,'ready',Mock(return_value=tmp_path))
    response=asyncio.run(api.source_preview(f.request))
    assert response.status_code==200 and response.body==b'original-thumbnail'

def test_cached_preview_remains_preferred(setup_preview, monkeypatch, tmp_path):
    f=setup_preview; (tmp_path/'preview.webp').write_bytes(b'prepared-preview')
    monkeypatch.setattr(artwork,'ready',Mock(return_value=tmp_path))
    response=asyncio.run(api.source_preview(f.request))
    assert response.status_code==200 and response.body==b'prepared-preview'
    f.provider.api.get_psd_thumbnail_bytes.assert_not_called()

def test_missing_owned_intake_refused(setup_preview):
    api.Intakes.return_value.read.return_value=None
    response=asyncio.run(api.source_preview(setup_preview.request))
    assert response.status_code>=400
    api.Dropbox.assert_not_called()

@pytest.mark.parametrize('changed', [False, True])
def test_preview_http_contract_offline(setup_preview, changed):
    """Exercise the registered HTTP route in process; no socket or credentials."""
    from starlette.applications import Starlette
    from starlette.routing import Route
    f=setup_preview
    if changed:
        f.provider.metadata_if_present.return_value={**f.source, 'content_hash':'changed'}
    path, handler, methods=next(r for r in api.ROUTES if r[0]=='/api/product-uploads/source-preview')
    app=Starlette(routes=[Route(path,handler,methods=methods)])
    async def request(method):
        sent=[]
        async def receive(): return {'type':'http.request','body':b'', 'more_body':False}
        async def send(message): sent.append(message)
        await app({'type':'http','asgi':{'version':'3.0'},'http_version':'1.1',
                   'method':method,'scheme':'http','path':path,'raw_path':path.encode(),
                   'query_string':b'id=offline-intake','headers':[],
                   'server':('offline.test',80),'client':('127.0.0.1',1),'root_path':''},receive,send)
        return sent
    response=asyncio.run(request('GET')); denied=asyncio.run(request('POST'))
    assert denied[0]['status']==405
    headers=dict(response[0]['headers'])
    assert headers[b'cache-control']==b'private, no-store'
    assert headers[b'x-content-type-options']==b'nosniff'
    assert headers[b'x-frame-options']==b'SAMEORIGIN'
    if changed:
        assert response[0]['status']>=400
        f.provider.api.get_psd_thumbnail_bytes.assert_not_called()
    else:
        assert response[0]['status']==200
        assert b''.join(m.get('body',b'') for m in response)==b'original-thumbnail'
        assert headers[b'content-type']==b'image/jpeg'
    artwork.prepare.assert_not_called()


def test_preview_provider_failure_does_not_rebuild(setup_preview):
    f=setup_preview
    f.provider.api.get_psd_thumbnail_bytes.side_effect=RuntimeError('offline provider unavailable')
    response=asyncio.run(api.source_preview(f.request))
    assert response.status_code>=400
    assert b'original-thumbnail' not in response.body
    artwork.prepare.assert_not_called()
