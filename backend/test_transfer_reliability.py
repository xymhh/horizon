from __future__ import annotations

import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from backend import main
from backend.channel_db import ChannelDatabase


class TransferRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.database = ChannelDatabase(self.root / 'horizon.sqlite')
        self.database_patch = patch.object(main, 'CHANNEL_DB', self.database)
        self.database_patch.start()
        self.ttd_patch = patch.object(main, 'TTD_DB_DIR', self.root / 'ttd')
        self.ttd_patch.start()

    def tearDown(self):
        self.ttd_patch.stop()
        self.database_patch.stop()
        self.temp.cleanup()

    def create_task(self, **values):
        row = {'task_id': 'local', 'dedupe_key': 'episode', 'source_url': 'https://pan.quark.cn/s/share',
               'title': 'Film', 'tmdb_id': 1, 'media_type': 'tv', 'season': 1, 'episode': 1,
               'planned_name': 'Film.mkv', 'size': 4, 'status': 'pending_upload', 'stage': 'cd2_copy',
               **values}
        self.database.create_media_task(row)
        return self.database.get_media_task(row['task_id'])

    def test_lost_response_recovers_from_retained_ttd_store_without_replay(self):
        key = 'a' * 32
        original = {'request_key': key, 'params': {'folder': 'old'}, 'save_settings': False}
        self.database.reserve_ttd_plugin_run('quark-to-115', key, json.dumps(original))
        path = main.TTD_DB_DIR / 'toolbox/plugins/.jobs.sqlite3'
        path.parent.mkdir(parents=True)
        job = {'id': 'remote-job', 'plugin_id': 'quark-to-115', 'status': 'running'}
        with sqlite3.connect(path) as db:
            db.execute('CREATE TABLE jobs(id TEXT PRIMARY KEY,request_key TEXT,public_json TEXT)')
            db.execute('INSERT INTO jobs VALUES(?,?,?)', ('remote-job', key, json.dumps(job)))
        checksum = path.read_bytes()
        # Reopening Horizon simulates recovery after process death.
        reopened = ChannelDatabase(self.database.path)
        network = AsyncMock(return_value={'jobs': []})
        with patch.object(main, 'CHANNEL_DB', reopened), patch.object(main, 'ttd_request', network):
            self.assertEqual(asyncio.run(main.reconcile_ttd_plugin_runs()), 1)
        row = reopened.get_ttd_plugin_run(key)
        self.assertEqual(row['job_id'], 'remote-job')
        self.assertEqual(json.loads(row['payload_json']), original)
        self.assertEqual(path.read_bytes(), checksum)
        self.assertTrue(all(call.args[0] == 'GET' for call in network.await_args_list))

    def test_uncertain_ttd_run_never_uses_changed_settings_or_replays_after_eviction(self):
        key = 'b' * 32
        original = {'request_key': key, 'params': {'folder': 'old'}, 'save_settings': False}
        self.database.reserve_ttd_plugin_run('quark-to-115', key, json.dumps(original))
        network = AsyncMock(side_effect=[{'params': {'folder': 'changed'}}, {'jobs': []}])
        with patch.object(main, 'ttd_request', network):
            result = asyncio.run(main.trigger_ttd_plugin_cycle())
        self.assertFalse(result['triggered'])
        self.assertEqual(result['request_key'], key)
        self.assertEqual(json.loads(self.database.get_ttd_plugin_run(key)['payload_json']), original)
        self.assertTrue(all(call.args[0] == 'GET' for call in network.await_args_list))

    def test_ttd_acceptance_update_failure_retains_original_intent(self):
        network = AsyncMock(side_effect=[{'params': {'folder': 'old'}}, {'job_id': 'created'}])
        with patch.object(main, 'ttd_request', network), patch.object(self.database, 'mark_ttd_plugin_run_accepted', side_effect=sqlite3.OperationalError('disk full')):
            result = asyncio.run(main.trigger_ttd_plugin_cycle())
        row = self.database.get_ttd_plugin_run(result['request_key'])
        self.assertEqual(row['status'], 'pending_reconciliation')
        self.assertEqual(json.loads(row['payload_json']), network.await_args_list[1].args[2])

    def test_gopeed_path_marker_binds_only_unique_remote_task(self):
        self.create_task(status='pending_reconciliation', stage='submit')
        remote = {'id': 'remote', 'meta': {'opts': {'path': main.horizon_download_path(), 'name': main.gopeed_reconciliation_name('local', 'Film.mkv')}}}
        network = AsyncMock(return_value=[remote, dict(remote, id='other')])
        with patch.object(main, 'gopeed_request', network):
            self.assertEqual(asyncio.run(main.reconcile_gopeed_submissions()), 0)
        network.return_value = [remote]
        with patch.object(main, 'gopeed_request', network):
            self.assertEqual(asyncio.run(main.reconcile_gopeed_submissions()), 1)
        self.assertEqual(self.database.get_media_task('local')['gopeed_task_id'], 'remote')
        self.assertFalse(main.gopeed_reconciliation_matches({'meta': {'opts': {'path': '/app/Downloads/horizon', 'name': 'Film [horizon-other].mkv'}}}, 'local', 'Film.mkv'))
        self.assertTrue(main.gopeed_reconciliation_matches({'meta': {'opts': {'path': '/app/Downloads/horizon-local', 'name': 'Film.mkv'}}}, 'local'))

    def test_download_subdirectory_uses_configured_root_mapping_and_legacy_fallback(self):
        downloads = self.root / 'horizon-downloads'
        nested = downloads / 'horizon-local'
        nested.mkdir(parents=True)
        source = nested / 'Film.mp4'
        source.write_bytes(b'media')
        task = {'meta': {'opts': {'path': '/gopeed/downloads/horizon-local', 'name': 'Film.mp4'}}}
        with patch.object(main, 'DOWNLOADS_DIR', downloads), patch.object(main, 'GOPEED_DOWNLOAD_PATH', '/gopeed/downloads'):
            self.assertEqual(main.horizon_download_path(), '/gopeed/downloads/horizon')
            self.assertEqual(main.locate_gopeed_download(task, {'planned_name': 'Film.mp4'}), source)
            self.assertTrue(main.gopeed_reconciliation_matches(task, 'local'))
            legacy = downloads / 'Film [horizon-old].mkv'
            legacy.write_bytes(b'media')
            legacy_task = {'meta': {'opts': {'name': 'Film [horizon-old]'}}}
            self.assertTrue(main.gopeed_reconciliation_matches(legacy_task, 'old'))
            self.assertEqual(main.locate_gopeed_download(legacy_task, {}), legacy)
            shared = downloads / 'horizon'
            shared.mkdir()
            tagged = shared / main.gopeed_reconciliation_name('local', 'Film.mp4')
            tagged.write_bytes(b'media')
            shared_task = {'meta': {'opts': {'path': '/gopeed/downloads/horizon', 'name': tagged.name}}}
            self.assertEqual(main.locate_gopeed_download(shared_task, {'planned_name': 'Film.mp4'}), tagged)
            self.assertTrue(main.gopeed_reconciliation_matches(shared_task, 'local', 'Film.mp4'))
            main.remove_empty_legacy_task_dir(tagged)
            self.assertTrue(shared.exists())
            empty_legacy = downloads / 'horizon-done'
            empty_legacy.mkdir()
            main.remove_empty_legacy_task_dir(empty_legacy / 'Film.mp4')
            self.assertFalse(empty_legacy.exists())

    def test_uncertain_gopeed_submissions_consume_download_slots(self):
        self.create_task(status='pending_reconciliation', stage='submit')
        self.create_task(task_id='waiting', dedupe_key='waiting', status='pending_download', stage='download', gopeed_req='{"url":"file"}')
        submit = AsyncMock()
        with patch.object(main, 'get_settings_data', AsyncMock(return_value={'max_downloads': 1})), patch.object(main, 'submit_gopeed_resolved_file', submit):
            self.assertEqual(asyncio.run(main.start_pending_episode_downloads()), 0)
        submit.assert_not_awaited()

    def test_stale_gopeed_submission_fails_and_frees_download_slot(self):
        self.create_task(status='pending_reconciliation', stage='submit')
        with sqlite3.connect(self.database.path) as db:
            db.execute("UPDATE media_transfer_tasks SET updated_at='2026-01-01T00:00:00+00:00' WHERE task_id='local'")
        self.create_task(task_id='waiting', dedupe_key='waiting', status='pending_download', stage='download', gopeed_req='{"url":"file"}')
        network = AsyncMock(return_value=[])
        with patch.object(main, 'gopeed_request', network):
            self.assertEqual(asyncio.run(main.reconcile_gopeed_submissions()), 1)
        row = self.database.get_media_task('local')
        self.assertEqual(row['status'], 'failed')
        self.assertEqual(row['stage'], 'download')
        submit = AsyncMock(return_value='remote-waiting')
        with patch.object(main, 'get_settings_data', AsyncMock(return_value={'max_downloads': 1})), patch.object(main, 'submit_gopeed_resolved_file', submit), patch.object(main, 'DOWNLOADS_DIR', Path.home()):
            self.assertEqual(asyncio.run(main.start_pending_episode_downloads()), 1)
        submit.assert_awaited_once()
        self.assertEqual(self.database.get_media_task('waiting')['status'], 'downloading')

    def test_upload_submission_write_failure_prevents_copy(self):
        row = self.create_task(stage='upload')
        source = self.root / 'Film.mkv'
        source.write_bytes(b'data')
        copy = AsyncMock()
        with patch.object(self.database, 'update_media_task', side_effect=sqlite3.OperationalError('disk full')), patch.object(main, '_copy_file_to_shared_cloud', copy):
            with self.assertRaises(sqlite3.OperationalError):
                asyncio.run(main.copy_media_task_to_cd2(row['task_id'], source))
        copy.assert_not_awaited()
        self.assertTrue(source.exists())

    def test_upload_copy_failure_and_restart_do_not_overwrite_cloud_file(self):
        row = self.create_task(stage='upload')
        source = self.root / 'Film.mkv'
        source.write_bytes(b'data')
        copy = AsyncMock(side_effect=OSError('write uncertain'))
        with patch.object(main, '_copy_file_to_shared_cloud', copy), patch.object(main, 'get_settings_data', AsyncMock(return_value={'cd2_upload_dir': '/cloud'})):
            asyncio.run(main.copy_media_task_to_cd2(row['task_id'], source))
            reopened = ChannelDatabase(self.database.path)
            saved = reopened.get_media_task(row['task_id'])
            self.assertEqual(saved['stage'], 'cd2_copy')
            with patch.object(main, 'CHANNEL_DB', reopened):
                asyncio.run(main._owned_upload_step(saved, asyncio.Semaphore(1), {}, {}))
        self.assertEqual(copy.await_count, 1)
        self.assertTrue(source.exists())
        self.assertNotEqual(saved['status'], 'done')

    def test_cloud_copy_is_direct_and_never_overwrites_existing_target(self):
        source = self.root / 'Film.mp4'
        source.write_bytes(b'data')
        cloud = self.root / 'cloud'
        with patch.object(main.os, 'replace', side_effect=AssertionError('no staging rename')):
            target = asyncio.run(main._copy_file_to_shared_cloud(source, str(cloud)))
        self.assertEqual(target.name, 'Film.mp4')
        self.assertEqual(list(cloud.iterdir()), [target])
        with self.assertRaises(FileExistsError):
            asyncio.run(main._copy_file_to_shared_cloud(source, str(cloud)))
        self.assertEqual(target.read_bytes(), b'data')
        self.assertTrue(source.exists())

    def test_cd2_finish_alone_never_completes_upload_and_errors_retain_source(self):
        source = self.root / 'Film.mkv'
        source.write_bytes(b'data')
        row = self.create_task(download_path=str(source))
        finish = AsyncMock()
        with patch.object(main, '_finish_owned_upload', finish):
            asyncio.run(main._owned_upload_step(row, asyncio.Semaphore(1), {'Film.mkv': {'status': 'done'}}, {'Film.mkv': 'uploading'}))
        finish.assert_not_awaited()
        asyncio.run(main._owned_upload_step(row, asyncio.Semaphore(1), {'Film.mkv': {'status': 'failed', 'error': 'FatalError'}}, {'Film.mkv': 'done'}))
        self.assertEqual(self.database.get_media_task('local')['status'], 'failed')
        self.assertTrue(source.exists())

    def test_115_size_mismatch_never_cleans_source(self):
        row = self.create_task()
        finish = AsyncMock()
        with patch.object(main, '_finish_owned_upload', finish):
            asyncio.run(main._owned_upload_step(row, asyncio.Semaphore(1), {}, {'Film.mkv': 'size_mismatch'}))
        finish.assert_not_awaited()
        self.assertEqual(self.database.get_media_task('local')['status'], 'pending_upload')

    def test_media_extension_comes_from_container_and_streams_persist(self):
        source = self.root / 'Film.wrong'
        source.write_bytes(b'data')
        row = self.create_task(stage='download', status='downloading', download_path=str(source), gopeed_task_id='remote')
        metadata = {'format': {'format_name': 'mov,mp4,m4a,3gp,3g2,mj2'}, 'streams': [{'codec_type': 'video', 'codec_name': 'h264', 'width': 1920, 'height': 1080}]}
        with patch.object(main, 'locate_gopeed_download', return_value=source), patch.object(main, 'ffprobe_metadata', AsyncMock(return_value=metadata)):
            asyncio.run(main._owned_download_step(row, {'status': 'done'}, asyncio.Semaphore(1)))
        saved = self.database.get_media_task('local')
        self.assertTrue(saved['planned_name'].endswith('.mp4'))
        self.assertNotIn('[horizon-', saved['planned_name'])
        self.assertEqual(json.loads(saved['media_metadata']), metadata)

    def test_recovered_upload_completion_retains_source_and_backup(self):
        source = self.root / 'Film.mkv'
        source.write_bytes(b'data')
        backup = self.root / 'old-target.mkv'
        backup.write_bytes(b'old target')
        row = self.create_task(download_path=str(source))
        self.database.update_media_task('local', upload_backup_path=str(backup))
        asyncio.run(main._finish_owned_upload('local', source, 4))
        saved = self.database.get_media_task('local')
        self.assertEqual(saved['status'], 'done')
        self.assertEqual(saved['download_path'], str(source))
        self.assertEqual(source.read_bytes(), b'data')
        self.assertEqual(backup.read_bytes(), b'old target')

    def test_task_retry_queues_background_upload_recovery(self):
        from fastapi.testclient import TestClient
        downloads = self.root / 'downloads'
        downloads.mkdir()
        source = downloads / 'Film.mkv'
        source.write_bytes(b'data')
        self.create_task(stage='cd2_copy', download_path=str(source))
        with patch.object(main, 'DOWNLOADS_DIR', downloads), patch.object(main, 'ADMIN_PASSWORD', 'test-password'), patch.object(main, '_task_action_gopeed_map', AsyncMock(return_value={})), patch.object(main, 'copy_media_task_to_cd2', AsyncMock()) as copy:
            client = TestClient(main.app)
            client.post('/api/login', json={'credential': 'test-password'})
            response = client.post('/api/task-actions', json={'action': 'retry', 'ids': ['local']})
        self.assertTrue(response.json()['ok'])
        self.assertEqual(self.database.get_media_task('local')['stage'], 'upload_recovery')
        copy.assert_not_awaited()

    def test_task_retry_never_resubmits_uncertain_gopeed_submission(self):
        from fastapi.testclient import TestClient
        self.create_task(stage='submit', status='pending_reconciliation', gopeed_req='{"url":"file"}')
        with patch.object(main, 'ADMIN_PASSWORD', 'test-password'), patch.object(main, '_task_action_gopeed_map', AsyncMock(return_value={})), patch.object(main, 'start_pending_episode_downloads', AsyncMock()) as start:
            client = TestClient(main.app)
            client.post('/api/login', json={'credential': 'test-password'})
            response = client.post('/api/task-actions', json={'action': 'retry', 'ids': ['local']})
        self.assertFalse(response.json()['ok'])
        self.assertEqual(self.database.get_media_task('local')['stage'], 'submit')
        start.assert_not_awaited()

    def test_recovery_preserves_existing_target_and_waits_for_fresh_115_state(self):
        downloads = self.root / 'downloads'
        downloads.mkdir()
        source = downloads / 'Film.mkv'
        source.write_bytes(b'data')
        destination = self.root / 'cloud'
        destination.mkdir()
        target = destination / source.name
        target.write_bytes(b'old target data')
        row = self.create_task(stage='upload_recovery', download_path=str(source))
        with patch.object(main, 'DOWNLOADS_DIR', downloads), patch.object(main, 'get_settings_data', AsyncMock(return_value={'cd2_upload_dir': str(destination)})):
            asyncio.run(main.recover_owned_upload(row, False, {}, {'Film.mkv': 'uploading'}))
            self.assertTrue(target.exists())
            asyncio.run(main.recover_owned_upload(row, True, {'Film.mkv': {'status': 'uploading'}}, {'Film.mkv': 'uploading'}))
            self.assertTrue(target.exists())
            asyncio.run(main.recover_owned_upload(row, True, {}, {'Film.mkv': 'uploading'}))
            saved = self.database.get_media_task('local')
            backup = Path(saved['upload_backup_path'])
            self.assertEqual(backup.read_bytes(), b'old target data')
            self.assertFalse(target.exists())
            self.assertEqual(saved['stage'], 'upload_recovery')
            # A process restart must recover the persisted backup location.
            reopened = ChannelDatabase(self.database.path)
            with patch.object(main, 'CHANNEL_DB', reopened):
                asyncio.run(main.recover_owned_upload(saved, True, {}, {'Film.mkv': 'uploading'}))
                self.assertEqual(reopened.get_media_task('local')['stage'], 'upload_recovery')
                asyncio.run(main.recover_owned_upload(saved, True, {}, {}))
                self.assertEqual(reopened.get_media_task('local')['stage'], 'upload')
            self.assertEqual(source.read_bytes(), b'data')
            self.assertEqual(backup.read_bytes(), b'old target data')

    def test_recovery_backup_intent_write_failure_never_moves_target(self):
        downloads = self.root / 'downloads'
        downloads.mkdir()
        source = downloads / 'Film.mkv'
        source.write_bytes(b'data')
        destination = self.root / 'cloud'
        destination.mkdir()
        target = destination / source.name
        target.write_bytes(b'old data')
        row = self.create_task(stage='upload_recovery', download_path=str(source))
        with patch.object(main, 'DOWNLOADS_DIR', downloads), patch.object(main, 'get_settings_data', AsyncMock(return_value={'cd2_upload_dir': str(destination)})), patch.object(self.database, 'update_media_task', side_effect=sqlite3.OperationalError('disk full')):
            with self.assertRaises(sqlite3.OperationalError):
                asyncio.run(main.recover_owned_upload(row, True, {}, {}))
        self.assertEqual(target.read_bytes(), b'old data')
        self.assertEqual(source.read_bytes(), b'data')

    def test_repeated_share_does_not_recreate_completed_episodes(self):
        self.create_task(status='done', stage='done')
        start = AsyncMock()
        with patch.object(main, 'start_pending_episode_downloads', start), patch.object(main, 'get_emby_missing_data', AsyncMock(return_value={'configured': True, 'matched': True, 'missing': [{'season': 1, 'episode': 1}]})):
            result = asyncio.run(main.enqueue_episode_share(source_url='https://pan.quark.cn/s/share', title='Film', tmdb_id=1, year='2024', channel_id='', message_id=None, source='manual', resolved_files=[{'name': 'S01E01.mp4', 'size': 4, 'req': {'url': 'file'}}]))
        self.assertEqual(result['created_count'], 0)
        self.assertEqual(result['skipped_count'], 1)
        self.assertEqual(len(self.database.list_media_tasks()), 1)

    def test_115_retrieval_requires_exact_size_and_preserves_uploading_precedence(self):
        class Response:
            def raise_for_status(self):
                pass
            def json(self):
                return {'state': True, 'data': [
                    {'n': 'Wrong.mkv', 's': 3},
                    {'n': 'Both.mkv**..uploading', 's': 4},
                    {'n': 'Both.mkv', 's': 4},
                    {'n': 'Good.mkv', 's': 4},
                ]}
        client = AsyncMock()
        client.__aenter__.return_value = client
        client.get.return_value = Response()
        with patch.object(main, 'read_ttd_user_env', AsyncMock(return_value={'ENV_115_COOKIES': 'test', 'ENV_115_UPLOAD_PID': 'folder'})), patch.object(main.httpx, 'AsyncClient', return_value=client):
            states = asyncio.run(main.get_115_upload_states({'Wrong.mkv': 4, 'Both.mkv': 4, 'Good.mkv': 4}))
        self.assertEqual(states, {'Wrong.mkv': 'size_mismatch', 'Both.mkv': 'uploading', 'Good.mkv': 'done'})

    def test_two_session_copies_cannot_unlink_an_active_database(self):
        source = self.root / 'source.session'
        with sqlite3.connect(source) as db:
            db.execute('CREATE TABLE session(value TEXT)')
        with patch.object(main, 'TG_SESSION_WORK_ROOT', self.root / 'sessions'):
            first_dir, first = asyncio.run(main.copy_tg_session_to_writable(source, 'read'))
            connection = sqlite3.connect(first)
            try:
                second_dir, _ = asyncio.run(main.copy_tg_session_to_writable(source, 'read'))
                connection.execute('INSERT INTO session VALUES(?)', ('safe',))
                connection.commit()
                self.assertNotEqual(first_dir, second_dir)
                self.assertTrue(first.is_file())
            finally:
                connection.close()


