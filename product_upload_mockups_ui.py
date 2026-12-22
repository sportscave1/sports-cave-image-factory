"""Continuous Product Uploads shell around the original Mockups renderer."""
import sys
import uuid
import base64
from functools import lru_cache
from pathlib import Path
import streamlit as st
from product_upload_intake import action_mode


def render_page(app):
    from product_upload_api import connect
    from product_upload_intake import Intakes
    user=app.current_os_user()
    # Install before component/database reads so reruns retain readable content.
    st.html('<style>'+(app.BASE_DIR/'mockups_page.css').read_text(encoding='utf-8')+
            (app.BASE_DIR/'product_upload_page.css').read_text(encoding='utf-8')+
            '</style><span class="product-upload-page-marker" aria-hidden="true"></span>')
    if '_product_upload_visit' not in st.session_state: st.session_state['_product_upload_visit']=uuid.uuid4().hex
    visit=st.session_state['_product_upload_visit']
    component=app.get_components_module().declare_component('product_uploads_workflow',path=str(app.BASE_DIR/'components/product_uploads'))
    resume=None
    requested=st.query_params.get('upload')
    review_launch = st.session_state.pop('_design_review_upload', None)
    staff_key = st.query_params.get('staff_upload_job')
    if staff_key:
        from product_upload_staff_queue import worker_job, advance
        from os_accounts import is_admin
        try:
            staff_job = worker_job(staff_key, user['id']) if is_admin(user) else None
        except ValueError:
            staff_job = None
        if not staff_job:
            st.info('This desktop upload has finished or is unavailable.')
            return
        if staff_job['stage'] >= 5:
            st.info('Companion has the upload. Open Uploads in the status bar for the current step and any errors.')
            return
        if not staff_job['intake_id']:
            from design_review_page import _review
            from product_upload_services import Dropbox
            try:
                provider = Dropbox()
                original = provider.metadata_if_present(staff_job['source_id'])
                if not original or original.get('rev') != staff_job['source_rev']:
                    raise ValueError('The original PSD changed after this request. Open Design Studio to review its current revision.')
                intake = _review(provider, user, original, 'approved', selected_sport=staff_job['sport'])
                advance(staff_key, user['id'], 1, intake=intake, allowed=[1])
                staff_job = worker_job(staff_key, user['id'])
            except ValueError as error:
                advance(staff_key, user['id'], 7, str(error), allowed=[1])
                st.error(str(error))
                return
            except Exception:
                import logging
                logging.getLogger(__name__).exception('Desktop PSD preparation could not start')
                advance(staff_key, user['id'], 7, 'Could not open the original PSD. Check Dropbox and Design Studio.', allowed=[1])
                return
        if not staff_job:
            st.info('This desktop upload has finished or was cancelled.')
            return
        requested = str(staff_job['intake_id'])
        if staff_job.get('dispatch_id'):
            from product_upload_jobs import JOBS
            attempt_row=Intakes(connect).read(requested,user['id'])
            attempt = str(staff_job['dispatch_id'])
            if (attempt_row or {}).get('data', {}).get('staff_upload_attempt') != attempt:
                from product_upload_staff_queue import cancellation_requested
                try:
                    with Intakes(connect).locked(requested, user['id']) as (attempt_data, cur):
                        if cancellation_requested(cur, attempt):
                            st.info('This desktop upload was cancelled.')
                            return
                        attempt_data['data']['staff_upload_attempt'] = attempt
                except ValueError as error:
                    st.info(str(error))
                    return
            JOBS.begin_staff_attempt(requested, user['id'], str(staff_job['dispatch_id']),
                                    full=bool((attempt_row or {}).get('data',{}).get('staff_full_restart')))
        if st.session_state.get('_product_upload_active') != requested:
            review_launch = requested
        desktop_progress(staff_key, requested, user['id'])
    if requested and (st.session_state.get('_product_upload_resume_seen')!=requested or review_launch==requested):
        try:
            resume=Intakes(connect).read(str(uuid.UUID(requested)),user['id'])
            if not resume:raise ValueError('Saved upload unavailable to this account.')
        except ValueError as error:
            st.error(str(error))
            return
    # Navigation unmounts the iframe. Rehydrate only this session's exact
    # account-owned selection; an unbound iframe otherwise reports id=None.
    # Never fall back to the most recent upload for the account.
    if not resume and st.session_state.get('_product_upload_active'):
        resume=Intakes(connect).read(st.session_state['_product_upload_active'],user['id'])
    event=component(section='upload',**(dict(id=str(resume['id']),mode=action_mode(resume)) if resume else {}),
                    refresh=st.session_state.get('_product_upload_linked',''),key='product-upload-input-'+visit,default=None)
    if resume and review_launch == requested == str(resume['id']):
        # Start the gallery's account-owned intake without waiting for the iframe's status fetch.
        event = dict(id=requested, mode=action_mode(resume), nonce=uuid.uuid4().hex)
    if requested and st.session_state.get('_product_upload_resume_seen')!=requested:
        # Loading an iframe is not acknowledgement. Keep the exact recovery
        # request across reruns and ignore its unbound/stale startup event.
        # Re-read through the account-scoped store before every retry.
        if not resume or not event or event.get('id')!=str(resume['id']):
            return
        st.session_state['_product_upload_resume_seen']=requested
        # Sync & Map retains its URL for later refresh; other links are one-shot
        # only after the intended component has acknowledged its identity.
        if st.query_params.get('sync_map')!='1':st.query_params.pop('upload',None)
    if event and event.get('nonce')!=st.session_state.get('_product_upload_event'):
        previous=st.session_state.get('_product_upload_active')
        st.session_state['_product_upload_event']=event['nonce']
        st.session_state['_product_upload_active']=event.get('id')
        st.session_state['_product_upload_manual']=bool(event.get('manual'))
        st.session_state['_product_upload_mode']=event.get('mode','LIVE')
        st.session_state['_product_upload_visible']=event.get('visible',True)
        if previous!=event.get('id'):
            if st.query_params.get('upload')!=event.get('id'):
                st.query_params.pop('upload',None)
                st.query_params.pop('sync_map',None)
            from product_upload_sport import clear_selection
            clear_selection(previous)
            clear_selection(event.get('id'))
            from product_upload_gallery import revoke
            revoke(previous,user['id'])
            from product_upload_jobs import JOBS
            previous_row = Intakes(connect).read(previous, user['id']) if previous else None
            previous_decision = ((previous_row or {}).get('data', {}).get('design_review') or {}).get('decision')
            if previous_decision not in ('approved', 'preparing'):
                JOBS.cancel(previous,user['id'])
                from product_upload_mockups import release_transient
                release_transient(st.session_state.get('_product_upload_mockups_result'))
            st.session_state.pop('product-upload-job-applied-'+str(previous), None)
            st.session_state.pop('_product_upload_mockups_result',None)
    key=st.session_state.get('_product_upload_active')
    manual=st.session_state.get('_product_upload_manual',False)
    if manual:
        return
    if not key: return
    row=resume if resume and str(resume['id'])==key else Intakes(connect).read(key,user['id'])
    if row and st.query_params.get('recorder_source') is not None:
        try:
            from product_upload_recorder import restore
            restore(row)
        except ValueError as error:
            st.error(str(error));st.stop()
    if row and row['data'].get('workflow_version') == 3:
        from product_upload_dropbox import status
        row = status(row, connect)
    if staff_key and key != requested:
        return
    if not row or not row['data'].get('basic_validated'): return
    with st.container(key='product-upload-workspace'):
        with st.container(key='mockups-workspace'):
            render_design(app,row,user,staff_job=staff_key)
    # Do not mount a second workflow iframe (polling, mapping, preview effects)
    # until this product's complete Save All result is current. A CSS hide still
    # runs those effects and competed with PSD preparation in the last release.
    row=Intakes(connect).read(key,user['id'])
    if not row or not row['data'].get('mockups_exported'):return
    from product_upload_jobs import JOBS
    if any((JOBS.snapshot(key,user['id'],operation) or {}).get('state') in ('Queued','Running')
           for operation in ('prepare','generate','save')):return
    from product_upload_intake import public
    state=public(row)
    if not state.get('saved_source_version'):return
    from product_upload_prompt_copy import render_copy
    render_copy(app, row, user, state['saved_source_version'])
    linked=component(section='handoff',isolated_copy=True,id=key,mode=action_mode(row),source_version=state['saved_source_version'],key='product-upload-handoff-'+visit+'-'+key,default=None)
    if linked and linked.get('id')==key and linked.get('linked') and linked.get('nonce')!=st.session_state.get('_product_upload_linked'):
        st.session_state['_product_upload_linked']=linked['nonce']
        st.rerun()


