"""End-to-end queue checks with file-backed SQLite and offline providers."""
import asyncio
import json
from datetime import datetime, timezone
from email.utils import formatdate
from unittest.mock import AsyncMock

import httpx
import pytest

from backend import main
from core.infra import ai_identifier as channel_ai
from backend.test_channel_identification_spec import (
    IMAGE, JOB, NAME, REF, ai_inputs, client, local_api, matched, ok, remote, reopen, row, scan, seed, version, tv,
)


def offline(remote, **settings):
    remote.enable_fake_ai(identification_tmdb_rps=1000, **settings)
    remote.duration = 0

    async def answer(request, **kwargs):
        assert request.url.host == 'ai.invalid'
        payload = json.loads(request.content)
        remote.ai_requests.append((payload, channel_ai.now()))
        inputs = json.loads(payload['messages'][0]['content'].splitlines()[-1])
        if isinstance(remote.ai_answer, Exception):
            raise remote.ai_answer
        if isinstance(remote.ai_answer, int):
            return httpx.Response(remote.ai_answer, request=request, text='fixture-only')
        title = remote.ai_answer.get('title') if isinstance(remote.ai_answer, dict) else NAME
        response = [{'input_index': item['input_index'], 'title': title,
                     'year': remote.ai_answer.get('year', '') if isinstance(remote.ai_answer, dict) else ''}
                    for item in reversed(inputs)]
        return httpx.Response(200, request=request, json={'choices': [{'message': {'content': json.dumps(response)}}]})

    remote.send = answer
    return answer


def live_item(i, title):
    return {'id': i, 'title': title, 'text': '正文不能发送', 'link_status': 'ok', 'link': 'https://example.invalid/link'}


def test_serial_telegram_sync_flushes_full_batch_while_provider_is_blocked(remote, monkeypatch, tmp_path):
    import telethon
    answer = offline(remote)
    started, release = asyncio.Event(), asyncio.Event()

    async def hold(request, **kwargs):
        assert request.extensions['timeout']['connect'] == 15 and request.extensions['timeout']['read'] == 180
        started.set()
        await release.wait()
        return await answer(request)

    remote.send = hold
    tg = AsyncMock()
    tg.is_user_authorized.return_value = True
    tg.get_entity.return_value = object()
    tg.get_messages.return_value = [live_item(i + 1, f'实时剧{i % 10} EP{i + 1}') for i in range(12)]
    monkeypatch.setattr(telethon, 'TelegramClient', lambda *a, **kw: tg)
    monkeypatch.setattr(main.services, 'summarize_message', lambda message: message)
    monkeypatch.setattr(main.services, 'TG_SESSION_WORK_ROOT', tmp_path / 'session')
    (tmp_path / 'tg_session.session').touch()
    (tmp_path / 'horizon.env').write_text('ENV_TG_API_ID=1\nENV_TG_API_HASH=fixture\n')
    main.CHANNEL_DB.update_sync('a', backfill_complete=True)

    async def run():
        await asyncio.wait_for(main.sync_channel_database(['a']), 4)
        assert not main.CHANNEL_DB.get_sync('a')['last_error']
        assert row(12)
        await asyncio.wait_for(started.wait(), 3)
        assert main.ai_usage_snapshot()['active'] == 10
        main.CHANNEL_DB.apply_manual_match('a', 11, version(102, 2021))
        release.set()
        await asyncio.wait_for(main.ai_recognizer().worker, 5)

    asyncio.run(run())
    assert len(remote.ai_requests) == 1 and len(ai_inputs(remote)) == 10
    assert all(set(item) == {'title', 'input_index'} and item['title'] == f'实时剧{i}' for i, item in enumerate(ai_inputs(remote)))
    matched(row(11), 102, 2021)
    for i in (1, 10, 12):
        matched(row(i), 101)
    remote.transfer.assert_not_called()


