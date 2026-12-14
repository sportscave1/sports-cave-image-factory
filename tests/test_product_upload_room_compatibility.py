"""Old dispatches retain their original contract after a server-only rollout."""
from tests.test_product_upload_room_stages import database, env, setup_staged, ADMIN


def test_room_capability_is_current_and_cannot_release_a_room(env, monkeypatch):
    queue, token, job, key, result, _, verify = setup_staged(env, monkeypatch)
    _, sql, _ = env
    for event, expected in (({'room_recovery': 1}, {'room_recovery': 1}), ({}, True)):
        status = queue.tick(token, dict(event, id=job, state='submitted'))['job']['room_stage']
        assert status == dict(version=2, index=0)
        sql.execute('SELECT value FROM app_settings WHERE key=%s', (queue.POLL_KEY,))
        assert sql.fetchone()['value'] == expected
    verify.assert_not_called()


def test_existing_v2_dispatch_is_never_retrofitted(env, monkeypatch):
    queue, token, job, key, result, _, verify = setup_staged(env, monkeypatch)
    store, _, _ = env
    with store.locked(key, ADMIN['id']) as (row, cur):
        row['data']['staff_mapping']['room_stages'].pop('recovery_enabled')
    stages = result['room_stages']['stages']

    def poll(index, **data):
        room = dict(index=index, id=stages[index]['id'], **data)
        return queue.tick(token, dict(id=job, state='submitted', room_stage=room))['job']['room_stage']

    assert poll(0, failure='refusal', image=False, complete=False) == dict(version=2, index=0)
    assert 'held' not in store.read(key, ADMIN['id'])['data']['staff_mapping']['room_stages']
    for index in range(3):
        assert poll(index, complete=True, image=True) == dict(version=2, index=index+1)
    verify.assert_not_called()
    assert poll(3, submitted=True)['finish_submitted']
    verify.assert_called_once()
