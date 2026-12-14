"""Product Upload selection using Files metadata and the shared Mockups renderer.

Review's path was verified against the local team-folder tree on 19 Oct 2026.
The label does not rename the real folder or relax the main-master rules.
"""
import hashlib
import json
import uuid
from pathlib import Path, PurePosixPath
from datetime import datetime, timezone
from product_upload_intake import Intakes, mode, action_mode, stored_mode, smart_claim, MAX_BYTES
import psd_directory

REVIEW = psd_directory.REVIEW_FOLDER
ROOTS = {'review': REVIEW, 'live': psd_directory.ROOT}


def within(path, root):
    return path.casefold() == root.casefold() or path.casefold().startswith(root.casefold() + '/')


def approved(metadata):
    path = metadata.get('path_display', '')
    return bool(metadata.get('.tag') == 'file' and path.lower().endswith('.psd')
                and PurePosixPath(path).name == metadata.get('name')
                and within(path, psd_directory.ROOT)
                and str(metadata.get('id', '')).startswith('id:'))


def verify_roots(provider):
    roots = {}
    for key, path in ROOTS.items():
        meta = provider.metadata_if_present(path)
        if not meta or meta.get('.tag') != 'folder' or not meta.get('id'):
            raise ValueError('The configured ' + key + ' folder is unavailable. Check Files; no folder was created.')
        resolved = provider.metadata_if_present(meta['id'])
        if not resolved or resolved.get('id') != meta['id'] or resolved.get('path_display', '').casefold() != path.casefold():
            raise ValueError('Dropbox folder identity changed. Review its configuration before continuing.')
        roots[key] = dict(id=meta['id'], path=resolved['path_display'])
    return roots


def browse(provider, actor, root='review', path='', page='', search=''):
    import files_upload_api as files
    roots = verify_roots(provider)
    if root not in roots: raise ValueError('Choose Review or Designs Live.')
    base = roots[root]['path']; path = path or base
    meta = provider.metadata_if_present(path)
    if not meta or meta.get('.tag') != 'folder' or not within(meta.get('path_display', ''), base):
        raise ValueError('Choose a folder inside the selected Dropbox area.')
    path = meta['path_display']
    result = files._directory_page(provider.token, path, root_path=provider.context['root_path'],
                                   user_id=str(actor), page_token=page, limit=100, bounded=True)
    # Search covers metadata in each loaded page; Load more continues the search.
    entries = [m for m in result['entries'] if (m.get('.tag') == 'folder' or approved(m))
               and str(search).casefold() in m.get('name', '').casefold()]
    return dict(roots=roots, root=root, path=path, items=[{k:m.get(k) for k in
                ('.tag','id','rev','content_hash','name','path_display','size')} for m in entries],
                next_page=result.get('page_token', ''), has_more=result['has_more'])