def test_live_tail_survives_restart_and_obeys_oldest_deadline(remote, monkeypatch):
    offline(remote)
    monkeypatch.setattr(channel_ai, 'now', lambda: 1800000000 + remote.elapsed)
    asyncio.run(main.store_synced_message('a', live_item(1, '同剧 EP01'), IMAGE, True))
    reopen()
    remote.elapsed = 59
    asyncio.run(main.store_synced_message('b', live_item(2, '同剧 EP02'), IMAGE, True))
    reopen()
    assert asyncio.run(main.drain_ai_queue()) == 1
    assert not remote.ai_requests
    remote.elapsed += 1
    asyncio.run(main.drain_ai_queue())
    assert len(remote.ai_requests) == len(ai_inputs(remote)) == 1
    matched(row(), 101)
    matched(row(2, 'b'), 101)


def test_priority_budget_and_batch_progress_across_beijing_midnight(remote, monkeypatch):
    offline(remote, ai_daily_request_budget=1, identification_batch_size=2)
    start = datetime(2026, 12, 25, 15, 59, 30, tzinfo=timezone.utc).timestamp()
    monkeypatch.setattr(channel_ai, 'now', lambda: start + remote.elapsed)
    for i in range(18):
        seed(f'历史剧{i}', i + 1)
    scan()
    first = main.identification_snapshot()
    assert (first['completed'], first['failed'], first['ai_waiting']) == (10, 0, 8)
    assert first['status'] == 'waiting' and first['ai_usage']['date'] == '2026-12-25'
    assert row(10)['tmdb_id'] and not row(11)['tmdb_id']
    reopen()
    asyncio.run(main.store_synced_message('b', live_item(22, '最新剧'), IMAGE, True))
    assert len(remote.ai_requests) == 1
    reopen()
    remote.elapsed += 30
    asyncio.run(main.drain_ai_queue(flush=True))
    assert ai_inputs(remote, 1)[0]['title'] == '最新剧'
    assert len(remote.ai_requests) == 2 and main.ai_usage_snapshot()['requests'] == 1
    report = main.identification_snapshot()
    assert report['status'] == 'completed' and report['completed'] == report['matched'] == 18


def test_429_persists_retries_and_cannot_be_reset_by_sync_or_scan(remote, monkeypatch):
    remote.enable_fake_ai()
    remote.duration = 0
    remote.ai_answer = 429
    monkeypatch.setattr(channel_ai, 'now', lambda: 1800000000 + remote.elapsed)
    item = seed('限流剧')
    scan()
    for calls, delay in enumerate((60, 120, 300), 1):
        usage = main.ai_usage_snapshot()
        assert usage['retry_seconds'] == delay and '429' in usage['paused_reason']
        assert usage['waiting'] == int(calls < 3)
        reopen()
        remote.elapsed += delay - 1
        asyncio.run(main.drain_ai_queue(flush=True))
        assert len(remote.ai_requests) == calls
        remote.elapsed += 1
        asyncio.run(main.drain_ai_queue(flush=True))
    assert row()['match_status'] == 'failed'
    asyncio.run(main.store_synced_message('a', item, IMAGE, True))
    scan()
    assert main.ai_usage_snapshot()['requests'] == 3 and not main.ai_usage_snapshot()['waiting']


@pytest.mark.parametrize('date', [False, True])
def test_retry_after_and_disable_rechecked_before_resuming(remote, monkeypatch, date):
    answer = offline(remote)
    monkeypatch.setattr(channel_ai, 'now', lambda: 1800000000 + remote.elapsed)

    async def limited(request, **kwargs):
        header = formatdate(channel_ai.now() + 94, usegmt=True) if date else '94'
        return httpx.Response(429, request=request, headers={'Retry-After': header})

    remote.send = limited
    seed('暂停剧')
    scan()
    assert main.ai_usage_snapshot()['retry_seconds'] == 94
    remote.elapsed += 94
    remote.send = answer
    for config in ({'ai_identification_enabled': False}, {'ai_identification_enabled': True, 'ai_daily_request_budget': 0}):
        remote.configure(**config)
        asyncio.run(main.drain_ai_queue(flush=True))
        assert not remote.ai_requests and main.ai_usage_snapshot()['waiting'] == 1
    remote.configure(ai_daily_request_budget=2)
    asyncio.run(main.drain_ai_queue(flush=True))
    matched(row(), 101)
    assert len(remote.ai_requests) == 1 and main.ai_usage_snapshot()['requests'] == 2


