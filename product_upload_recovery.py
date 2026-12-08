"""Account-scoped draft gallery imports from verified existing exports.

Imports copy existing originals into an owned temporary run. No regeneration or cloud mutation; Save all remains a separate existing action.
"""
from copy import deepcopy
from urllib.parse import urlencode

BASE_ROLES=('black-frame','oak-frame','white-frame','unframed','size-guide')

def import_gallery(read, provider, actor, target_id, export_id, name, *, previous=None):
    from product_upload_package import package, verify_folder, verified
    target=read(target_id,actor); source=read(export_id,actor)
    if not target or not source or str(target_id)==str(export_id):
        raise ValueError('Select a distinct accessible saved export and draft.')
    if any(str(r.get('actor_id'))!=str(actor) for r in (target,source)):
        raise ValueError('Both workflows must belong to the current account.')
    if target.get('mode')!='DRAFT' or target['data'].get('product_gid') or target['data'].get('mockups_exported'):
        raise ValueError('An unsaved, unlinked draft is required.')
    identity=target['data'].get('source') or {}
    if any(not identity.get(k) or identity[k]!=(source['data'].get('source') or {}).get(k) for k in ('id','rev','content_hash')):
        raise ValueError('The export must use this exact PSD revision.')
    context=source['data'].get('mockups_context') or {}
    if not name.strip() or context.get('design_name')!=name.strip():
        raise ValueError('Product name must match the saved export.')
    current=provider.metadata_if_present(identity['id'])
    if not current or any(current.get(k)!=identity[k] for k in ('id','rev','content_hash')):
        raise ValueError('PSD identity changed in Dropbox.')
    saved=package(source,previous.get('version') if previous else None)
    verify_folder(provider,saved)
    selected={x['role']:x for x in saved['items'] if x['role'] in BASE_ROLES}
    if len(selected)!=5 or len({x['metadata']['id'] for x in selected.values()})!=5:
        raise ValueError('Five unique verified base mockups are required.')
    items=[]
    for role in BASE_ROLES:
        item=selected[role]; verified(provider,item)
        args=dict(id=str(export_id),version=saved['version'],role=role)
        items.append(dict(role=role,label=item['label'],metadata=deepcopy(item['metadata']),
                          preview='/api/product-uploads/saved-image?'+urlencode(dict(args,thumbnail='1')),
                          original='/api/product-uploads/saved-image?'+urlencode(args)))
    # Re-read after file checks; stale selections cannot publish a gallery.
    after=provider.metadata_if_present(identity['id'])
    if not after or any(after.get(k)!=identity[k] for k in ('id','rev','content_hash')):
        raise ValueError('PSD identity changed during recovery.')
    latest=read(target_id,actor); latest_source=read(export_id,actor)
    if latest!=target or latest_source!=source:
        raise ValueError('Workflow changed during recovery. Retry the exact selection.')
    result=dict(kind='recovered-export-gallery',target=str(target_id),export=str(export_id),
                version=saved['version'],source=deepcopy(identity),name=name.strip(),items=items,
                generated=False,saved=False)
    if previous and result!=previous:
        raise ValueError('A different recovered package is already selected.')
    return result


def render_recovery(app,row,user,name,*,busy=False,has_result=False):
    import streamlit as st
    from product_upload_api import connect,Dropbox
    from product_upload_intake import Intakes
    from product_upload_gallery import render
    if row.get('mode')!='DRAFT': return
    key='product-upload-recovery-'+str(row['id'])
    with st.expander('Recover existing base mockups'):
        st.caption('Use a saved export from the same PSD revision. This restores originals for lifestyle attachments and Save all; it does not mark the draft generated or saved.')
        export=st.text_input('Saved export workflow ID',key=key+'-source')
        old=st.session_state.get(key)
        requested=st.button('Import verified base mockups',key=key+'-import',disabled=busy or has_result or not export.strip())
        if busy or has_result:
            st.caption('Finish current work or use an empty draft before recovery.');return
        if requested or old:
            try:
                chosen=export.strip() if requested else old['export']
                result=import_gallery(Intakes(connect).read,Dropbox(),user['id'],str(row['id']),chosen,name,previous=old)
                if requested:
                    from product_upload_sport import selected
                    import image_factory
                    provider=Dropbox()
                    recovered=materialize(result,selected(str(row['id'])),user['id'],
                        lambda meta:fetch_original(provider,meta),
                        lambda:import_gallery(Intakes(connect).read,provider,user['id'],str(row['id']),chosen,name,previous=result),
                        image_factory.create_temp_run_parent(),
                        lambda value:app.rebuild_result_artifacts(app.ensure_lifestyle_prompts(app.normalize_generation_result(value))))
                    app._set_mockups_result(recovered)
                    st.session_state[key]=result
                    st.rerun()
                st.session_state[key]=result
                st.caption('Recovered from export '+result['export']+'. Draft is not saved; no generation performed.')
                render(key=key+'-gallery',items=result['items'],mode='gallery',label='Recovered base mockup previews')
            except Exception as error:
                st.error(str(error) if isinstance(error,ValueError) else 'Recovery could not be verified. No gallery or receipt was changed.')

