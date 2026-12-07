from scripts.report_orders_performance import summarise


def line(purpose='next',duration=100,size=80000,review=0,status=200):
    return f'prefix ORDERS_HTTP status={status} purpose={purpose} review={review} bytes={size} duration_ms={duration}'


def test_p95_is_grouped_by_purpose_so_fast_polls_do_not_mask_slow_navigation():
    result=summarise([line('refresh',10)]*100+[line(duration=2000)]*30)
    assert result['http']['samples']==130 and result['by_purpose']['next']['p95']==2000
    assert result['status']=='attention' and 'next API p95 exceeds 1500 ms.' in result['alerts']


def test_error_counts_include_admission_expiry_and_unclassified_source_failures():
    result=summarise([line()]*30+[line(status=503),line(status=409),'ORDERS_FEED deferred kind=RuntimeError duration_ms=8'])
    assert result['failed_requests']==3
    assert result['request_error_rate']==.09091
    assert any('error rate' in a for a in result['alerts'])


def test_full_drawer_payload_does_not_trigger_compact_page_budget_but_large_table_does():
    result=summarise([line()]*30+[line(size=1000000,review=1)])
    assert result['status']=='within_targets' and result['compact_bytes']['max']==80000
    assert summarise([line(size=140000)]*30)['status']=='attention'


def test_incomplete_or_invalid_samples_never_claim_a_healthy_release():
    result=summarise(['noise','ORDERS_HTTP status=200','ORDERS_HTTP status=200 duration_ms=nan',line()])
    assert result['status']=='insufficient_samples' and result['http']['samples']==1


def test_stage_and_counts_diagnostics_explain_a_slow_or_incomplete_review():
    result=summarise([line()]*30+[
        'ORDERS_PAGE index_ms=2 hydrate_ms=3 summary_ms=4 review_ms=5 review_errors=1',
        'ORDERS_COUNTS deferred kind=RuntimeError duration_ms=2']+['ORDERS_COUNTS duration_ms=2500']*30)
    assert result['stages']['hydrate']['p95']==3 and result['counts']['p95']==2500
    assert result['count_failures']==1 and len(result['alerts'])==3


def test_gate_child_drops_provider_secrets_and_uses_a_synthetic_home(monkeypatch,tmp_path):
    from scripts.check_orders_performance import child_environment
    monkeypatch.setenv('DATABASE_URL','postgres://production-must-not-pass')
    monkeypatch.setenv('SHOPIFY_ACCESS_TOKEN','must-not-pass')
    monkeypatch.setenv('PYTEST_ADDOPTS','must-not-pass')
    env=child_environment(tmp_path,tmp_path/'pglite.js',tmp_path/'synthetic-home')
    assert all(k not in env for k in ('DATABASE_URL','SHOPIFY_ACCESS_TOKEN','PYTEST_ADDOPTS'))
    assert env['HOME']==env['USERPROFILE']==str(tmp_path/'synthetic-home')
    assert 'site-packages' in env['PYTHONPATH']