@st.fragment(run_every=1)
def desktop_progress(job_id, intake, actor):
    from product_upload_jobs import JOBS
    from product_upload_staff_queue import advance
    from product_upload_sport import state_key
    # Streamlit may rerun while the renderer is still on the same frame.
    # Keep the database write tied to a change in this dispatch's actual task.
    marker = '_staff_upload_last_progress'
    def report(stage, message, token=None):
        receipt = (job_id, intake, actor, token, stage, message)
        if st.session_state.get(marker) != receipt:
            advance(job_id, actor, stage, message, allowed=[1, 2, 3])
            st.session_state[marker] = receipt

    error = st.session_state.get('product-upload-job-error-'+intake) or st.session_state.get(state_key(intake)+'-error')
    if error:
        report(7, str(error))
        return
    for stage, operation in ((3, 'save'), (2, 'generate'), (1, 'prepare')):
        task = JOBS.snapshot(intake, actor, operation)
        if not task:
            continue
        if task['state'] in ('Failed', 'Cancelled'):
            report(7, task.get('error') or 'Artwork processing was cancelled.', task.get('token'))
        else:
            message = task.get('stage') or ''
            if task.get('total'):
                message += f" · {task.get('completed', 0)} of {task['total']}"
            report(stage, message, task.get('token'))
        return


