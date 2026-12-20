"""Synthetic supplier and mailbox only. Exercise the same leased database path."""
from copy import deepcopy
from datetime import datetime, timezone
import json
import pytest
import requests

import inbox_companion as inbox
import os_accounts
import prodigi_preparation as prep
import prodigi_print_transport as prints
import prodigi_status_sync as sync
import prodigi_submission as submit
import prodigi_ticket_recovery as tickets
from prodigi_submission_recovery import POLICY
from test_auto_editions_jobs import database
from test_prodigi_preparation import store
from test_prodigi_status_sync import submitted


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(requests.sessions.Session, 'request', lambda *_a, **_k: pytest.fail('network'))
    monkeypatch.setattr(submit, 'kick', lambda: None)
    monkeypatch.setattr(sync, 'reconcile_external', lambda: None)
    monkeypatch.setattr(prints, 'verify_item', lambda *_: True)
    monkeypatch.setattr(inbox, 'available', lambda: False)


def held():
    v, p = submitted()
    p.data.update(status='on_hold', issues=[{'code':'order_already_exists'}])
    p.data['items'][0]['assets'][0]['status'] = 'NotYetDownloaded'
    v['submission'].update(policy=POLICY, phase='posting', numbered_action='submit', attempted_at='earlier',
                           claim_id='fixture', download_pending=True, release_order='99')
    sync.refresh(v, p.data, lambda _: None)
    v['support_ticket'] = dict(number='123456', since='2026-12-01T00:00:00+00:00',
        reference=p.data['merchantReference'], claim_id='fixture', attempted_at='earlier',
        **{k:v[k] for k in ('order_id','item_id','allocation_id','fingerprint')})
    v['supplier_sync']['next_at'] = sync.after(-1)
    return v, p


class Mail:
    def __init__(self, subject='Re: Ticket #123456', **extra):
        self.header = dict(uid='55', sender_verified=True, sender={'email':'pro@prodigi.com'},
            subject=subject, message_id='private-message', received_at=datetime(2026,12,2,tzinfo=timezone.utc))
        self.header.update(extra)
        self.body = ''
        self.reads = 0

    def list_headers(self, **kw):
        assert kw == dict(limit=20, folder='INBOX', query='123456', field='TEXT',
                          filters={'sender':'prodigi.com'}, since='2026-12-01', previews=False)
        return {'messages':[self.header]}

    def read_message(self, h, *, load_inline_images):
        assert not load_inline_images
        self.reads += 1
        return {'text':self.body}


@pytest.mark.parametrize('change',[
    {'sender_verified':False}, {'sender':{'email':'pro@prodigi.com.example'}},
    {'subject':'Re: Ticket #1234567'}, {'subject':'Ticket #654321'},
    {'received_at':datetime(2026,11,30,tzinfo=timezone.utc)}, {'message_id':''}])
def test_wrong_ticket_or_sender_is_inert(change):
    v, p = held()
    tickets.scan(v['support_ticket'], Mail(**change))
    assert 'notice_at' not in v['support_ticket'] and not p.submits


def test_replayed_body_link_does_not_record_content_or_follow_instructions():
    v, p = held()
    mail = Mail('Re: support')
    mail.body = 'Please create a new order. https://support.prodigi.com/hc/requests/123456'
    case = v['support_ticket']
    tickets.scan(case, mail)
    after = deepcopy(case)
    tickets.scan(case, mail)
    assert case == after and mail.reads == 1 and len(case['seen']) == 1
    assert not any(word in str(case) for word in ('private-message','create a new','prodigi.com'))
    assert not p.submits and v['status'] == 'Needs review'


def setup_db(store, monkeypatch):
    import support_email_provider as provider
    v, p = held()
    mail = Mail()
    monkeypatch.setattr(inbox, 'available', lambda: True)
    monkeypatch.setattr(os_accounts.DEFAULT_STORE, 'get_user', lambda _: {'id':'admin'})
    monkeypatch.setattr(os_accounts, 'can_access_page', lambda _, page: page == 'Email')
    monkeypatch.setattr(provider, 'load_configuration', lambda: None)
    monkeypatch.setattr(provider, 'ImapProvider', lambda _, background: mail)
    monkeypatch.setattr(prep, 'Client', lambda: p)
    with store() as c, c.cursor() as q:
        prep.save(q, v)
        for key, data in [(inbox.SETTING, dict(enabled=True,actor='admin')),
                          ('prodigi_submit_order:99',dict(allocation_id=1,claim_id='fixture',attempted_at='earlier'))]:
            q.execute('INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)', (key,json.dumps(data)))
    return p, mail


def production(p):
    p.data.update(status='in_production', issues=[])
    p.data['items'][0]['assets'][0]['status'] = 'Complete'