if __name__ == '__main__':
    unittest.main()

    def test_enqueue_only_missing_episodes_22_to_24(self):
        files = [{"name": f"S01E{ep:02d}.mkv", "path": "", "size": 10, "req": {"url": f"https://file/{ep}"}} for ep in range(1, 25)]
        missing = {(1, ep) for ep in range(22, 41)}
        with patch.object(main, "start_pending_episode_downloads", AsyncMock(return_value=0)):
            result = asyncio.run(main.enqueue_episode_share(
                source_url="https://pan.quark.cn/s/share24", title="新聊斋", tmdb_id=284200,
                year="2026", channel_id="", message_id=None, source="manual",
                resolved_files=files, emby_missing=missing))
        self.assertEqual([e["episode"] for e in result["created_episodes"]], [22, 23, 24])
        self.assertEqual(result["skipped_count"], 21)
        self.assertEqual(sorted(t["episode"] for t in self.database.list_media_tasks()), [22, 23, 24])


class EmbyAbsentSeriesTest(unittest.TestCase):
    def test_series_absent_from_emby_creates_all_episodes(self):
        import asyncio
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db = main.CHANNEL_DB
            main.CHANNEL_DB = ChannelDatabase(Path(folder) / "messages.sqlite")
            files = [{"name": f"S02E0{i}.mkv", "size": 10, "req": {"url": f"https://file/{i}"}} for i in (1, 2, 3)]
            try:
                with patch.object(main, "get_emby_missing_data", AsyncMock(return_value={"configured": True, "matched": False, "missing": [{"season": 2, "episode": 1}], "count": 1})), \
                     patch.object(main, "start_pending_episode_downloads", AsyncMock()):
                    result = asyncio.run(main.enqueue_episode_share(source_url="https://pan.quark.cn/s/share", title="第一序列", tmdb_id=999, year="2026", channel_id="", message_id=None, source="telegram", resolved_files=files))
                self.assertEqual(result["created_count"], 3)
                self.assertEqual(result["skipped_count"], 0)
            finally:
                main.CHANNEL_DB = old_db

    def test_unaired_on_tmdb_but_in_share_still_transfers(self):
        # TMDB last aired S02E02, share already has E03: display missing
        # excludes E03, transfer filtering must include it.
        import asyncio
        from unittest.mock import AsyncMock, patch
        payload = {"configured": True, "matched": True,
                   "missing": [{"season": 2, "episode": 1}, {"season": 2, "episode": 2}],
                   "transferable_missing": [{"season": 2, "episode": 1}, {"season": 2, "episode": 2},
                                            {"season": 2, "episode": 3}]}
        with patch.object(main, "get_emby_missing_data", AsyncMock(return_value=payload)):
            allowed = asyncio.run(main.require_emby_missing(230246))
        self.assertIn((2, 3), allowed)

    def test_emby_connection_error_still_blocks(self):
        import asyncio
        from unittest.mock import AsyncMock, patch
        from fastapi import HTTPException
        with patch.object(main, "get_emby_missing_data", AsyncMock(return_value={"configured": True, "matched": False, "missing": [], "error": "Emby 暂时不可用"})):
            with self.assertRaises(HTTPException) as error:
                asyncio.run(main.require_emby_missing(999))
        self.assertEqual(error.exception.status_code, 503)


