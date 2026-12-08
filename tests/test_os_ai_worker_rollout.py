"""Optional AI jobs share the existing worker and never start during import."""
from unittest.mock import patch

import pytest

import sports_cave_worker as worker


@pytest.mark.parametrize('feature,background,expected', [
    ('0','0',False), ('1','0',False), ('0','1',False), ('1','1',True),
])
def test_worker_requires_both_switches_and_joins_the_existing_stop_event(monkeypatch,feature,background,expected):
    monkeypatch.setenv('SPORTS_CAVE_AI_ENABLED',feature)
    monkeypatch.setenv('SPORTS_CAVE_AI_WORKER_ENABLED',background)
    supervisor=worker.Supervisor()
    supervisor.stop.set()
    with patch('auto_editions_discovery.enabled',return_value=False), \
         patch('product_quiz_worker.enabled',return_value=False), \
         patch.object(worker.threading,'Thread') as thread:
        assert supervisor.run()==0
    if expected:
        thread.assert_called_once()
        assert thread.call_args.kwargs['name']=='os-ai-automation'
        assert thread.call_args.kwargs['args']==(supervisor.stop,)
        thread.return_value.start.assert_called_once_with()
        thread.return_value.join.assert_called_once_with(timeout=worker.SHUTDOWN_SECONDS)
    else:
        thread.assert_not_called()