@st.fragment(run_every=0.25)
def poll_render(key, actor, state):
    from product_upload_jobs import JOBS
    if st.session_state.get('_product_upload_active')!=key:return
    job=JOBS.snapshot(key,actor,'prepare')
    marker='product-upload-prepare-seen-'+key
    if job and job['state'] in ('Ready','Failed') and st.session_state.get(marker)!=job['token']:
        st.session_state[marker]=job['token']
        st.rerun()


@lru_cache(maxsize=80)
def progress_preview(path):
    return base64.b64encode(Path(path).read_bytes()).decode('ascii')


# Leave time for progress paint/terminal result hydration between fragment ticks.
@st.fragment(run_every=1.0)
def poll_generation(app,key,actor,name,sport,source_hash,*,can_autosave=False):
    from product_upload_jobs import JOBS
    if st.session_state.get('_product_upload_active')!=key:return
    result=app._mockups_result()
    if result:
        save=JOBS.snapshot(key,actor,'save')
        if save and save.get('token')==st.session_state.get('product-upload-core-save-job-'+key):
            from product_upload_outputs_ui import render_save_progress
            render_save_progress(app,key,actor,core=True)
        elif can_autosave and not save and st.session_state.get('product-upload-generation-ack-'+key) and not (
                result.get('product_upload_core_receipt') or result.get('product_upload_save_receipt')):
            st.progress(.5,text='Mockups generated · preparing Dropbox save')
        return
    job=JOBS.snapshot(key,actor,'generate')
    if not job:return
    if job['state'] in ('Queued','Running'):
        if job['total']:
            st.progress(.5*job['completed']/job['total'],text=f"Generating mockups · {job['completed']} of {job['total']}")
        else:
            st.progress(0.,text='Generating mockups · '+job['stage'])
        if job['previews']:
            # Existing tiny preview bytes, cached once; no repeated PIL resize
            # or full-resolution artwork delivery on every progress tick.
            st.html('<div style="display:flex;flex-wrap:wrap;gap:8px">'+''.join(
                '<img alt="Completed mockup preview" width="140" src="data:image/webp;base64,'+progress_preview(path)+'">'
                for path in job['previews'])+'</div>')
    elif job['state']=='Failed':
        marker='product-upload-generation-seen-'+key
        if st.session_state.get(marker)!=job['token']:
            st.session_state[marker]=job['token'];st.rerun()
        st.error(job['error'])
    elif job['state']=='Ready':
        result=JOBS.result(key,actor,'generate',job['token'])
        if not result or result.get('_product_upload_source_hash')!=source_hash:return
        if result['product_name']!=name.strip() or result['sport_category']!=sport:
            marker='product-upload-generation-seen-'+key
            if st.session_state.get(marker)!=job['token']:
                st.session_state[marker]=job['token'];st.rerun()
            st.info('Product details changed during generation. Generate mockups again for the current details.');return
        st.session_state['product-upload-job-applied-'+key]=job['token']
        app._set_mockups_result(app.normalize_generation_result(result))
        st.rerun()


