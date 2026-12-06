"""Offline shutdown, unspent preflight and supplier POST boundary regressions."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime,timezone,timedelta
import json
import pytest
import prodigi_preparation as prep
import prodigi_submission as submit
import prodigi_submission_recovery as recovery
import prodigi_dashboard_qa as qa
import prodigi_order_group as group
from test_prodigi_order_group import pair
from test_prodigi_preparation import store
from test_auto_editions_jobs import database


def write(value):
    with prep.connect() as conn,conn.cursor() as q:prep.save(q,value)


def fence():
    with prep.connect() as conn,conn.cursor() as q:
        q.execute("SELECT value FROM app_settings WHERE key='prodigi_submit_order:99'")
        return q.fetchone()['value']


def seed(pair,monkeypatch,*,legacy=False,expire=True):
    monkeypatch.setenv('SPORTS_CAVE_PRODIGI_FULL_QA_ACCEPTED','true')
    monkeypatch.setattr(prep,'require_user',lambda _:None)
    monkeypatch.setattr(recovery,'READ_DELAY',0)
    with monkeypatch.context() as patch:
        patch.setattr(submit,'run',lambda value,*a,**k:value)
        patch.setattr(group,'publish',lambda _:None)
        submit.tick()
    old=(datetime.now(timezone.utc)-timedelta(minutes=20)).isoformat()
    for aid in (1,2):
        value=prep.read(aid);receipt=value['submission']
        if expire:receipt.update(intent_at=old,lease_until=old)
        if legacy:
            for key in ('policy','claim_id','phase'):receipt.pop(key,None)
        write(value)
    if legacy:
        saved=fence();saved.pop('claim_id',None)
        with prep.connect() as conn,conn.cursor() as q:
            q.execute("UPDATE app_settings SET value=%s::jsonb WHERE key='prodigi_submit_order:99'",(json.dumps(saved),))
    return prep.read(1)['submission']['intent_at']


def refresh_qa(pair,monkeypatch):
    p=pair[2]
    for aid in (1,2):qa.enqueue(prep.read(aid),p,prep.resolve,write)
    finish_qa(pair,monkeypatch)


def finish_qa(pair,monkeypatch):
    import prodigi_browser as browser
    from test_prodigi_dashboard_qa import options,inserts
    p=pair[2]
    monkeypatch.setattr(browser,'context',lambda _:(p,prep.resolve,None,False))
    monkeypatch.setattr(qa,'identity_proof',lambda _:True)
    plan=qa.claim(tax_supported=True,exact_item_supported=True,batch_supported=True)
    qa.permit(plan['key'],plan['token'],dict(options=options(),current='standard',target='budget'))
    p.data['shippingMethod']='Budget'
    evidence=dict(items=[dict(**row,quality='Excellent') for row in plan['items']],tax_collected=None,
                  shipping=dict(options=options(),selected='budget'),inserts=inserts())
    assert qa.finish(plan['key'],plan['token'],evidence)['status']=='Ready for manual payment'


@pytest.mark.parametrize('legacy',[False,True])
def test_review_retains_one_order_fence_requires_new_qa_and_spends_one_post_permit(pair,monkeypatch,legacy):
    intent=seed(pair,monkeypatch,legacy=legacy)
    old=fence();p=pair[2]
    if legacy:
        with pytest.raises(ValueError):recovery.recover({'id':'owner'},1,expected_intent=intent)
    identifier=recovery.recover({'id':'owner'},1,expected_intent=intent,allow_legacy=legacy)
    assert fence()['allocation_id']==old['allocation_id'] and fence()['retry']['id']==identifier
    for aid in (1,2):
        value=prep.read(aid)
        assert value['status']==qa.WAITING and not value.get('submission')
        assert value['browser']['verified'] and value['submission_history'][-1]['receipt']['intent_at']==intent
    assert not p.submits
    refresh_qa(pair,monkeypatch)
    original=p.submit
    def post(oid):
        assert fence().get('attempted_at')
        for aid in (1,2):
            receipt=prep.read(aid)['submission']
            assert receipt['phase']=='posting' and receipt['attempted_at']
            assert receipt['recovery_id']==identifier
        original(oid)
    p.submit=post
    submit.tick();submit.tick()
    assert p.submits==['99'] and prep.read(1)['status']==prep.read(2)['status']=='Submitted'
    assert not fence().get('retry')


def test_only_new_provably_unspent_protocol_enters_automatic_recovery(pair,monkeypatch):
    seed(pair,monkeypatch)
    import os_accounts
    monkeypatch.setattr(os_accounts.PostgresAccountStore,'get_user',lambda *_:{'id':'owner'})
    assert recovery.recover_unspent() is True
    assert not pair[2].submits and prep.read(1)['status']==qa.WAITING


def test_old_unmarked_intent_never_enters_automatic_recovery(pair,monkeypatch):
    seed(pair,monkeypatch,legacy=True)
    before={aid:prep.read(aid) for aid in (1,2)}
    assert recovery.recover_unspent() is False
    assert {aid:prep.read(aid) for aid in (1,2)}==before and not pair[2].submits


def test_failed_preflight_read_backs_off_without_spending_or_clearing_its_fence(pair,monkeypatch):
    seed(pair,monkeypatch);old=fence();calls=[]
    import os_accounts
    monkeypatch.setattr(os_accounts.PostgresAccountStore,'get_user',lambda *_:{'id':'owner'})
    def unavailable(_):
        calls.append(True);raise RuntimeError('Synthetic temporary read failure')
    pair[2].order=unavailable
    assert recovery.recover_unspent() is False
    current=prep.read(1)
    assert current['submission']['phase']=='preflight' and not current['submission'].get('attempted_at')
    assert datetime.fromisoformat(current['submission_preflight_retry_after'])>datetime.now(timezone.utc)
    assert recovery.recover_unspent() is False and calls==[True] and fence()==old


@pytest.mark.parametrize('case',['active','spent','accepted','hidden','source','quantity','asset','settings','fence','second_read','refund'])
def test_recovery_refuses_live_spent_changed_or_unowned_work(pair,monkeypatch,case):
    intent=seed(pair,monkeypatch);p=pair[2]
    value=prep.read(1)
    if case=='active':value['submission']['lease_until']=(datetime.now(timezone.utc)+timedelta(minutes=1)).isoformat();write(value)
    if case=='spent':value['submission'].update(phase='posting',attempted_at=prep.now());write(value)
    if case=='accepted':p.data['status']='paused'
    if case=='hidden':value['hidden']=True;write(value)
    if case=='source':
        original=prep.resolve
        def changed(aid):
            snap=original(aid);snap['number']=99;return snap
        monkeypatch.setattr(prep,'resolve',changed)
    if case=='quantity':p.data['items'][0]['quantity']=2
    if case=='asset':p.data['items'][0]['assets'][0]['url']='https://fixture/changed'
    if case=='settings':monkeypatch.setattr(submit,'setting',lambda:{'enabled':False})
    if case=='fence':
        saved=fence();saved['attempted_at']=prep.now()
        with prep.connect() as conn,conn.cursor() as q:q.execute("UPDATE app_settings SET value=%s::jsonb WHERE key='prodigi_submit_order:99'",(json.dumps(saved),))
    if case=='second_read':
        original=p.order;calls=[]
        def changed(oid):
            calls.append(oid)
            if len(calls)>1:p.data['recipient']['address']['line1']='Changed synthetic address'
            return original(oid)
        p.order=changed
    if case=='refund':monkeypatch.setattr(prep,'resolve',lambda _:(_ for _ in ()).throw(ValueError('Refunded synthetic order')))
    before={aid:prep.read(aid) for aid in (1,2)};old=fence()
    with pytest.raises((ValueError,PermissionError)):recovery.recover({'id':'owner'},1,expected_intent=intent)
    assert {aid:prep.read(aid) for aid in (1,2)}==before and fence()==old
    assert not p.submits and not p.writes


def test_retired_worker_cannot_post_or_restore_its_archived_intent(pair,monkeypatch):
    intent=seed(pair,monkeypatch);old=prep.read(1);p=pair[2]
    recovery.recover({'id':'owner'},1,expected_intent=intent)
    expected={aid:prep.read(aid) for aid in (1,2)}
    submit.run(old,p,prep.resolve,submit._save,may_post=True,authorisation=pair[3],before_post=recovery.mark_post)
    group.publish(old)
    assert {aid:prep.read(aid) for aid in (1,2)}==expected and not p.submits


@pytest.mark.parametrize('legacy',[False,True])
def test_group_readback_started_before_recovery_cannot_restore_stale_siblings(pair,monkeypatch,legacy):
    intent=seed(pair,monkeypatch,legacy=legacy);old=prep.read(1)
    with prep.connect() as conn,conn.cursor() as q:cursor_type=type(q)
    original=cursor_type.fetchall;captured={}
    def after_read(q):
        rows=original(q)
        if not captured:
            captured['started']=True
            recovery.recover({'id':'owner'},1,expected_intent=intent,allow_legacy=legacy)
            captured['expected']={aid:prep.read(aid) for aid in (1,2)}
        return rows
    monkeypatch.setattr(cursor_type,'fetchall',after_read)
    group.publish(old)
    assert {aid:prep.read(aid) for aid in (1,2)}==captured['expected']
    assert not pair[2].submits


@pytest.mark.parametrize('field',['intent_at','actor'])
def test_legacy_group_readback_must_match_the_exact_sibling_intent(pair,monkeypatch,field):
    seed(pair,monkeypatch,legacy=True);old=prep.read(1);unit=prep.read(2)
    unit['submission'][field]='another-intent-or-owner';write(unit)
    before=prep.read(2)
    group.publish(old)
    assert prep.read(2)==before and not pair[2].submits


@pytest.mark.parametrize('change',['qa','hidden','reset'])
def test_preparation_read_started_before_batch_claim_cannot_erase_qa_ownership(pair,monkeypatch,change):
    import prodigi_browser as browser
    monkeypatch.setenv('SPORTS_CAVE_PRODIGI_FULL_QA_ACCEPTED','true')
    monkeypatch.setattr(browser,'context',lambda _:(pair[2],prep.resolve,None,False))
    for aid in (1,2):
        unit=prep.read(aid);unit.pop('dashboard_qa',None)
        unit['status']='Checking QA' if aid==1 else qa.WAITING;write(unit)
    original=qa.enqueue;captured={}
    def enqueue(value,provider,resolver,persist):
        def after_claim(value):
            if change=='qa':
                captured['plan']=qa.claim(tax_supported=True,exact_item_supported=True,batch_supported=True)
            else:
                unit=prep.read(1)
                if change=='hidden':unit['hidden']=True
                if change=='reset':unit.update(status='Awaiting browser upload',fingerprint='0'*64)
                write(unit)
            captured['values']={aid:prep.read(aid) for aid in (1,2)}
            persist(value)
        return original(value,provider,resolver,after_claim)
    monkeypatch.setattr(qa,'enqueue',enqueue)
    prep.tick()
    if change=='qa':assert captured['plan'] and all(v['status']==qa.ACTIVE for v in captured['values'].values())
    assert {aid:prep.read(aid) for aid in (1,2)}==captured['values']
    assert not pair[2].submits and not pair[2].writes


def test_manual_recheck_preserves_a_qa_claim_that_advanced_after_its_read(pair,monkeypatch):
    import prodigi_browser as browser
    monkeypatch.setenv('SPORTS_CAVE_PRODIGI_FULL_QA_ACCEPTED','true')
    monkeypatch.setattr(browser,'context',lambda _:(pair[2],prep.resolve,None,False))
    for aid in (1,2):
        unit=prep.read(aid);unit.pop('dashboard_qa',None)
        unit['status']='Checking QA' if aid==1 else qa.WAITING;write(unit)
    captured={}
    def after_read(_):
        captured['plan']=qa.claim(tax_supported=True,exact_item_supported=True,batch_supported=True)
        captured['values']={aid:prep.read(aid) for aid in (1,2)}
    monkeypatch.setattr(prep,'restore_missing_recipient',after_read)
    prep.reconcile({'id':'owner'},1)
    assert captured['plan']
    assert {aid:prep.read(aid) for aid in (1,2)}==captured['values']
    assert not pair[2].submits and not pair[2].writes


def review_record(identifier):
    with prep.connect() as conn,conn.cursor() as q:
        q.execute('SELECT value FROM app_settings WHERE key=%s',('prodigi_submission_recovery:99:'+identifier,))
        return q.fetchone()['value']


def expired_partial_qa(pair,monkeypatch):
    import prodigi_browser as browser
    intent=seed(pair,monkeypatch,legacy=True)
    identifier=recovery.recover({'id':'owner'},1,expected_intent=intent,allow_legacy=True)
    marker=dict(fence()['retry'],expires_at='2020-01-01T00:00:00+00:00')
    for aid in (1,2):
        unit=prep.read(aid);unit['submission_retry']=marker;write(unit)
    saved=fence();saved['retry']=marker;record=review_record(identifier);record['marker']=marker
    with prep.connect() as conn,conn.cursor() as q:
        q.execute("UPDATE app_settings SET value=%s::jsonb WHERE key='prodigi_submit_order:99'",(json.dumps(saved),))
        q.execute('UPDATE app_settings SET value=%s::jsonb WHERE key=%s',(json.dumps(record),'prodigi_submission_recovery:99:'+identifier))
    monkeypatch.setattr(browser,'context',lambda _:(pair[2],prep.resolve,None,False))
    earlier=prep.read(2)
    plan=qa.claim(tax_supported=True,exact_item_supported=True,batch_supported=True)
    assert plan
    for aid in (1,2):
        unit=prep.read(aid);unit['dashboard_qa']['claimed_at']='2020-01-01T00:00:00+00:00';write(unit)
    write(earlier)  # The old preparation worker erased one unstarted batch row.
    return identifier,plan,marker


def test_explicit_fresh_review_retires_only_unspent_qa_and_renews_the_same_fence(pair,monkeypatch):
    identifier,old_plan,old_marker=expired_partial_qa(pair,monkeypatch)
    assert recovery.refresh_review({'id':'owner'},1,recovery_id=identifier)==identifier
    current=fence();record=review_record(identifier)
    assert current['allocation_id']==1 and current['retry']['id']==identifier
    assert datetime.fromisoformat(current['retry']['expires_at'])>datetime.now(timezone.utc)
    assert record['previous_markers']==[old_marker] and record['refreshed']==1
    for aid in (1,2):
        unit=prep.read(aid)
        assert unit['status']==qa.WAITING and unit['submission_retry']==current['retry']
        assert not unit.get('dashboard_qa') and not unit.get('submission')
        assert len(unit['submission_history'])==1 and unit['browser']['verified']
    with pytest.raises((ValueError,PermissionError)):qa.permit(old_plan['key'],old_plan['token'],{})
    assert not pair[2].writes and not pair[2].submits
    finish_qa(pair,monkeypatch)  # Direct admission needs no idle preparation pass.
    submit.tick();submit.tick()
    assert pair[2].submits==['99'] and prep.read(1)['status']==prep.read(2)['status']=='Submitted'
    assert fence()['attempted_at'] and fence()['recovered_from']==identifier


def test_disabled_full_qa_never_directly_admits_submission_recovery(pair,monkeypatch):
    intent=seed(pair,monkeypatch,legacy=True)
    monkeypatch.setenv('SPORTS_CAVE_PRODIGI_FULL_QA_ACCEPTED','false')
    before={aid:prep.read(aid) for aid in (1,2)};old=fence()
    with pytest.raises(ValueError):recovery.recover({'id':'owner'},1,expected_intent=intent,allow_legacy=True)
    assert {aid:prep.read(aid) for aid in (1,2)}==before and fence()==old
    assert not pair[2].submits and not pair[2].writes


@pytest.mark.parametrize('case',['post_spent','qa_spent','qa_unsettled','qa_batch','source','asset','accepted','charges','shipments','issues','actor','hidden','certificate','unknown_review','history','settings','second_read','submission','qa_disabled'])
def test_fresh_review_refuses_spent_changed_or_unsettled_work(pair,monkeypatch,case):
    identifier,_,_=expired_partial_qa(pair,monkeypatch);p=pair[2];user={'id':'owner'}
    if case=='post_spent':
        saved=fence();saved['attempted_at']=prep.now()
        with prep.connect() as conn,conn.cursor() as q:q.execute("UPDATE app_settings SET value=%s::jsonb WHERE key='prodigi_submit_order:99'",(json.dumps(saved),))
    if case in ('qa_spent','qa_unsettled','qa_batch','hidden','certificate','submission'):
        unit=prep.read(1)
        if case=='qa_spent':unit['dashboard_qa']['started']=True
        if case=='qa_unsettled':unit['dashboard_qa']['claimed_at']=prep.now()
        if case=='qa_batch':unit['dashboard_qa']['batch']=[1]
        if case=='hidden':unit['hidden']=True
        if case=='certificate':unit['certificate_url']='https://fixture/certificate.pdf'
        if case=='submission':unit['submission']={'confirmed':True,'attempted_at':prep.now()}
        write(unit)
    if case=='unknown_review':
        unit=prep.read(2);unit.update(status='Needs review',message='Unrelated synthetic owner review.');write(unit)
    if case=='source':
        original=prep.resolve
        def changed(aid):
            snap=original(aid);snap['number']=99;return snap
        monkeypatch.setattr(prep,'resolve',changed)
    if case=='asset':p.data['items'][0]['assets'][0]['url']='https://fixture/changed'
    if case=='accepted':p.data['status']='on_hold'
    if case in ('charges','shipments','issues'):p.data[case]=[{'code':'synthetic'}]
    if case=='actor':user={'id':'another-owner'}
    if case=='settings':monkeypatch.setattr(submit,'setting',lambda:{'enabled':False})
    if case=='qa_disabled':monkeypatch.setenv('SPORTS_CAVE_PRODIGI_FULL_QA_ACCEPTED','false')
    if case=='history':
        record=review_record(identifier);record['receipts']['1']['intent_at']='2010-01-01T00:00:00+00:00'
        with prep.connect() as conn,conn.cursor() as q:q.execute('UPDATE app_settings SET value=%s::jsonb WHERE key=%s',(json.dumps(record),'prodigi_submission_recovery:99:'+identifier))
    if case=='second_read':
        original=p.order;calls=[]
        def changed(oid):
            calls.append(oid)
            if len(calls)>1:p.data['shippingMethod']='Express'
            return original(oid)
        p.order=changed
    before={aid:prep.read(aid) for aid in (1,2)};old=fence();journal=review_record(identifier)
    with pytest.raises(ValueError):recovery.refresh_review(user,1,recovery_id=identifier)
    assert {aid:prep.read(aid) for aid in (1,2)}==before and fence()==old and review_record(identifier)==journal
    assert not p.submits and not p.writes


def partial_review(pair,monkeypatch,*,legacy=True):
    intent=seed(pair,monkeypatch,legacy=legacy);old=prep.read(2)
    identifier=recovery.recover({'id':'owner'},1,expected_intent=intent,allow_legacy=legacy)
    write(old)  # Earlier deployed publisher overwrote one child after review.
    return identifier


@pytest.mark.parametrize('legacy',[False,True])
def test_resume_recorded_partial_review_keeps_history_and_requires_fresh_qa(pair,monkeypatch,legacy):
    identifier=partial_review(pair,monkeypatch,legacy=legacy);old=fence()
    assert recovery.resume_review({'id':'owner'},1,recovery_id=identifier)==identifier
    assert fence()==old and not pair[2].submits and not pair[2].writes
    for aid in (1,2):
        unit=prep.read(aid)
        assert unit['status']==qa.WAITING and not unit.get('submission')
        assert unit['submission_retry']['id']==identifier and unit['browser']['verified']
        assert len(unit['submission_history'])==1
    assert prep.read(2)['submission_history'][0]['late_readback']
    refresh_qa(pair,monkeypatch)
    submit.tick();submit.tick()
    assert pair[2].submits==['99'] and prep.read(1)['status']==prep.read(2)['status']=='Submitted'
    assert fence()['attempted_at'] and fence()['recovered_from']==identifier


def test_partial_review_continues_known_unstarted_group_qa_rejection(pair,monkeypatch):
    identifier=partial_review(pair,monkeypatch);unit=prep.read(1)
    unit.update(status='Needs review',message='A submitted item cannot enter a new draft QA batch.',
                last_failure={'code':'dashboard_qa.VerificationError'})
    write(unit)
    recovery.resume_review({'id':'owner'},1,recovery_id=identifier)
    refresh_qa(pair,monkeypatch)
    submit.tick();submit.tick()
    assert pair[2].submits==['99'] and prep.read(1)['status']==prep.read(2)['status']=='Submitted'


@pytest.mark.parametrize('case',['spent','source','asset','accepted','actor','hidden','active_qa','settings','second_read','confirmed','expired','history','active_lease','completed','unknown_review'])
def test_partial_review_refuses_changed_spent_or_active_work(pair,monkeypatch,case):
    identifier=partial_review(pair,monkeypatch);p=pair[2];user={'id':'owner'}
    if case=='spent':
        saved=fence();saved['attempted_at']=prep.now()
        with prep.connect() as conn,conn.cursor() as q:q.execute("UPDATE app_settings SET value=%s::jsonb WHERE key='prodigi_submit_order:99'",(json.dumps(saved),))
    if case=='source':
        original=prep.resolve
        def changed(aid):
            snap=original(aid);snap['number']=99;return snap
        monkeypatch.setattr(prep,'resolve',changed)
    if case=='asset':p.data['items'][0]['assets'][0]['url']='https://fixture/changed'
    if case=='accepted':p.data['status']='on_hold'
    if case=='actor':user={'id':'another-owner'}
    if case in ('hidden','active_qa','confirmed','active_lease'):
        unit=prep.read(2)
        if case=='hidden':unit['hidden']=True
        if case=='active_qa':unit['status']='Checking dashboard QA'
        if case=='confirmed':unit['submission']['confirmed']=True
        if case=='active_lease':unit['submission']['lease_until']=(datetime.now(timezone.utc)+timedelta(minutes=1)).isoformat()
        write(unit)
    if case=='completed':
        unit=prep.read(1);unit['status']='Complete';write(unit)
    if case=='unknown_review':
        unit=prep.read(1);unit.update(status='Needs review',message='Unrelated synthetic review.');write(unit)
    if case=='expired':
        later=datetime.now(timezone.utc)+timedelta(hours=2)
        class Clock(datetime):
            @staticmethod
            def now(tz):return later
        monkeypatch.setattr(recovery,'datetime',Clock)
    if case=='history':
        key='prodigi_submission_recovery:99:'+identifier
        with prep.connect() as conn,conn.cursor() as q:
            q.execute('SELECT value FROM app_settings WHERE key=%s',(key,))
            record=q.fetchone()['value'];record['receipts']['2']['intent_at']='2020-01-01T00:00:00+00:00'
            q.execute('UPDATE app_settings SET value=%s::jsonb WHERE key=%s',(json.dumps(record),key))
    if case=='settings':monkeypatch.setattr(submit,'setting',lambda:{'enabled':False})
    if case=='second_read':
        original=p.order;calls=[]
        def changed(oid):
            calls.append(oid)
            if len(calls)>1:p.data['shippingMethod']='Express'
            return original(oid)
        p.order=changed
    before={aid:prep.read(aid) for aid in (1,2)};old=fence()
    with pytest.raises(ValueError):recovery.resume_review(user,1,recovery_id=identifier)
    assert {aid:prep.read(aid) for aid in (1,2)}==before and fence()==old
    assert not p.submits and not p.writes


def test_lost_commit_acknowledgement_never_restores_an_unspent_marker(pair,monkeypatch):
    seed(pair,monkeypatch,expire=False)
    value=prep.read(1);units=[value,prep.read(2)]
    original=prep.connect
    @contextmanager
    def lost_ack():
        with original() as conn:yield conn
        raise RuntimeError('Synthetic lost commit acknowledgement')
    monkeypatch.setattr(prep,'connect',lost_ack)
    with pytest.raises(RuntimeError):recovery.mark_post(value,units,pair[3])
    monkeypatch.setattr(prep,'connect',original)
    assert value['submission']['phase']=='posting' and value['submission']['attempted_at']
    submit._save(value)
    assert prep.read(1)['submission']['phase']=='posting' and fence()['attempted_at']
    for aid in (1,2):
        current=prep.read(aid);current['submission']['lease_until']='2020-01-01T00:00:00+00:00';write(current)
    assert recovery.recover_unspent() is False and not pair[2].submits


@pytest.mark.parametrize('change',['hidden','source','confirmed','finalised','certificate'])
def test_late_readback_cannot_erase_newer_protected_state(pair,monkeypatch,change):
    seed(pair,monkeypatch,expire=False)
    old=prep.read(1);new=deepcopy(old)
    if change=='hidden':new['hidden']=True
    if change=='source':new['fingerprint']='0'*64
    if change=='confirmed':new['submission']['confirmed']=True
    if change=='finalised':new['submission']['finalised']=True
    if change=='certificate':new['certificate_url']='https://fixture/certificate.pdf'
    write(new)
    assert submit._save(old) is False and prep.read(1)==new


def test_old_save_payload_preserves_a_committed_post_marker(pair,monkeypatch):
    seed(pair,monkeypatch,expire=False)
    value=prep.read(1);old=deepcopy(value)
    recovery.mark_post(value,[value,prep.read(2)],pair[3])
    assert submit._save(old) is True
    assert prep.read(1)['submission']['phase']=='posting'
    assert prep.read(1)['submission']['attempted_at']==fence()['attempted_at']


def test_lock_wait_must_not_spend_a_now_expired_submission_lease(pair,monkeypatch):
    seed(pair,monkeypatch,expire=False)
    value=prep.read(1);units=[value,prep.read(2)]
    clock=[datetime.now(timezone.utc)]
    class Clock(datetime):
        @staticmethod
        def now(tz):return clock[0]
    monkeypatch.setattr(recovery,'datetime',Clock)
    original=prep.connect
    def delayed_connection():
        clock[0]+=timedelta(minutes=11)
        return original()
    monkeypatch.setattr(prep,'connect',delayed_connection)
    with pytest.raises(ValueError,match='fresh unspent'):
        recovery.mark_post(value,units,pair[3])
    monkeypatch.setattr(prep,'connect',original)
    assert not fence().get('attempted_at') and not pair[2].submits
