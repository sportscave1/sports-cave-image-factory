"""Exercise the real technical journal with local PNGs, no production access."""
from datetime import datetime, timezone
import json
from uuid import uuid4

import pytest
import auto_editions_header as header
import auto_editions_technical as technical
import auto_editions_repair as repair
import recovery_signals as signals
import recovery_companion as server
from tests.test_auto_editions_technical import flow,store,database,pglite_database,PID,rows


def test_deadlock_retries_short_commit_without_downloading_again(flow,monkeypatch):
    d,sql,_,assets,root=flow
    service=technical.Technical(d.connect)
    real=service.commit
    calls=[]
    class Deadlock(Exception):
        sqlstate='40P01'
    def commit(*args):
        calls.append(args[0]['lease_token'])
        if len(calls)==1:raise Deadlock()
        return real(*args)
    monkeypatch.setattr(service,'commit',commit)
    assert service.run_one(assets,local_root=root)=='Cloud Ready'
    assert len(calls)==2 and len(set(calls))==1
    assert rows(sql,'auto_edition_technical_checks')[0]['attempts']==1


def test_supersede_offline_diagnosis_and_reverify_once_from_signed_result(flow,monkeypatch):
    d,sql,record,assets,root=flow
    sql.execute("CREATE TABLE IF NOT EXISTS app_settings(key text PRIMARY KEY,value jsonb,updated_at timestamptz default now())")
    sql.execute("UPDATE auto_edition_onboarding SET reason='Technical verification pending.'")
    service=technical.Technical(d.connect)
    service.seed()
    sql.execute("UPDATE auto_edition_technical_checks SET state='Failed',attempts=3,reason=%s",(technical.UNAVAILABLE,))
    detail=repair.request(d.connect,PID,'admin',str(uuid4()))
    detail.update(state='Needs help',message='Technical verification failed. Private email@example.org')
    sql.execute("UPDATE auto_edition_onboarding_audit SET detail=%s::jsonb WHERE event=%s",(json.dumps(detail),repair.EVENT))
    raw=header.snapshot(d.connect,recovery_ids=[PID])['jobs'][0]
    job=signals.checkpoint('editions',raw)
    assert job['technical_at'] and job['repair_at'] and 'email' not in str(job)
    assert 'Cloud verification unavailable' in job['evidence']
    now=int(datetime.now(timezone.utc).timestamp())
    old=dict(job,state='running',stage='running',evidence=[],technical_at=None)
    prior=dict(lane='editions',latest=job,sent=old,status='Needs attention',seen=now-60,
               incident='old',reason='Desktop offline',trail=[],since=now-600,eligible=False,held=False)
    initial=dict(started=now-1200,stamp=1,watches={'editions:'+PID:prior})
    sql.execute("INSERT INTO app_settings(key,value) VALUES(%s,%s::jsonb)",(server.STATE,json.dumps(initial)))
    feeds={k:dict(enabled=True,online=True,jobs=[]) for k in signals.LANES}
    feeds['editions']['jobs']=[job]
    monkeypatch.setattr(server,'snapshot',lambda *_:feeds)
    sent=server.tick(d.connect,dict(ready=True),2,now)['dispatch']
    assert sent['incident']!='old' and sent['reason']=='Failed'
    assert not service.retry(PID,'fixture',recovery=dict(job,repair_at='wrong'))
    sql.execute("INSERT INTO app_settings(key,value) VALUES(%s,'false')",(server.CONTROL,))
    assert not service.retry(PID,'fixture',recovery=job)
    sql.execute("DELETE FROM app_settings WHERE key=%s",(server.CONTROL,))
    server.tick(d.connect,dict(result=dict(incident=sent['incident'],ok=True,retry=False)),3,now+1)
    check=rows(sql,'auto_edition_technical_checks')[0]
    assert check['state']=='Pending' and check['attempts']==0
    assert not service.retry(PID,'fixture',recovery=job)
    assert service.run_one(assets,local_root=root)=='Cloud Ready'
    assert len([a for a in rows(sql,'auto_edition_onboarding_audit') if a['event']=='technical_retry'])==1
