"""Production tracking uses disposable PostgreSQL and never supplies approvals."""
from copy import deepcopy
import json
from unittest.mock import Mock,patch
from tests.test_auto_editions_quality import case,install,store,database,pglite_database
from tests.test_auto_editions_discovery import PID
import auto_editions as ae
import auto_editions_quality as quality
from auto_editions_quality_store import Quality


def test_technical_designs_and_future_preparations_enter_queue_without_certification(case,store,monkeypatch):
    d,sql=install(case,store)
    monkeypatch.setenv('AUTO_EDITIONS_TECHNICAL_FLOW_ENABLED','true')
    monkeypatch.delenv('AUTO_EDITIONS_V16_AUTO_APPROVAL_ENABLED',raising=False)
    sql.execute("UPDATE auto_edition_onboarding SET status='Cloud Ready'")
    sql.execute("INSERT INTO auto_edition_layouts(product_gid,variant_id,preparation_hash,approval) VALUES(%s,'*',%s,%s::jsonb)",
        (PID,case.record['hash'],json.dumps(dict(method='auto-editions-technical-v1',test_only=True))))
    sql.execute('SELECT jsonb_agg(to_jsonb(p)) AS data FROM edition_products p');before=sql.fetchone()['data']
    assets=Mock();assets.integration.psd_open_metadata.side_effect=AssertionError('No provider I/O without a supplier standard')
    q=Quality(d.connect)
    with patch.object(quality,'standards',return_value=[]):
        q.recheck(PID,'synthetic-owner');q.recheck(PID,'synthetic-owner')
        sql.execute('SELECT count(*) AS n FROM auto_edition_quality_checks');assert sql.fetchone()['n']==1
        assert q.readiness(PID)['status']=='Queued'
        assert q.run_one(assets)
        assert not q.run_one(assets)
        view=q.readiness(PID)
        assert view['status']=='Needs verification' and view['print_ready'] is False
        assert any('SKU' in s for s in view['requirements'])
        assert any('disabled' in s for s in view['requirements'])
        assert q.for_unit(dict(shopify_product_gid=PID,shopify_variant_id='456')) is None
        # A later normal preparation has a fresh immutable hash, and is admitted
        # automatically with no explicit queue/recheck call or inherited approval.
        m=deepcopy(case.record['manifest']);m['source']['revision']='b2';digest=ae.fingerprint(m)
        sql.execute("INSERT INTO auto_edition_preparations(hash,manifest,proofs,receipts,created_by) VALUES(%s,%s::jsonb,'[]','{}','synthetic-owner')",(digest,json.dumps(m)))
        sql.execute('UPDATE auto_edition_onboarding SET preparation_hash=%s,source=%s::jsonb',(digest,json.dumps(m['source'])))
        assert q.run_one(assets)
        assert q.readiness(PID)['preparation_hash']==digest
        assert q.readiness(PID)['print_ready'] is False
    sql.execute('SELECT jsonb_agg(to_jsonb(p)) AS data FROM edition_products p');assert sql.fetchone()['data']==before
    sql.execute('SELECT count(*) n FROM auto_edition_layouts');assert sql.fetchone()['n']==1
    assets.fetch.assert_not_called()


def test_missing_and_revoked_standards_never_certify_and_dimensions_are_native(case,monkeypatch):
    monkeypatch.setenv('AUTO_EDITIONS_TECHNICAL_FLOW_ENABLED','true')
    monkeypatch.setenv('AUTO_EDITIONS_V16_AUTO_APPROVAL_ENABLED','true')
    m=deepcopy(case.record['manifest']);m['source_dimensions']=[2835,2004];m['dimensions']=[11340,8016]
    result=quality.pending(m,[])
    assert result['evidence']['native_canvas_mm_at_300ppi']==[240.03,169.67]
    assert result['evidence']['print_ready'] is False
    assert len(result['evidence']['readiness_requirements'])==6
    assert quality.standard_for(m,[{**case.standard,'revoked':True}]) is None
