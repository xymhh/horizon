import asyncio
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import main
from core.app.runtime_stats import Operation


def test_diagnostics_are_private_and_aggregate_only(monkeypatch):
    client = TestClient(main.app)
    assert client.get('/api/health').json() == {'ok': True}
    assert client.get('/api/diagnostics').status_code == 401
    monkeypatch.setattr(main.services, 'APP_REVISION', 'a' * 40)
    assert client.post('/api/login', json={
        'username': main.ADMIN_USERNAME, 'credential': main.ADMIN_PASSWORD,
    }).status_code == 200
    for status in ('done', 'failed', 'pending_reconciliation'):
        main.CHANNEL_DB.create_media_task({
            'task_id': 'private-' + status, 'dedupe_key': status, 'source_url': 'private-url',
            'title': 'private-title', 'stage': 'submit', 'status': status,
        })
    with main.CHANNEL_DB.connect() as db:
        db.execute("UPDATE media_transfer_tasks SET created_at='2020-01-01T00:00:00Z'")
    monkeypatch.setattr(main.services, 'gopeed_request', AsyncMock(side_effect=[{}, []]))
    with pytest.raises(HTTPException):
        asyncio.run(main._current_gopeed_tasks())
    asyncio.run(main._current_gopeed_tasks())
    result = client.get('/api/diagnostics')
    assert result.status_code == 200
    assert 'private-' not in result.text
    data = result.json()
    assert data['revision'] == 'a' * 40
    task, = data['tasks']
    assert task['count'] == 1 and task['stage'] == 'submit'
    assert task['oldest_age_seconds'] > task['longest_idle_seconds'] >= 0
    stats = data['dependencies']['gopeed_tasks']
    assert stats['calls'] == 2 and stats['failure_rate'] == 0.5
    assert stats['last_success_at'] and stats['last_failure_at']
    assert sum(stats['duration_buckets'].values()) == 2


def test_worker_lifecycle(monkeypatch):
    monkeypatch.setattr(main.services, 'sync_media_transfer_tasks', AsyncMock())
    monkeypatch.setattr(main.services, '_channel_auto_transfer_cycle', AsyncMock())
    with TestClient(main.app) as client:
        assert client.get('/api/health').status_code == 200
        assert main.WORKERS['media'].last_success_at
        assert main.WORKERS['channels'].last_success_at
        workers = [main._TASK_WORKER, main._CHANNEL_AUTO_WORKER, main._TTD_SYNC_WORKER]
        assert all(not worker.done() for worker in workers)
    assert all(worker.done() for worker in workers)
    assert main._TASK_WORKER is main._CHANNEL_AUTO_WORKER is main._TTD_SYNC_WORKER is None


def test_cancelled_operation_is_not_a_failure():
    operation = Operation()
    with pytest.raises(asyncio.CancelledError), operation.measure():
        assert operation.in_flight == 1
        raise asyncio.CancelledError
    assert operation.in_flight == operation.calls == operation.failures == 0


def test_dependency_failures_are_counted_without_details(monkeypatch):
    monkeypatch.setattr(main.services.cd2_client, 'get_upload_tasks', lambda token: [])
    assert asyncio.run(main.measured_cd2_uploads('unused')) == []
    assert main.DEPENDENCIES['cd2_uploads'].calls == 1
    monkeypatch.setattr(main.services, '_read_115_upload_states', AsyncMock(side_effect=ValueError('private-info')))
    with pytest.raises(ValueError):
        asyncio.run(main.get_115_upload_states())
    assert main.DEPENDENCIES['115_uploads'].failures == 1
    assert 'private-info' not in str(main.DEPENDENCIES['115_uploads'].snapshot())
