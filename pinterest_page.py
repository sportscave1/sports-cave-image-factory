"""Owner-only Pinterest workspace. No credentials enter Streamlit session state."""
import streamlit as st

import pinterest_api as api
import pinterest_queue as queue


def mapping_panel(info, boards):
    generation = info['generation']
    saved = info['mapping']
    st.subheader('Sport boards')
    st.caption('Only mapped sports can publish. Journal posts with ambiguous tags stop for review.')
    if saved:
        st.table([{'Sport': s, 'Board': boards.get(b, 'Unavailable')} for s, b in sorted(saved.items())])
    sport, board, action = st.columns([2, 3, 1.2], vertical_alignment='bottom')
    choice = sport.selectbox('Sport', queue.SPORTS)
    options = [''] + list(boards)
    current = saved.get(choice, '')
    selected = board.selectbox('Pinterest board', options, index=options.index(current) if current in options else 0,
                               format_func=lambda b: boards.get(b, 'No board'), key='pin-map-' + generation + choice)
    if action.button('Save mapping', disabled=selected == current, width='stretch'):
        updated = dict(saved)
        if selected:
            updated[choice] = selected
        else:
            updated.pop(choice, None)
        queue.save_mapping(generation, updated, bool(updated and info['enabled']))
        st.rerun()
    if info['mode'] == 'standard':
        if st.button('Pause publishing' if info['enabled'] else 'Enable automatic publishing for new Journal posts',
                     disabled=not saved):
            queue.save_mapping(generation, saved, not info['enabled'])
            st.rerun()


def trial_panel(info, boards, history):
    st.subheader('Trial Pin')
    trial = next((row for row in history if row['mode'] == 'trial' and not row.get('journal_test')), None)
    if trial and trial['status'] != 'failed':
        if trial['status'] == 'published':
            st.success('Trial Pin created. Check the image and destination on Pinterest.')
            st.link_button('View Trial Pin', trial['pin_url'])
        else:
            st.info('Trial Pin · ' + trial['status'] + ' · Refresh for updates.')
        return
    if not info['mapping']:
        st.info('Map the sport of a published Journal article to preview your test.')
        return
    items = {item['article']: item for item in queue.candidates()}
    if not items:
        st.info('No eligible SEO Companion Journal posts yet.')
        return
    selected = st.selectbox('Published Journal article', list(items),
                            format_func=lambda i: items[i]['title'], index=None)
    if not selected:
        return
    item = items[selected]
    manual = st.selectbox('Sandbox sport for articles without a single verified tag', sorted(info['mapping']),
                          index=None, placeholder='Use article or edition tags', key='pin-sport-' + selected)
    if st.button('Preview Trial Pin'):
        sport, payload = queue.prepare(item, info['mapping'], trial_sport=manual)
        st.session_state['pinterest-preview'] = (info['generation'], selected, sport, payload)
    previous = st.session_state.get('pinterest-preview')
    if not previous or previous[:2] != (info['generation'], selected):
        return
    _, _, sport, payload = previous
    if manual and manual != sport:
        st.warning('The verified sport differs from your selection. Check the article and sport.')
        return
    if payload['board_id'] != info['mapping'].get(sport) or payload['board_id'] not in boards:
        return
    with st.container(border=True):
        image, details = st.columns([1, 2])
        image.image(payload['media_source']['url'], width='stretch')
        with details:
            st.caption(sport + '  /  ' + boards[payload['board_id']])
            st.subheader(payload['title'])
            st.text(payload['description'])
            st.text('Alt text · ' + payload['alt_text'])
            st.link_button('Check tracked destination', payload['link'])
            if st.button('Send one Sandbox Pin', type='primary'):
                queue.test_pin(info['generation'], item, [sport, payload])
                st.session_state.pop('pinterest-preview', None)
                st.rerun()