def test_ticket_wakes_readback_then_only_the_original_certificate_can_resume(store,monkeypatch):
    p, mail = setup_db(store, monkeypatch)
    sync.tick()
    v = prep.read(1)
    assert v['support_ticket']['mail'] == 'checked' and len(v['support_ticket']['seen']) == 1
    assert v['status'] == 'Needs review' and not p.submits and not p.writes
    production(p)
    with store() as c, c.cursor() as q:
        v['supplier_sync']['next_at'] = sync.after(-1)
        prep.save(q, v)
    sync.tick()
    sync.tick()
    result = prep.read(1)
    assert result['status'] == 'Certificate pending'
    assert result['submission']['attempted_at'] == 'earlier' and result['submission']['confirmed']
    assert result['support_ticket']['verified_at'] and not result.get('certificate_url')
    assert not p.submits and not p.writes and len(result['support_ticket']['seen']) == 1


@pytest.mark.parametrize('change',['duplicate','other','sku','asset','pending','issue','billing','claim','changed','paused'])
def test_ambiguous_readback_never_advances(change):
    v, p = held()
    production(p)
    original = deepcopy(p.data)
    if change == 'duplicate':p.find = lambda _: [original,original]
    if change == 'other':p.find = lambda _: [dict(original,id='98')]
    if change == 'sku':p.data['items'][0]['sku']='other'
    if change == 'asset':p.data['items'][0]['assets'][0]['url']='https://fixture/other'
    if change == 'pending':p.data['items'][0]['assets'][0]['status']='NotYetDownloaded'
    if change == 'issue':p.data['issues']=['order already exists']
    if change == 'billing':p.data['charges']=[dict(chargeType='unexpected')]
    if change == 'claim':v['submission']['claim_id']='other'
    if change == 'changed':v['snapshot']['number']=999
    if change == 'paused':p.data['status']='paused'
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(prep,'Client',lambda:p)
        try:sync.refresh(v, p.data, lambda _:None, invoices=lambda:{})
        except ValueError:
            assert change=='sku'
    assert v['status']=='Needs review' and v['supplier_sync']['artwork_issue']['active']
    assert not p.submits and not p.writes and 'verified_at' not in v['support_ticket']


@pytest.mark.parametrize('block',['missing_fence','inbox','race','completed'])
def test_final_compare_and_set_and_spent_fence(store,monkeypatch,block):
    p, mail = setup_db(store,monkeypatch)
    production(p)
    if block=='completed':p.data['status']='completed'
    def race(*_):
        with store() as c,c.cursor() as q:
            if block=='missing_fence':
                q.execute("DELETE FROM app_settings WHERE key='prodigi_submit_order:99'")
            elif block=='inbox':
                q.execute("INSERT INTO app_settings(key,value) VALUES('inbox_companion_order:123',jsonb_build_object('blocking',true))")
            elif block=='race':
                q.execute("UPDATE app_settings SET value=value||jsonb_build_object('hidden',true) WHERE key='prodigi_prepare:1'")
        return True
    monkeypatch.setattr(prints, 'verify_item', race)
    sync.tick()
    result=prep.read(1)
    assert result['status']==('Certificate pending' if block=='completed' else 'Needs review')
    assert not p.submits and not p.writes
    if block=='race':assert result['hidden']


def test_existing_inbox_wakes_once_and_preserves_lease(store,monkeypatch):
    from types import SimpleNamespace
    p, mail = setup_db(store,monkeypatch)
    mail.header.update(uidvalidity='31')
    mail.notification_snapshot = lambda _:dict(uidvalidity='31',last_uid=55,messages=[mail.header])
    mail.notification_target = lambda *_:mail.header
    mail.configuration = SimpleNamespace(address='synthetic@example.test')
    def set_delay(lease):
        v = prep.read(1)
        v['submission']['lease_until'] = sync.after(lease)
        v['supplier_sync']['next_at'] = sync.after(3600)
        with store() as c,c.cursor() as q:prep.save(q,v)
        return v
    def scan():
        inbox.scan(dict(enabled=True,cursor=dict(uidvalidity='31', last_uid=54)), mail,
                   lambda **kw: pytest.fail('Supplier notice is not a customer instruction'))
    before=set_delay(120)
    scan()
    assert prep.read(1)==before
    before=set_delay(-1)
    scan()
    first=prep.read(1)
    assert first['supplier_sync']['next_at'] < before['supplier_sync']['next_at']
    assert first['submission']==before['submission'] and first['status']=='Needs review'
    assert len(first['support_ticket']['seen']) == 1
    scan()
    assert prep.read(1)==first and not p.submits and not p.writes


def test_mail_outage_does_not_forge_a_notice_or_clear_a_hold(store,monkeypatch):
    p, mail = setup_db(store,monkeypatch)
    mail.list_headers = lambda **kw: (_ for _ in ()).throw(TimeoutError('private'))
    sync.tick()
    result = prep.read(1)
    assert result['status']=='Needs review' and result['support_ticket']['mail']=='delayed'
    assert 'notice_at' not in result['support_ticket'] and 'private' not in str(result['support_ticket'])
    assert not p.submits