def test_growth_timeout_and_legacy_rps(remote, monkeypatch):
    answer = offline(remote, identification_ai_rps=0.5)
    monkeypatch.setattr(channel_ai, 'now', lambda: 1800000000 + remote.elapsed)
    calls = []

    async def send(request, **kwargs):
        inputs = json.loads(json.loads(request.content)['messages'][0]['content'].splitlines()[-1])
        calls.append((len(inputs), channel_ai.now()))
        if len(calls) == 4:
            raise httpx.ReadTimeout('fixture')
        return await answer(request)

    remote.send = send
    result = asyncio.run(main.ai_identify_channel_titles([f'批次剧{i}' for i in range(50)], IMAGE))
    assert all(r.get('title') == NAME for r in result)
    assert [size for size, _ in calls] == [10, 10, 10, 20, 10, 10]
    assert all(b[1] - a[1] == 15 for a, b in zip(calls, calls[1:]))
    assert main.ai_usage_snapshot()['requests'] == 6


def test_legacy_cache_migration_and_negative_ttl(remote, monkeypatch):
    remote.enable_fake_ai()
    remote.duration = 0
    monkeypatch.setattr(channel_ai, 'now', lambda: 1800000000 + remote.elapsed)
    for name, value in [('旧成功', {'title': NAME}), ('旧故障', {'error': 'HTTP 429'})]:
        key = channel_ai.cache_key('https://ai.invalid/v1/chat/completions', 'fixture', name)
        main.CHANNEL_DB.save_identification_cache(key, value, channel_ai.now() + 10, 'ai-title-v2')
    remote.ai_answer = {'title': None}
    for delta, count in [(0, 1), (86399, 1), (86400, 2)]:
        remote.elapsed = delta
        results = asyncio.run(main.ai_identify_channel_titles(['旧成功', '旧故障'], IMAGE))
        assert len(remote.ai_requests) == count and results[0]['title'] == NAME and results[1]['unrecognized']
    assert ai_inputs(remote)[0]['title'] == '旧故障'


def test_single_and_probe_share_budget_and_credentials_stay_private(client, remote):
    remote.enable_fake_ai(ai_daily_request_budget=1)
    seed('人工单条')
    for bad in ({'ai_batch_min_size': 11}, {'ai_batch_max_size': 9}, {'ai_batch_wait_seconds': 61},
                {'ai_max_retries': 3}, {'ai_connect_timeout_seconds': 90, 'ai_read_timeout_seconds': 30},
                {'ai_batch_grow_by': False}, {'ai_identification_enabled': 'false'}):
        assert client.put('/api/settings', json=bad).status_code == 400
    assert 'fixture-only' not in client.get('/api/settings').text
    ok(client.post('/api/settings/ai-test'))

    async def run():
        async with local_api(client) as api:
            ok(await api.post(JOB, json=REF))
            async with asyncio.timeout(3):
                while main.identification_snapshot()['status'] != 'waiting':
                    await asyncio.sleep(.01)
            assert 'fixture-only' not in (await api.get(JOB)).text
            assert (await api.post('/api/settings/ai-test')).status_code == 429
    asyncio.run(run())
    assert main.ai_usage_snapshot()['waiting'] == len(remote.ai_requests) == 1


