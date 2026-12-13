"""Admin-only workbench, intentionally separate from the Companion queue screen."""
from urllib.parse import quote
from uuid import uuid4

import streamlit as st

import mockup_studio as studio
import psd_directory


def dropbox_url(path):
    return 'https://www.dropbox.com/home' + quote(path)


def _change(user, job, action):
    try:
        studio.control(user, job, action)
    except ValueError as error:
        st.warning(str(error))
    st.rerun()


@st.fragment(run_every='6s')
def _monitor(user):
    job = studio.current(user)
    if job.get('state') not in ('running', 'paused'):
        st.rerun()
    with st.container(border=True):
        st.markdown('**' + job['title'] + '**')
        rooms, outputs = len(job['rooms']), len(job['outputs'])
        st.progress((rooms + outputs) / 6, text=job['detail'])
        if job['state'] == 'running':
            if st.button('Pause', key='studio_pause'):
                _change(user, job, 'pause')
            return
        with st.container(horizontal=True):
            if st.button('Resume', type='primary', key='studio_resume'):
                _change(user, job, 'resume')
            if st.button('End run'):
                _change(user, job, 'cancel')
        if rooms < 3 and job['sent']:
            with st.expander('Recover missing room'):
                if st.button(f'Request room {rooms+1} again'):
                    _change(user, job, 'replace')
                room = st.file_uploader(f'Original black-frame room {rooms+1}', type=['png','jpg','jpeg','webp'],
                                        key='studio_file_'+job['version'])
                if room and st.button('Save room and continue'):
                    try:
                        studio.attach_room(user, job, room.getvalue())
                    except ValueError as error:
                        st.warning(str(error))
                    else:
                        st.rerun()


def _picker(user, last):
    from ads_companion_quick_add import records
    from psd_mapping_store import STORE
    items = records(user)
    mappings = STORE.read()
    choices = {psd_directory.product_id(r['row']): r for r in items
               if psd_directory.link(r['row'], mappings)}
    if not choices:
        st.info('Link a PSD in Edition Ops to create mockups.')
        return
    pid = st.selectbox('Product', list(choices), index=None, placeholder='Search products',
                       format_func=lambda key: choices[key]['label'], key='studio_product')
    if st.button('Create 3 mockups', type='primary', disabled=not pid):
        with st.spinner('Checking artwork...'):
            studio.start(user, pid, choices[pid], uuid4().hex, last.get('version'),
                         expected_master=mappings[pid]['dropbox_file_id'])
        st.rerun()


def render_page(user):
    studio.admin(user)
    st.subheader('Mockup Studio')
    try:
        job = studio.current(user)
        if job.get('state') in ('running', 'paused'):
            _monitor(user)
            return
        _picker(user, job)
        if job and job.get('rooms'):
            st.divider()
            st.caption(job['title'])
            st.link_button('Open mockups in Dropbox' if job['state'] == 'complete' else 'Open saved files',
                           dropbox_url(job['folder']))
    except ValueError as error:
        st.warning(str(error))
    except Exception as error:
        import logging
        logging.getLogger(__name__).warning('studio_page_failure type=%s', type(error).__name__)
        st.warning('Could not load Studio. Check the Edition Ops and Dropbox connections and refresh.')