def connection(info, env, history):
    generation = info['generation']
    active = generation and info['mode'] == env
    st.subheader('Pinterest · Sports Cave Journal')
    label = 'Trial · Sandbox' if env == 'trial' else 'Standard'
    state = 'Connected' if active and not info['attention'] else 'Reconnect required' if generation else 'Disconnected'
    automatic = active and info['enabled'] and env == 'standard'
    st.caption(f"{state}  /  {label}  /  Automatic publishing {'on' if automatic else 'off'}")
    if env == 'trial':
        st.info('The test is visible only in Sandbox. Automatic publishing stays off until Standard access and your test confirmation.')
    if not api.configured():
        st.warning('Pinterest configuration is incomplete. Check the backend settings and redirect URI.')
    connect, refresh, remove = st.columns(3)
    connect.link_button('Reconnect Pinterest' if generation else 'Connect Pinterest',
                        api.ORIGIN + api.ROOT + 'connect', disabled=not api.configured(), width='stretch')
    if remove.button('Disconnect', disabled=not generation, width='stretch'):
        api.disconnect(generation)
        st.session_state.pop('pinterest-preview', None)
        st.session_state.pop('pinterest-boards', None)
        st.rerun()
    if not active or not api.configured():
        st.caption('Register this exact redirect URI in Pinterest before connecting.')
        st.code(api.REDIRECT, language=None)
        return
    cache = st.session_state.get('pinterest-boards', {})
    if refresh.button('Test connection', width='stretch') or cache.get('generation') != generation:
        st.session_state.pop('pinterest-boards', None)
        cache = dict(generation=generation, boards=api.boards(generation))
        st.session_state['pinterest-boards'] = cache
    boards = cache['boards']
    st.caption(f'Board access verified · {len(boards)} available')
    if not boards:
        if env == 'trial':
            st.info('Sandbox needs a separate test board. Board creation requires one additional permission.')
            if not info['board_write']:
                st.link_button('Authorize Sandbox board creation', api.ORIGIN + api.ROOT + 'connect?create=1')
            elif st.button('Create Journal test board'):
                api.create_test_board(generation)
                st.session_state.pop('pinterest-boards', None)
                st.rerun()
        return
    for item in history:
        if item['status'] == 'review' and item['mode'] == env and item.get('board') in boards:
            if st.button('Check board for ' + item['title'], key='pin-recover-' + item['article']):
                queue.reconcile(generation, item)
                st.rerun()
    mapping_panel(info, boards)
    if env == 'trial':
        trial_panel(info, boards, history)


def render(user, result=None):
    if not api.permitted(user):
        st.info('The reporting owner manages Pinterest connections and publishing.')
        return
    if result == 'attention':
        st.warning('Pinterest authorization did not finish. Check the redirect URI and sign in again.')
    try:
        info, env, history = queue.dashboard()
    except Exception:
        st.warning('Pinterest history is unavailable. Refresh to retry.')
        return
    try:
        connection(info, env, history)
    except api.Problem as exc:
        st.warning(str(exc))
    except Exception:
        st.warning('Could not complete the Pinterest check. Verify your connection and refresh.')
    st.divider()
    st.subheader('Publishing history')
    if not history:
        st.caption('Your Trial Pin and future Journal Pins will appear here.')
        return
    st.caption('Latest 50 · Standard Pin metrics cover the last 30 days and update daily. Blank means unavailable.')
    rows = []
    for item in history:
        metrics = item.get('metrics', {})
        rows.append({'Created (UTC)': item['created'][:16].replace('T', ' '), 'Article': item['title'],
                     'Access': item['mode'], 'Status': item['status'], 'Sport': item.get('sport'),
                     'Board ID': item.get('board'), 'Pin ID': item.get('pin_id'), 'Pin': item.get('pin_url'),
                     'Destination': item.get('link'), 'Product tag': item.get('tag_status'),
                     'Product Pin ID': item.get('product_pin_id'),
                     'Impressions': metrics.get('IMPRESSION'), 'Saves': metrics.get('SAVE'),
                     'Outbound clicks': metrics.get('OUTBOUND_CLICK'), 'Checked': item.get('measured'),
                     'Details': item.get('note')})
    st.dataframe(rows, hide_index=True, width='stretch',
                 column_config={'Pin': st.column_config.LinkColumn(display_text='Open Pin'),
                                'Destination': st.column_config.LinkColumn(display_text='Check link')})
