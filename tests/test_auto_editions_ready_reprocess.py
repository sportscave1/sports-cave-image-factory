"""Explicit current-source reprocessing keeps a successful generation retained."""
import uuid
import json
import pytest
import auto_editions as ae
from tests.test_auto_editions_reset import (
    database, store, pglite_database, design, selected, protected, discover, complete, rows, PID)


@pytest.fixture(autouse=True)
def review_table(design):
    design[1].execute('CREATE TABLE IF NOT EXISTS auto_edition_review_jobs(product_gid text,state text)')


def request(design, **changes):
    _, sql, reset, old = design
    current = selected(sql)
    options = dict(expected_source=old['source'],
        expected_checkpoint=(current['preparation_hash'], current['updated_at']),
        reprocess_ready=True)
    options.update(changes)
    return reset.request(PID, str(uuid.uuid4()), 'synthetic-admin', **options)


def test_ready_reprocess_pins_the_existing_source_and_retains_every_protected_record(design, tmp_path):
    d, sql, reset, old = design
    before = protected(sql)
    sql.execute("UPDATE edition_products SET product_title='Renamed display title' WHERE shopify_product_gid=%s", (PID,))
    assert request(design) == 'Discovering'
    pending = selected(sql)['replacement']
    assert pending['expected_source'] == old['source']
    assert pending['recovery_kind'] == 'current_source_reprocess'
    assert selected(sql)['preparation_hash'] == ae.fingerprint(old)
    assert protected(sql) == before
    assert discover(design)['stage'] == 'Queued'
    job = d.queue.claim('host')
    assert job['source'] == old['source']
    manifest = complete(design, job['lease_token'], tmp_path)
    assert selected(sql)['preparation_hash'] == ae.fingerprint(manifest)
    assert protected(sql) == before


@pytest.mark.parametrize('change', ['source', 'checkpoint', 'mapping', 'lease', 'deferred',
    'status', 'missing_preparation', 'preparation_source', 'unimported', 'missing_pin',
    'missing_checkpoint', 'job', 'review', 'cancel', 'invalid_flag'])
def test_ready_reprocess_rejects_changed_or_unowned_state(design, change):
    _, sql, _, old = design
    options = {}
    if change == 'source':
        options['expected_source'] = {**old['source'], 'revision': 'different'}
    if change == 'checkpoint': options['expected_checkpoint'] = ('0' * 64, selected(sql)['updated_at'])
    if change == 'mapping': sql.execute("UPDATE product_psd_mappings SET dropbox_file_id='id:different' WHERE shopify_product_gid=%s", (PID,))
    if change == 'lease': sql.execute("UPDATE auto_edition_onboarding SET lease_until=now()+interval '5 minutes' WHERE product_gid=%s", (PID,))
    if change == 'deferred': sql.execute('UPDATE auto_edition_onboarding SET priority=0 WHERE product_gid=%s', (PID,))
    if change == 'status': sql.execute("UPDATE auto_edition_onboarding SET status='Blocked' WHERE product_gid=%s", (PID,))
    if change == 'missing_preparation': sql.execute('UPDATE auto_edition_onboarding SET preparation_hash=NULL WHERE product_gid=%s', (PID,))
    if change == 'preparation_source':
        sql.execute("UPDATE auto_edition_preparations SET manifest=jsonb_set(manifest,'{source,revision}','\"different\"') WHERE hash=%s", (ae.fingerprint(old),))
    if change == 'unimported': options['unimported'] = True
    if change == 'missing_pin': options['expected_source'] = None
    if change == 'missing_checkpoint': options['expected_checkpoint'] = None
    if change == 'job':
        sql.execute("INSERT INTO auto_edition_jobs(id,status,payload,actor_id) VALUES(%s,'Queued',%s::jsonb,'synthetic-host')",
            ('d' * 64, json.dumps(dict(identity=dict(source=dict(product_gid=PID))))))
    if change == 'review': sql.execute("INSERT INTO auto_edition_review_jobs VALUES(%s,'Processing')", (PID,))
    if change == 'cancel': sql.execute("UPDATE auto_edition_onboarding SET reset_cancellation='{\"stage\":\"Cancelling\"}' WHERE product_gid=%s", (PID,))
    if change == 'invalid_flag': options['reprocess_ready'] = 'true'
    before = selected(sql)
    tables = ('product_psd_mappings', 'auto_edition_layouts', 'edition_products',
        'edition_allocations', 'synthetic_certificates', 'auto_edition_preparations')
    unchanged = {table: rows(sql, table) for table in tables}
    with pytest.raises(ValueError): request(design, **options)
    assert selected(sql) == before
    for table in tables: assert rows(sql, table) == unchanged[table]


def test_default_pinned_repair_still_refuses_a_successful_checkpoint(design):
    with pytest.raises(ValueError): request(design, reprocess_ready=False)
