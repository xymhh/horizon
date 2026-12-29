import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from backend import main


def add_task(key, status, stage, remote_id=''):
    assert main.CHANNEL_DB.create_media_task({
        'task_id': key, 'dedupe_key': key, 'source_url': 'https://example.test/share',
        'planned_name': f'{key}.mkv', 'status': status, 'stage': stage,
        'gopeed_task_id': remote_id, 'gopeed_req': '{"url":"file"}',
    })
    with main.CHANNEL_DB.connect() as db:
        db.execute("UPDATE media_transfer_tasks SET created_at=?, updated_at=? WHERE task_id=?",
                   ('2020-01-01T00:00:00Z', '2020-01-01T00:00:00Z', key))


def add_history():
    with main.CHANNEL_DB.connect() as db:
        db.executemany("""INSERT INTO media_transfer_tasks
            (task_id,dedupe_key,source_url,status,stage,created_at,updated_at)
            VALUES (?,?,'','done','done','2021-01-01','2021-01-01')""",
            [(str(i), str(i)) for i in range(2001)])
    assert all(row['status'] == 'done' for row in main.CHANNEL_DB.list_media_tasks(2000))


@pytest.fixture
def submit(monkeypatch):
    monkeypatch.setattr(main.services, 'get_settings_data', AsyncMock(return_value={'max_downloads': 1}))
    monkeypatch.setattr(main.services.shutil, 'disk_usage', lambda path: SimpleNamespace(free=100 * 1024**3))
    request = AsyncMock(return_value='new-remote')
    monkeypatch.setattr(main.services, 'submit_gopeed_resolved_file', request)
    return request


@pytest.mark.parametrize('payload', [
    'timeout', 'bad-json', 'http-error', 'partial', None, {}, {'tasks': [None]}, {'data': [{}]},
    {'code': 1, 'data': []}, {'data': [], 'total': 1, 'code': 0},
    {'data': {'list': [], 'hasMore': True}}, [{'id': 'one'}, {'id': 'one'}],
])
def test_unavailable_list_preserves_old_rows_and_upload_processing(monkeypatch, submit, payload):
    add_task('bound', 'downloading', 'download', 'remote')
    add_task('uncertain', 'pending_reconciliation', 'submit')
    add_task('upload', 'pending_upload', 'upload')
    upload = AsyncMock()
    monkeypatch.setattr(main.services, '_owned_upload_step', upload)

    def handler(request):
        if payload == 'timeout':
            raise httpx.ReadTimeout('test')
        if payload == 'bad-json':
            return httpx.Response(200, content=b'{')
        if payload == 'partial':
            return httpx.Response(206, json=[])
        if payload == 'http-error':
            return httpx.Response(503)
        return httpx.Response(200, json=payload)

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, 'AsyncClient', lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    before = main.CHANNEL_DB.list_active_media_tasks()
    asyncio.run(main.sync_media_transfer_tasks())
    assert main.CHANNEL_DB.list_active_media_tasks() == before
    submit.assert_not_awaited()
    upload.assert_awaited_once()


def test_complete_snapshot_applies_missing_ttl(monkeypatch, submit):
    add_task('old', 'downloading', 'download', 'gone')
    add_task('recent', 'downloading', 'download', 'new')
    main.CHANNEL_DB.update_media_task('recent', downloaded=10)
    listing = AsyncMock(return_value={'data': {'tasks': [], 'total': 0}})
    monkeypatch.setattr(main.services, 'gopeed_request', listing)
    asyncio.run(main.sync_media_transfer_tasks())
    assert main.CHANNEL_DB.get_media_task('old')['status'] == 'failed'
    assert main.CHANNEL_DB.get_media_task('recent')['status'] == 'downloading'
    listing.return_value = [{'taskId': 'new', 'status': 'running', 'downloaded': 20}]
    asyncio.run(main.sync_media_transfer_tasks())
    assert main.CHANNEL_DB.get_media_task('recent')['downloaded'] == 20
    submit.assert_not_awaited()


def test_old_compare_task_can_start(submit):
    add_task('queued', 'pending_download', 'compare')
    add_history()
    assert asyncio.run(main.start_pending_episode_downloads()) == 1
    submit.assert_awaited_once()
    assert main.CHANNEL_DB.get_media_task('queued')['gopeed_task_id'] == 'new-remote'


@pytest.mark.parametrize('status,stage,remote', [
    ('downloading', 'download', 'bound'), ('pending_reconciliation', 'submit', ''),
])
def test_old_active_and_unresolved_work_still_occupies_slot(submit, status, stage, remote):
    add_task('busy', status, stage, remote)
    add_history()
    main.CHANNEL_DB.create_media_task({'task_id': 'waiting', 'dedupe_key': 'waiting', 'source_url': '',
                                       'status': 'pending_download', 'gopeed_req': '{}'})
    assert asyncio.run(main.start_pending_episode_downloads()) == 0
    submit.assert_not_awaited()
    assert len(main.CHANNEL_DB.list_active_media_tasks()) == 2


