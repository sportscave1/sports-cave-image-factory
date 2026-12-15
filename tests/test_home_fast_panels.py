from datetime import date
from threading import Event, Timer
from time import perf_counter, sleep
from streamlit.testing.v1 import AppTest
from display_snapshot import Snapshots
import home_fast


SCRIPT = '''
import streamlit as st
from datetime import date
import home_fast
st.title('Home fixture')
st.session_state['full_runs'] = st.session_state.get('full_runs', 0) + 1
st.session_state['sports_cave_current_user'] = {'id':'fixture','role':'worker'}
home_fast.panel(st, {'id':'fixture','role':'worker'}, date(2026,11,18), 'Saved brief',
                home_fast.fixture_loader, lambda data: st.write(data['text']))
st.button('Navigation remains usable')
'''


def test_cold_home_snapshot_is_shown_in_first_run_without_completion_rerun(monkeypatch):
    cache = Snapshots(workers=1)
    release = Event()
    monkeypatch.setattr(home_fast, 'SNAPSHOTS', cache)
    def load():
        assert release.wait(3)
        return {'text': 'Published synthetic brief'}
    monkeypatch.setattr(home_fast, 'fixture_loader', load, raising=False)
    timer = Timer(.1, release.set)
    timer.start()
    try:
        app = AppTest.from_string(SCRIPT).run(timeout=3)
        assert not app.exception
        assert app.button[0].label == 'Navigation remains usable'
        assert 'Published synthetic brief' in [node.value for node in app.markdown]
        assert app.session_state['full_runs'] == 1
        assert app.button[0].label == 'Navigation remains usable'
    finally:
        release.set()
        timer.join()
        cache.close()


def test_saved_home_renders_without_storage_calls(monkeypatch):
    cache = Snapshots(workers=1)
    monkeypatch.setattr(home_fast, 'SNAPSHOTS', cache)
    key = (home_fast.user_scope({'id':'fixture','role':'worker'}), '2026-11-18', 'Saved brief')
    try:
        cache.read(key, lambda: {'text':'Already saved'})
        end = perf_counter()+2
        while cache.rows[key]['loading'] and perf_counter() < end:
            sleep(.005)
        def forbidden():
            raise AssertionError('Warm Home must not query storage')
        monkeypatch.setattr(home_fast, 'fixture_loader', forbidden, raising=False)
        app = AppTest.from_string(SCRIPT).run(timeout=3)
        assert not app.exception
        assert 'Already saved' in [node.value for node in app.markdown]
    finally:
        cache.close()


def test_home_panel_native_widgets_belong_to_the_fragment(monkeypatch):
    cache=Snapshots(workers=1)
    monkeypatch.setattr(home_fast,'SNAPSHOTS',cache)
    key=(home_fast.user_scope({'id':'fixture','role':'worker'}),'2026-11-18','Saved brief')
    try:
        cache.read(key,lambda:{'text':'Saved'})
        assert cache.wait(key,1)
        monkeypatch.setattr(home_fast,'fixture_loader',lambda:{'text':'Saved'},raising=False)
        script=SCRIPT.replace("lambda data: st.write(data['text'])",
                              "lambda data: st.button('Panel control',key='panel-control')")
        app=AppTest.from_string(script).run(timeout=3)
        assert not app.exception
        assert {button.label for button in app.button}=={'Panel control','Navigation remains usable'}
    finally:
        cache.close()

def test_sports_replays_unchanged_brief_and_recovers_without_full_rerun(monkeypatch):
    from contextlib import nullcontext
    from unittest.mock import Mock
    import home_sports_morning_brief as brief

    user = {'id': 'fixture'}
    today = date(2026, 11, 18)
    now = [0]
    cache = Snapshots(workers=2, clock=lambda: now[0])
    archive = Snapshots(workers=1)
    monkeypatch.setattr(home_fast, 'SNAPSHOTS', cache)
    monkeypatch.setattr(home_fast, 'SPORTS_ARCHIVE', archive)
    key = (home_fast.user_scope(user), str(today), 'Sports Updates')
    release = Event()
    saved = dict(date=str(today), recommendations=[dict(title='Final', recommendation='Fixture', links=[])])
    source = Mock(side_effect=[TimeoutError(), saved, {'invalid': True}])
    monkeypatch.setattr(brief, 'get_app_setting', source)
    render = Mock()
    monkeypatch.setattr(brief, 'render', render)
    monkeypatch.setattr(home_fast, 'sports_history', lambda _: release.wait(3) and [{'date': 'past'}])
    monkeypatch.setattr(home_fast, 'sports_statuses', lambda _: release.wait(3) and {'job': 'Ready'})
    st = Mock(session_state={'sports_cave_current_user': user})
    st.empty.return_value.container.side_effect = nullcontext
    ticks = []
    def register(fn):
        ticks.append(fn)
        return fn
    st.fragment.return_value = register
    try:
        home_fast.sports_panel(st, user, today)
        st.fragment.assert_called_once_with(run_every=5, parallel=True)
        tick, = ticks
        assert cache.wait(key, 1)
        tick()
        assert 'automatically' in st.empty.return_value.caption.call_args.args[0]
        assert source.call_count == 1
        now[0] = 6
        tick()
        assert cache.wait(key, 1)
        tick()
        assert render.call_args.kwargs['snapshot'] == dict(saved=saved, editions=[], statuses=None, ad_picks=[])
        release.set()
        assert archive.wait(key, 1)
        assert cache.wait((*key[:2], str(today), key[-1]), 1)
        tick()
        assert render.call_args.kwargs['snapshot']['statuses'] == {'job': 'Ready'}
        assert render.call_args.kwargs['snapshot']['editions'] == [{'date': 'past'}]
        now[0] = 37
        tick()
        assert cache.wait(key, 1)
        tick()
        assert source.call_count == 3
        assert render.call_count == 4
        last = render.call_args
        tick()
        assert render.call_count == 5 and render.call_args == last
        assert 'refreshing' in st.empty.return_value.caption.call_args.args[0]
        st.button.assert_not_called()
        st.rerun.assert_not_called()
        st.session_state['sports_cave_current_user'] = {'id': 'other'}
        now[0] = 90
        tick()
        assert source.call_count == 3
    finally:
        release.set()
        cache.close()
        archive.close()


def test_slow_sports_read_does_not_hold_home_or_offer_retry(monkeypatch):
    cache = Snapshots(workers=1)
    release = Event()
    monkeypatch.setattr(home_fast, 'SNAPSHOTS', cache)
    monkeypatch.setattr(home_fast, 'sports_history', lambda _: [])
    monkeypatch.setattr(home_fast, 'sports_ads', lambda _: [])
    monkeypatch.setattr(home_fast, 'sports_data', lambda _: release.wait(4) and dict(saved=None))
    script = SCRIPT[:SCRIPT.index('home_fast.panel')] + """
home_fast.sports_panel(st, st.session_state['sports_cave_current_user'], date(2026,11,18))
st.button('Navigation remains usable')
"""
    try:
        app = AppTest.from_string(script).run(timeout=2)
        assert not app.exception
        assert [button.label for button in app.button] == ['Navigation remains usable']
        assert any('loading' in caption.value for caption in app.caption)
    finally:
        release.set()
        cache.close()
