"""Admin-only workbench, intentionally separate from the Companion queue screen."""
from urllib.parse import quote
from uuid import uuid4

import streamlit as st

import mockup_studio as studio
import mockup_studio_prompts as prompts
import psd_directory


def dropbox_url(path, name=''):
    return 'https://www.dropbox.com/home' + quote(path) + ('?preview='+quote(name, safe='') if name else '')


def _brief(mode, texts):
    with st.expander('View the three ChatGPT prompts'):
        for i, (tab, text) in enumerate(zip(st.tabs(prompts.LABELS[mode]), texts, strict=True), 1):
            tab.code(text, language=None, wrap_lines=True)
    st.caption('The PSD stays out of ChatGPT. Photoshop uses the linked original after all three rooms arrive.')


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
        st.caption(job['mode'].upper() + '   /   ' + job['state'].upper())
        st.subheader(job['title'])
        rooms, outputs = len(job['rooms']), len(job['outputs'])
        st.progress((rooms+outputs)/6, text=job['detail'])
        for i, col in enumerate(st.columns(3)):
            with col:
                st.markdown(f"**0{i+1}  ·  {prompts.LABELS[job['mode']][i]}**")
                if i < outputs:
                    st.link_button('Open finished image ↗', dropbox_url(job['folder'], job['outputs'][i]['name']))
                elif i < rooms:
                    st.link_button('View room ↗', dropbox_url(job['folder']+'/Rooms', job['rooms'][i]['name']))
                elif i == rooms:
                    st.caption('Waiting for room')
                else:
                    st.caption('Up next')
        if rooms:
            st.markdown(f"[Open Studio folder ↗]({dropbox_url(job['folder'])})")
        if job['state'] == 'paused':
            st.caption('Resume checks the same step. A new request sends only the missing room again.')
        with st.container(horizontal=True):
            if job['state'] == 'running':
                if st.button('Pause', key='studio_pause'):
                    _change(user, job, 'pause')
            else:
                if st.button('Resume', type='primary', key='studio_resume'):
                    _change(user, job, 'resume')
                if rooms < 3 and job['sent'] and st.button(f'Request room {rooms+1} again'):
                    _change(user, job, 'replace')
                if st.button('End this run'):
                    _change(user, job, 'cancel')
        if job['state'] == 'paused' and rooms < 3 and job['sent']:
            with st.expander('Already have the missing room?'):
                room = st.file_uploader(f'Original black-frame room {rooms+1}', type=['png','jpg','jpeg','webp'],
                                        key='studio_file_'+job['version'])
                if room and st.button('Save room and continue'):
                    try:
                        studio.attach_room(user, job, room.getvalue())
                    except ValueError as error:
                        st.warning(str(error))
                    else:
                        st.rerun()
        st.caption('Pausing stops subsequent steps. A request already in progress may finish.')
        _brief(job['mode'], job['prompts'])


def _picker(user, last):
    from ads_companion_quick_add import records
    from psd_mapping_store import STORE
    items = records(user)
    mappings = STORE.read()
    choices = {psd_directory.product_id(r['row']): r for r in items
               if psd_directory.link(r['row'], mappings)}
    left, right = st.columns([2, 1])
    pid = left.selectbox('Edition Ops product', list(choices), index=None,
                         placeholder='Search products with a linked PSD',
                         format_func=lambda key: choices[key]['label'], key='studio_product')
    mode = right.selectbox('Room style', list(prompts.LABELS), key='studio_mode')
    if not pid:
        st.caption('Only products with a verified PSD appear here.')
        if st.button('Refresh products'):
            records(user, refresh=True)
            st.rerun()
        return
    source = mappings[pid]
    path = source.get('path', '')
    parent, _, name = path.rpartition('/')
    target = dropbox_url(parent, name) if parent and name else psd_directory.link(choices[pid]['row'], mappings)
    st.link_button('Open linked PSD  ·  ' + (name or 'Edition Ops'), target, icon=':material/open_in_new:')
    portrait = st.checkbox('Portrait frame', help='Default is the 87 × 62 cm landscape frame.')
    review = st.checkbox('Check every frame on the desktop before Photoshop placement',
                         help='A corner editor opens on the paired desktop. Otherwise only uncertain frames need review.')
    key = (pid, mode, portrait)
    previous = st.session_state.get('studio_draw')
    if not previous or previous[0] != key or last.get('id') == previous[1]:
        seed = uuid4().hex
        previous = (key, seed, prompts.build(choices[pid], mode, seed, portrait))
        st.session_state['studio_draw'] = previous
    _, seed, texts = previous
    st.markdown('  ·  '.join(f'**0{i}**  {name}' for i, name in enumerate(prompts.LABELS[mode], 1)))
    _brief(mode, texts)
    with st.container(horizontal=True):
        if st.button('Generate 3 rooms', type='primary', icon=':material/auto_awesome:'):
            with st.spinner('Verifying the linked Dropbox master…'):
                studio.start(user, pid, mode, seed, texts, portrait, review, last.get('version'),
                             expected_master=source['dropbox_file_id'])
            st.rerun()
        if st.button('Shuffle scenes'):
            st.session_state.pop('studio_draw', None)
            st.rerun()


def render_page(user):
    studio.admin(user)
    st.subheader('Mockup Studio   :blue-badge[BETA]')
    st.caption('Three rooms  /  Photoshop Distort + Lighten  /  Dropbox only. No ads or products are published.')
    try:
        job = studio.current(user)
        if job.get('state') in ('running', 'paused'):
            _monitor(user)
            return
        if job:
            with st.container(border=True):
                st.markdown('**Last set**  ·  ' + job['title'])
                st.caption(job['detail'])
                if job['rooms']:
                    st.link_button('Open in Dropbox ↗', dropbox_url(job['folder']))
        with st.container(border=True):
            _picker(user, job)
    except ValueError as error:
        st.warning(str(error))
    except Exception as error:
        import logging
        logging.getLogger(__name__).warning('studio_page_failure type=%s', type(error).__name__)
        st.warning('Could not load Studio. Check the Edition Ops and Dropbox connections and refresh.')