def select(connect, provider, key, actor, selected_mode, file_id, revision, *, reviewed=None):
    import auto_editions as ae
    mode(selected_mode)
    key = str(uuid.UUID(key))
    if reviewed is None:
        verify_roots(provider)
        meta = provider.metadata_if_present(file_id)
        metadata = {}
    else:
        # Design Studio already resolved this exact PSD and its sidecar from Review.
        meta, metadata = reviewed
        if selected_mode != 'SMART' or not within(meta['path_display'], REVIEW):
            raise ValueError('Choose the exact Review PSD for Smart Upload.')
    if not meta or meta.get('id') != file_id or meta.get('rev') != revision or not approved(meta):
        raise ValueError('The selected PSD changed or moved. Refresh the picker and select its current revision.')
    ae.source_identity('gid://shopify/Product/1', meta)
    if type(meta.get('size')) is not int or not 40 <= meta['size'] <= MAX_BYTES:
        raise ValueError('Choose a layered PSD up to 1 GiB.')
    if selected_mode == 'SMART':
        from design_review_metadata import is_working_file, legacy_metadata, read_handoff, review_key
        if reviewed is None:
            metadata = read_handoff(provider, meta, allow_stale_sport=True) or legacy_metadata(meta)
        if is_working_file(meta['name']):
            raise ValueError('Select the final PSD instead of a trial for Smart Upload.')
        key = review_key(meta)
    store = Intakes(connect)
    with connect() as conn, conn.cursor() as cur:
        if selected_mode == 'SMART':
            claimed = smart_claim(cur, meta)
            current = provider.metadata_if_present(file_id)
            if not current or any(current.get(field) != meta.get(field) for field in ('id', 'rev', 'path_display')):
                raise ValueError('The selected PSD changed or moved. Refresh the picker and select its current revision.')
            if claimed:
                if claimed['actor_id'] != str(actor):
                    raise ValueError('This PSD revision already has a Smart Upload assigned to another reviewer.')
                if claimed['data'].get('source') != meta:
                    raise ValueError('The selected PSD changed. Refresh and choose the current revision.')
                return dict(claimed)
        cur.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', ('product-upload:' + key,))
        cur.execute('SELECT * FROM product_upload_intakes WHERE id=%s', (key,))
        old = cur.fetchone()
        if old:
            if old['actor_id'] != str(actor) or old['data'].get('source') != meta or action_mode(old) != selected_mode:
                raise ValueError('This selection belongs to a different workflow. Choose the PSD again.')
        else:
            data = selected_data(key, meta)
            if selected_mode == 'SMART':
                data.update(smart_upload=True, metadata=metadata)
            cur.execute('INSERT INTO product_upload_intakes(id,actor_id,mode,data) VALUES(%s,%s,%s,%s::jsonb)',
                        (key, str(actor), stored_mode(selected_mode, metadata), json.dumps(data)))
    return store.read(key, actor)


def selected_data(key, meta):
    data = dict(workflow_version=3, source=meta, name=meta['name'], size=meta['size'], offset=meta['size'],
                content_hash=meta['content_hash'], basic_validated=True, copied=False,
                selected_at=datetime.now(timezone.utc).isoformat(), state='Selected', server_artwork=dict(state='Selected'))
    from product_upload_identity import operation
    operation(dict(id=key,data=data))['correlation_expected'] = True
    return data


def validate_structure(path):
    """Seek only PSD framing, reusing the original RGB8/layer/pixel safeguards."""
    from product_upload_intake import inspect_chunk
    state = {'stage':0,'at':0,'carry':''}; size = Path(path).stat().st_size
    with Path(path).open('rb') as source:
        while state['stage'] < 5:
            offset = state['at']; source.seek(offset); block = source.read(65536)
            if not block: raise ValueError('The selected PSD is truncated.')
            state = inspect_chunk(state,block,offset,size)
    return state['document']


def status(row, connect):
    d=row['data'];spec=d.get('server_artwork') or {}
    # Old Companion jobs are historical checkpoints only. A Dropbox workflow
    # must use the server adapter even if it was selected before this correction.
    if not spec:
        spec=dict(state='Selected');d['server_artwork']=spec
    d['state']={'Selected':'Selected','Preparing':'Preparing','Ready':'Ready','Failed':'Error'}.get(spec.get('state'),'Selected')
    d['reason']=spec.get('reason','')
    from product_upload_jobs import JOBS
    job=JOBS.snapshot(str(row['id']),row['actor_id'],'prepare')
    if job and job['state'] in ('Queued','Running'):
        d['state']='Preparing';d['reason']=''
    d['artwork_progress']=({k:job.get(k) for k in ('token','state','stage','completed','total','started_ms','elapsed_ms','stages')} if job else None)
    if job and job['state']=='Failed':d['state']='Error';d['reason']=job.get('error','Preparation failed. Retry artwork preparation.')
    if d.get('product_gid'):d['state']='Shopify confirmed'
    d['preview_url']='/api/product-uploads/source-preview?id='+str(row['id'])+('&prepared='+spec['settings'] if spec.get('state')=='Ready' else '')
    return row