class TitleSeasonHintTest(unittest.TestCase):
    def test_season2_title_with_seasonless_files_creates_s02(self):
        import asyncio
        from unittest.mock import AsyncMock, patch
        with tempfile.TemporaryDirectory() as folder:
            old_db = main.CHANNEL_DB
            main.CHANNEL_DB = ChannelDatabase(Path(folder) / "messages.sqlite")
            files = [{"name": f"0{i}-第{i}话-4K.mp4", "size": 10, "req": {"url": f"https://file/{i}"}} for i in (1, 2, 3)]
            try:
                with patch.object(main, "start_pending_episode_downloads", AsyncMock(return_value=0)):
                    result = asyncio.run(main.enqueue_episode_share(
                        source_url="https://pan.quark.cn/s/share", title="第一序列", tmdb_id=230246,
                        year="2023", channel_id="", message_id=None, source="auto",
                        resolved_files=files, emby_missing={(1, 1), (2, 1), (2, 2), (2, 3)},
                        season_hint=main.parse_title_season("第一序列 第二季(2026) 更至03集")))
                self.assertEqual(result["created_episodes"],
                                 [{"season": 2, "episode": 1}, {"season": 2, "episode": 2}, {"season": 2, "episode": 3}])
                self.assertTrue(all("S02E" in t["planned_name"] for t in main.CHANNEL_DB.list_media_tasks()))
            finally:
                main.CHANNEL_DB = old_db