def test_old_submission_recovers_after_outage_and_ambiguous_match(monkeypatch, submit):
    add_task('pending', 'pending_reconciliation', 'submit')
    add_history()
    task = {'id': 'one', 'name': main.gopeed_reconciliation_name('pending', 'pending.mkv')}
    listing = AsyncMock(side_effect=[{}, [task, dict(task, id='two')], [task]])
    monkeypatch.setattr(main.services, 'gopeed_request', listing)
    for _ in range(2):
        assert asyncio.run(main.reconcile_gopeed_submissions()) == 0
        assert main.CHANNEL_DB.get_media_task('pending')['status'] == 'pending_reconciliation'
    assert asyncio.run(main.reconcile_gopeed_submissions()) == 1
    assert main.CHANNEL_DB.get_media_task('pending')['gopeed_task_id'] == 'one'
    submit.assert_not_awaited()


def test_delayed_snapshot_cannot_overwrite_new_binding(monkeypatch):
    add_task('pending', 'pending_reconciliation', 'submit')

    async def delayed_response(*args, **kwargs):
        main.CHANNEL_DB.update_media_task('pending', status='downloading', stage='download',
                                          gopeed_task_id='confirmed')
        return []

    monkeypatch.setattr(main.services, 'gopeed_request', delayed_response)
    assert asyncio.run(main.reconcile_gopeed_submissions()) == 0
    assert main.CHANNEL_DB.get_media_task('pending')['status'] == 'downloading'


def test_incomplete_snapshot_preserves_uploaded_source(monkeypatch, tmp_path):
    add_task('upload', 'uploading', 'cd2_copy', 'remote')
    source = tmp_path / 'keep.mkv'
    source.write_bytes(b'keep')
    listing = AsyncMock(return_value={'data': [], 'total': 1})
    monkeypatch.setattr(main.services, 'gopeed_request', listing)
    asyncio.run(main._finish_owned_upload('upload', source, 4))
    assert source.read_bytes() == b'keep'
    assert main.CHANNEL_DB.get_media_task('upload')['status'] == 'uploading'
    listing.assert_awaited_once_with('GET', '/api/v1/tasks', timeout=10)


@pytest.mark.parametrize('source,recent,same_url,created', [
    ('auto', True, False, 0), ('auto', False, True, 0),
    ('auto', False, False, 1), ('telegram', True, False, 1),
])
def test_episode_dedup_is_independent_of_history(submit, source, recent, same_url, created):
    add_task('episode', 'done', 'done')
    with main.CHANNEL_DB.connect() as db:
        db.execute("UPDATE media_transfer_tasks SET tmdb_id=77, season=1, episode=1")
    if recent:
        main.CHANNEL_DB.update_media_task('episode', size=100)
    add_history()
    result = asyncio.run(main.enqueue_episode_share(
        source_url='https://example.test/share' if same_url else 'https://example.test/other',
        source=source, title='show', tmdb_id=77, year='2024', channel_id='1', message_id=1,
        resolved_files=[{'name': 'S01E01.mkv', 'size': 1, 'req': {'url': 'file'}}],
        emby_missing={(1, 1)},
    ))
    assert result['created_count'] == created
    if not created:
        submit.assert_not_awaited()


def test_channel_precheck_finds_old_active_episode(monkeypatch, submit):
    add_task('active', 'downloading', 'download', 'gopeed')
    with main.CHANNEL_DB.connect() as db:
        db.execute("UPDATE media_transfer_tasks SET tmdb_id=77, season=1, episode=1")
    add_history()
    monkeypatch.setattr(main.services, 'load_canonical_subscriptions', AsyncMock(return_value=({}, [{'tmdb_id': 77}])))
    monkeypatch.setattr(main.services, 'get_emby_missing_data', AsyncMock(return_value={
        'configured': True, 'missing': [{'season': 1, 'episode': 1}],
    }))
    create = AsyncMock()
    monkeypatch.setattr(main.services, 'create_media_transfer_task', create)
    row = {'channel_id': '1', 'message_id': 1, 'media_type': 'tv', 'tmdb_id': 77,
           'title': 'show S01E01', 'link': 'https://pan.quark.cn/s/other'}
    asyncio.run(main.auto_transfer_channel_rows([row]))
    create.assert_not_awaited()


def test_compare_wait_is_named_with_due_time():
    info = main.task_wait_info({
        'status': 'pending_download', 'stage': 'compare',
        'created_at': '2026-12-28T04:50:13+00:00',
    })
    assert info == {
        'status_label': '待比较',
        'wait_reason': '同集多版本比较中',
        'wait_until': '2026-12-28T04:55:13+00:00',
    }
    assert main.task_wait_info({'status': 'pending_download', 'stage': 'download'})['wait_reason'] == '等待下载槽位'
    assert main.task_center_group({'status': 'pending_reconciliation', 'stage': 'submit'}) == 'download'


def test_download_scheduler_cycle_releases_without_upload_sync(monkeypatch):
    reconcile = AsyncMock()
    start = AsyncMock(return_value=1)
    monkeypatch.setattr(main.services, 'reconcile_pending_submissions', reconcile)
    monkeypatch.setattr(main.services, 'start_pending_episode_downloads', start)
    assert asyncio.run(main.download_scheduler_cycle()) == 1
    reconcile.assert_awaited_once_with()
    start.assert_awaited_once_with()