def materialize(gallery, choice, actor, fetch, revalidate, root, finalize):
    """Copy verified WebP originals into an owned run; publish only on success."""
    import hashlib
    import tempfile
    import shutil
    from pathlib import Path
    from PIL import Image
    import image_factory as factory
    if not choice or not choice.get('id') or not choice.get('sport'):
        raise ValueError('Select the exact destination category first.')
    if len(gallery['items'])!=5 or {i['role'] for i in gallery['items']}!=set(BASE_ROLES):
        raise ValueError('Five verified base roles required.')
    run=Path(tempfile.mkdtemp(prefix='recovered-',dir=root))
    try:
        assets=[];proof=[]
        for item in gallery['items']:
            meta=item['metadata']; role=item['role']; path=run/(role+'.webp')
            if not 0<meta['size']<=20*1024*1024:raise ValueError('Recovered image exceeds limits.')
            raw=fetch(meta)
            block_hash=hashlib.sha256(b''.join(hashlib.sha256(raw[i:i+4194304]).digest() for i in range(0,len(raw),4194304))).hexdigest()
            if len(raw)!=meta['size'] or block_hash!=meta['content_hash']:raise ValueError('Recovered original bytes changed.')
            path.write_bytes(raw)
            with Image.open(path) as image:
                if image.format!='WEBP' or max(image.size)>10000:raise ValueError('Invalid recovered WebP.')
                image.verify()
            key={'black-frame':'black','oak-frame':'oak','white-frame':'white'}.get(role,role)
            assets.append(factory.build_asset_record(key=key,label=item['label'],review_path=path,preview_path=path,webp_path=path))
            proof.append(dict(role=role,path=str(path),sha256=hashlib.sha256(raw).hexdigest(),metadata=deepcopy(meta)))
        if revalidate()!=gallery:raise ValueError('Recovery selection changed during download.')
        result=dict(product_name=gallery['name'],sport_category=choice['sport'],product_slug=factory.slugify(gallery['name']),sport_slug=factory.slugify(choice['sport']),run_dir=run,assets=assets,
                    black_framed_webp_path=next(a['webp_path'] for a in assets if a['key']=='black'),
                    _product_upload_intake=gallery['target'],_product_upload_actor_id=str(actor),_product_upload_source_hash=gallery['source']['content_hash'],_product_upload_source=deepcopy(gallery['source']),_product_upload_category_id=choice['id'],
                    recovery_provenance=dict(export=gallery['export'],version=gallery['version'],target=gallery['target'],source=deepcopy(gallery['source']),files=proof,generated=False))
        result=finalize(result)
        if revalidate()!=gallery:raise ValueError("Recovery selection changed during finalization.")
        validate_materialized(result)
        return result
    except BaseException:
        # Only this newly created directory, never a source export or prior run.
        shutil.rmtree(run)
        raise


def validate_materialized(result):
    import hashlib
    from pathlib import Path
    proof=result.get('recovery_provenance')
    if not proof:return
    if proof['target']!=result.get('_product_upload_intake') or len(proof['files'])!=5:
        raise ValueError('Recovered draft binding changed.')
    root=Path(result['run_dir']).resolve()
    for item in proof['files']:
        path=Path(item['path'])
        key={'black-frame':'black','oak-frame':'oak','white-frame':'white'}.get(item['role'],item['role'])
        matches=[a for a in result['assets'] if a['key']==key]
        if len(matches)!=1 or Path(matches[0]['webp_path']).resolve()!=path.resolve():
            raise ValueError('Recovered asset reference changed.')
        if path.is_symlink() or path.resolve().parent!=root or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=item['sha256']:
            raise ValueError('A recovered base image changed. Re-import the verified export.')


def fetch_original(provider, metadata):
    actual,response=provider.api.get_psd_file_response(provider.token,metadata['id'],metadata['rev'])
    try:
        if any(actual.get(k)!=metadata.get(k) for k in ('id','rev','content_hash','size')):
            raise ValueError('Export revision changed during download.')
        data=bytearray()
        for chunk in response.iter_content(chunk_size=65536):
            data.extend(chunk)
            if len(data)>metadata['size']:raise ValueError('Original download exceeds expected size.')
        return bytes(data)
    finally:response.close()

def validate_target(result,row,actor):
    if not result.get('recovery_provenance'):return
    if not row or row.get('mode')!='DRAFT' or row['data'].get('product_gid') or str(row.get('actor_id'))!=str(actor) or str(row['id'])!=result['_product_upload_intake']:
        raise ValueError('Recovered images require the same unlinked owned draft.')
    source=row['data'].get('source') or {}
    if any(not source.get(k) or source[k]!=result['recovery_provenance']['source'].get(k) for k in ('id','rev','content_hash')):
        raise ValueError('Recovered PSD identity changed before saving.')