def test_truncated_array_keeps_finished_member_and_retries_original_index(remote):
    remote.enable_fake_ai()
    remote.duration = 0
    remote.ai_answer = '[{"input_index":0,"title":"' + NAME + '"},{"input_index":1,"tit'
    seed('有效结果')
    seed('待重试', 2)
    scan()
    matched(row(), 101)
    assert not row(2)['tmdb_id'] and main.identification_snapshot()['completed'] == 1
    reopen()
    remote.elapsed += 16
    remote.ai_answer = [{'input_index': 1, 'title': NAME}]
    asyncio.run(main.drain_ai_queue(flush=True))
    assert ai_inputs(remote, 1) == [{'input_index': 1, 'title': '待重试'}]
    matched(row(2), 101)
    assert main.identification_snapshot()['completed'] == 2


def test_interrupted_scan_includes_persisted_ai_references(remote):
    offline(remote, identification_batch_size=1, ai_daily_request_budget=0)
    seed('中断剧')
    seed(NAME, 2)

    async def interrupt(path, params):
        if params.get('query') == NAME:
            raise asyncio.CancelledError

    remote.hook = interrupt
    with pytest.raises(asyncio.CancelledError):
        scan()
    assert main.ai_usage_snapshot()['waiting'] == 1
    reopen()
    remote.hook = None
    remote.configure(ai_daily_request_budget=1)
    scan()
    report = main.identification_snapshot()
    assert report['total'] == report['completed'] == report['matched'] == 2
    assert len(remote.ai_requests) == 1


def test_missing_credentials_keeps_item_waiting_and_config_update_resumes(remote):
    offline(remote)
    remote.configure(ai_api_key='')
    seed('等密钥剧')
    scan()
    assert main.ai_usage_snapshot()['requests'] == 0
    assert main.ai_usage_snapshot()['waiting'] == 1
    assert row()['match_status'] == 'unmatched'

    remote.configure(ai_api_key='fixture-only')

    async def resume():
        main.wake_ai_queue()
        await asyncio.wait_for(main.ai_recognizer().worker, 4)

    asyncio.run(resume())
    matched(row(), 101)
    assert len(remote.ai_requests) == 1
    assert main.ai_usage_snapshot()['waiting'] == 0


def test_queued_reference_updates_all_title_evidence_on_message_edit(remote):
    offline(remote)
    remote.search['旧标题'] = []
    remote.search['新标题'] = []
    asyncio.run(main.store_synced_message('a', live_item(40, '旧标题 2022 EP03'), IMAGE, True))
    before = main.CHANNEL_DB.ai_window(10)
    assert before[0]['title'] == '旧标题' and before[0]['attempts'] == 0

    asyncio.run(main.store_synced_message('a', live_item(40, '新标题 2025 EP07'), IMAGE, True))
    after = main.CHANNEL_DB.ai_window(10)
    ref = main.CHANNEL_DB.ai_members(after[0]['name'])[0]
    assert after[0]['title'] == '新标题'
    assert ref['year'] == '2025' and ref['episode'] == 7
    assert '旧标题' not in ref['original'] and '新标题' in ref['original']
    assert main.CHANNEL_DB.get_message('a', 40)['title'] == '新标题 2025 EP07'


def test_exhausted_ai_failure_is_retryable_from_failed_messages(remote):
    offline(remote, ai_max_retries=0)
    remote.ai_answer = 503
    seed('稍后恢复剧')
    scan()
    failed = row()
    assert failed['match_status'] == 'failed'
    assert '重试' in failed['match_reason'] or '失败' in failed['match_reason']
    assert main.CHANNEL_DB.count_unmatched_identification(retry_failed=True) == 1
    assert main.ai_usage_snapshot()['waiting'] == 0

    remote.ai_answer = {'title': '稍后恢复剧', 'year': 2024}
    remote.search['稍后恢复剧'] = [tv(103, name='稍后恢复剧')]
    remote.elapsed += 16
    reopen()
    asyncio.run(main.backfill_unmatched_channel_messages(retry_failed=True))
    matched(row(), 103, title='稍后恢复剧')
    assert len(remote.ai_requests) == 2