@st.fragment
def render_design(app,row,user,*,staff_job=None):
    from product_upload_api import connect,Dropbox
    from product_upload_intake import Intakes
    from product_upload_jobs import JOBS,generate,prepare
    key=str(row['id'])
    if st.session_state.get('_product_upload_active')!=key:return
    result=app._mockups_result()
    if result and result.get('_product_upload_intake')!=key:
        app._set_mockups_result(None);result=None
    if result and result.get('_staff_full_restart') != row['data'].get('staff_full_restart'):
        app._set_mockups_result(None);result=None
    st.subheader('Prepare product images')
    from product_upload_sport import render_selector,selected,rebind_result
    active_jobs=[JOBS.snapshot(key,user['id'],operation) for operation in ('generate','save')]
    busy=any(job and job['state'] in ('Queued','Running') for job in active_jobs)
    with st.container(key='product-upload-details'):
        with st.container(key='product-upload-detail-name'):
            saved_name=(row['data'].get('mockups_context') or {}).get('design_name') or (row['data'].get('metadata') or {}).get('design_name')
            name=st.text_input('Product name',value=saved_name or Path(row['data']['name']).stem,key='product-upload-name-'+key,disabled=busy)
        with st.container(key='product-upload-detail-sport'):
            choice=render_selector(app,key,user,disabled=busy,
                suggested_sport=(row['data'].get('metadata') or {}).get('sport', '') if row['data'].get('smart_upload') or row['data'].get('live_media_update') else '')
    sport=choice['sport'] if choice else ''
    if staff_job and not choice and not busy and not row['data'].get('mockups_exported'):
        # An unattended upload cannot wait for a human to fill a blank selector.
        # Retain the exact source/intake and release its slot with a diagnosis.
        from product_upload_staff_queue import advance
        requested_sport = (row['data'].get('metadata') or {}).get('sport') or 'this sport'
        reason = (f'No verified Dropbox output folder is selected for {requested_sport}. '
                  'Check the sport destination in Product Uploads, then restart this upload. '
                  'The original PSD is retained; other queued uploads can continue.')
        advance(staff_job, user['id'], 7, reason, allowed=[1])
        st.error(reason)
        return
    from product_upload_recorder import publish
    publish(row, name, choice)
    if result and choice and not busy:
        updated=rebind_result(app,result,name,choice)
        if updated is not result:
            # A second desktop session can hydrate the same generated files while
            # the first is saving. Initial category binding is not an edit.
            initial = (staff_job and not result.get('_product_upload_category_id')
                       and result.get('product_name') == name.strip()
                       and result.get('sport_category') == sport
                       and not result.get('product_upload_core_receipt')
                       and not result.get('product_upload_save_receipt'))
            if not initial:
                with Intakes(connect).locked(key,user['id']) as (current,cur):
                    from product_upload_source import invalidate
                    if (current['data'].get('staff_full_restart') != result.get('_staff_full_restart')
                            or current['data']['source'] != row['data']['source']):
                        raise ValueError('The upload attempt or PSD changed before editing.')
                    invalidate(current)
            result=updated;app._set_mockups_result(result)
            st.rerun()
    if row['data'].get('workflow_version')!=3:
        st.info('Choose a Dropbox PSD for server preparation. This saved legacy workflow is retained.');return
    spec=row['data'].get('server_artwork') or {}
    pending=JOBS.snapshot(key,user['id'],'generate')
    running=bool(pending and pending['state'] in ('Queued','Running'))
    saving=JOBS.snapshot(key,user['id'],'save')
    running=running or bool(saving and saving['state'] in ('Queued','Running'))
    decision = (row['data'].get('design_review') or {}).get('decision')
    from_review = decision in ('approved', 'preparing')
    ready = spec.get('state') == 'Ready'
    from product_upload_generation_status import attempt, status, markup, recover_review_attempt
    acknowledgement='product-upload-generation-ack-'+key
    current=st.session_state.get(acknowledgement)
    if result and not running:
        state, _=status(current,pending,st.session_state.get('product-upload-job-applied-'+key),
                       result,key,name,sport,row['data']['source']['content_hash'])
        if not current or state!='ready':
            recovered=recover_review_attempt(row,result,choice,name)
            if recovered:st.session_state[acknowledgement]=recovered
    def queue_generation(*, automatic=False):
        if (not ready and not from_review) or running or st.session_state.get('_product_upload_active')!=key:return
        active_save=JOBS.snapshot(key,user['id'],'save')
        if active_save and active_save['state'] in ('Queued','Running'):return
        selected_name=st.session_state.get('product-upload-name-'+key,name).strip()
        selection=choice if automatic else selected(key)
        if selection and not automatic:
            from product_upload_export import resolve_category
            from product_upload_sport import state_key
            try:
                token=app._files_access_token()
                selection=resolve_category(app.dropbox_integration,token,app._files_team_root(token),selection['id'])
            except Exception:
                st.session_state[state_key(key)+'-error']='The selected sport folder is unavailable. Select an available sport from the reloaded choices before generating.'
                st.session_state.pop(state_key(key)+'-folders',None)
                st.session_state.pop(state_key(key)+'-resolved',None)
                return
        selected_sport=selection['sport'] if selection else ''
        if not selected_name or not selected_sport:return
        if result and result['product_name']==selected_name and result['sport_category']==selected_sport:
            st.session_state[acknowledgement]=attempt(key,selected_name,selected_sport,row['data']['source']['content_hash'],reused=True)
            st.session_state['product-upload-generation-focus-'+key]=uuid.uuid4().hex
            return
        if row['data'].get('product_gid') and not row['data'].get('staff_full_restart'):
            st.session_state['product-upload-job-error-'+key]='This PSD is already linked to Shopify. Start a separate design workflow.';return
        if result:
            from product_upload_mockups import release_transient
            release_transient(result);app._set_mockups_result(None)
        try:
            def finalize(result):
                result=app.ensure_lifestyle_prompts(result)
                return app.rebuild_result_artifacts(result)
            queued=generate(connect,row,user['id'],selected_name,selected_sport,Dropbox,app.BASE_DIR,
                app.MOCKUPS_GENERATION_SEMAPHORE,app.build_mockup_final_prompt_items,
                reset_exports=bool(result),finalize=finalize,prepare_first=not ready)
            st.session_state[acknowledgement]=attempt(key,selected_name,selected_sport,row['data']['source']['content_hash'],job=queued['token'])
            st.session_state['product-upload-generation-focus-'+key]=uuid.uuid4().hex
            st.session_state.pop('product-upload-job-error-'+key,None)
        except Exception as error:
            st.session_state[acknowledgement]=attempt(key,selected_name,selected_sport,row['data']['source']['content_hash'],failed=True)
            st.session_state['product-upload-job-error-'+key]=str(error)
    if (from_review and choice and name.strip() and not row['data'].get('mockups_exported')
            and (not row['data'].get('product_gid') or row['data'].get('staff_full_restart')) and not result and not pending and not running
            and not st.session_state.get(acknowledgement)):
        queue_generation(automatic=True)
        pending=JOBS.snapshot(key,user['id'],'generate')
        running=bool(pending and pending['state'] in ('Queued','Running'))
    st.button('Generate mockups',type='primary',key='product-upload-generate-'+key,on_click=queue_generation,
        disabled=running or not name.strip() or not sport or (not ready and not from_review))
    if spec.get('state')=='Ready':
        st.html(markup(*status(st.session_state.get(acknowledgement),pending,
            st.session_state.get('product-upload-job-applied-'+key),result,key,name,sport,row['data']['source']['content_hash'])))
    if st.session_state.get('product-upload-job-error-'+key):st.error(st.session_state['product-upload-job-error-'+key])
    preparing=JOBS.snapshot(key,user['id'],'prepare')
    if not ready and not running:
        if preparing and preparing['state']=='Failed':st.error(preparing['error'])
        elif spec.get('state')=='Failed':st.error(spec.get('reason') or 'Artwork preparation failed. Retry preparation; the original and workflow are retained.')
        else:st.info('Downloading/preparing the original PSD. Generate mockups will be enabled when artwork is ready.')
        if st.button('Retry artwork preparation' if spec.get('state')=='Failed' else 'Prepare artwork',key='product-upload-artwork-retry-'+key,
                     disabled=running or bool(preparing and preparing['state'] in ('Queued','Running'))):
            try:prepare(connect,key,user['id'],Dropbox)
            except Exception as error:st.error(str(error));return
            st.rerun(scope='fragment')
        poll_render(key,user['id'],spec.get('state'))
    elif ready and not running and not result:st.caption('Artwork ready. Generate mockups to continue.')
    from product_upload_recovery import render_recovery
    render_recovery(app,row,user,name,busy=running,has_result=bool(result))
    with st.container(key='product-upload-generation'):
        if pending or (result and st.session_state.get(acknowledgement)):
            poll_generation(app,key,user['id'],name,sport,row['data']['source']['content_hash'],
                            can_autosave=bool(choice and app.os_accounts.can_access_page(user,'Files')))
        if result:
            result['_product_upload_actor_id']=str(user['id'])
            from product_upload_outputs_ui import render_outputs
            render_outputs(app,result,row,user,name)
            # Mount the scroll helper only after completed output components.
            # Progress ticks and failed jobs must not consume the request.
            from product_upload_layout import focus_generation
            focus_generation(st.session_state.get('product-upload-generation-focus-'+key))
