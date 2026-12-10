"""The scheduled runner: stale posts, retries, uncertain outcomes, token and hosting checks."""
import json
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from repertica_instagram.__main__ import main
from repertica_instagram.mcp import rpc_response
from repertica_instagram.meta import MetaAPI, MetaError, MetaPrePublishError
from repertica_instagram.onboarding import read_token_status, refresh_instagram_token
from repertica_instagram.r2 import R2Uploader
from repertica_instagram.settings import Settings
from support import FakeUploader, connected_settings, make_post, meta_factory, ready_service, settings_for

NOW = datetime(2099, 5, 10, 16, 0, tzinfo=timezone.utc)
SAMPLE = [{'layout': 'cover', 'title': 'Uno'}, {'layout': 'content', 'title': 'Due', 'body': 'Testo'}]


def due_job(service, minutes_ago=0, now=NOW):
    """An approved draft with a job whose time was `minutes_ago` before `now`."""
    draft = service.create_carousel(SAMPLE, 'Caption')['id']
    service.store.approve(draft)
    job = service.store.schedule(draft, (now - timedelta(minutes=minutes_ago)).isoformat())
    return draft, job


def job_row(service, job_id):
    return next(j for j in service.list_scheduled() if j['id'] == job_id)


class TestRunDue(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)

    def test_on_time_job_is_published_once(self):
        service, posted = ready_service(self._dir.name)
        draft, job = due_job(service, minutes_ago=2)
        results = service.run_due(NOW)
        self.assertEqual([r['status'] for r in results], ['published'])
        self.assertEqual(len(posted), 1)
        self.assertEqual(service.run_due(NOW), [])
        self.assertEqual(len(posted), 1)
        self.assertEqual(service.store.record(draft)['publish_state'], 'published')

    def test_a_stale_post_is_skipped_not_published(self):
        service, posted = ready_service(self._dir.name)        # grace window: 120 minutes
        draft, job = due_job(service, minutes_ago=300)         # the PC was off for 5 hours
        results = service.run_due(NOW)
        self.assertEqual(results[0]['status'], 'missed')
        self.assertEqual(posted, [])
        self.assertEqual(job_row(service, job)['status'], 'missed')
        self.assertEqual(service.store.record(draft)['publish_state'], 'draft')    # untouched, can be rescheduled
        self.assertEqual(service.run_due(NOW), [])

    def test_grace_window_is_configurable(self):
        service, posted = ready_service(self._dir.name, late_grace_minutes=10)
        due_job(service, minutes_ago=30)
        self.assertEqual(service.run_due(NOW)[0]['status'], 'missed')
        later, _ = ready_service(self._dir.name + '-b', late_grace_minutes=60)
        due_job(later, minutes_ago=30)
        self.assertEqual(later.run_due(NOW)[0]['status'], 'published')

    def test_failure_before_anything_was_sent_is_retried_later(self):
        service, posted = ready_service(self._dir.name, outcomes=['identity_fail'])
        draft, job = due_job(service, minutes_ago=1)
        first = service.run_due(NOW)[0]
        self.assertEqual((first['status'], first['attempt']), ('retry_scheduled', 1))
        row = job_row(service, job)
        self.assertEqual(row['status'], 'scheduled')
        self.assertEqual(service.store.record(draft)['publish_state'], 'draft')
        self.assertEqual(service.run_due(NOW + timedelta(minutes=1)), [])          # not before the pause
        again = service.run_due(NOW + timedelta(minutes=6))
        self.assertEqual([r['status'] for r in again], ['published'])
        self.assertEqual(len(posted), 1)

    def test_meta_error_before_publish_releases_the_draft_and_retries(self):
        service, posted = ready_service(self._dir.name, outcomes=['pre', 'ok'])
        draft, job = due_job(service, minutes_ago=1)
        self.assertEqual(service.run_due(NOW)[0]['status'], 'retry_scheduled')
        self.assertEqual(service.store.record(draft)['publish_state'], 'draft')
        self.assertEqual(service.run_due(NOW + timedelta(minutes=6))[0]['status'], 'published')
        self.assertEqual(len(posted), 1)

    def test_retries_stop_after_three_attempts_with_a_clear_failure(self):
        service, posted = ready_service(self._dir.name, outcomes=['pre', 'pre', 'pre', 'ok'], late_grace_minutes=240)
        draft, job = due_job(service, minutes_ago=1)
        statuses = [service.run_due(NOW + timedelta(minutes=m))[0]['status'] for m in (0, 6, 25)]
        self.assertEqual(statuses, ['retry_scheduled', 'retry_scheduled', 'failed'])
        self.assertEqual(job_row(service, job)['status'], 'failed')
        self.assertEqual(posted, [])
        self.assertEqual(service.store.record(draft)['publish_state'], 'draft')    # can be rescheduled

    def test_retry_never_goes_beyond_the_grace_window(self):
        service, posted = ready_service(self._dir.name, outcomes=['identity_fail'], late_grace_minutes=10)
        due_job(service, minutes_ago=8)                          # a 5-minute retry would land 13 minutes late
        self.assertEqual(service.run_due(NOW)[0]['status'], 'failed')

    def test_an_uncertain_publish_is_never_retried(self):
        service, posted = ready_service(self._dir.name, outcomes=['uncertain', 'ok'])
        draft, job = due_job(service, minutes_ago=1)
        result = service.run_due(NOW)[0]
        self.assertEqual(result['status'], 'needs_review')
        self.assertEqual(job_row(service, job)['status'], 'needs_review')
        self.assertEqual(service.store.record(draft)['publish_state'], 'needs_review')
        self.assertEqual(service.run_due(NOW + timedelta(hours=1)), [])
        self.assertEqual(posted, [])

    def test_job_stuck_running_after_a_crash_becomes_needs_review(self):
        service, posted = ready_service(self._dir.name)
        draft, job = due_job(service, minutes_ago=100)
        service.store.claim_due(NOW.isoformat())                 # a process claimed it ...
        service.store.claim_publish(draft)                       # ... started publishing ...
        with service.store.connect() as con:                     # ... and the PC lost power
            con.execute("UPDATE jobs SET claimed_at=? WHERE id=?", ((NOW - timedelta(hours=2)).isoformat(), job))
        service.run_due(NOW)
        self.assertEqual(job_row(service, job)['status'], 'needs_review')
        self.assertEqual(service.store.record(draft)['publish_state'], 'needs_review')
        self.assertEqual(posted, [])

    def test_heartbeat_and_log(self):
        service, _ = ready_service(self._dir.name)
        checks = lambda: {c['id']: c['status'] for c in service.readiness(NOW)['checks']}
        self.assertEqual(checks()['scheduler'], 'warn')          # never ran
        due_job(service, minutes_ago=1)
        service.run_due(NOW)
        self.assertEqual(checks()['scheduler'], 'ok')
        self.assertIn('published', (Path(self._dir.name) / 'logs' / 'run-due.log').read_text(encoding='utf-8'))
        stale = {c['id']: c['status'] for c in service.readiness(NOW + timedelta(hours=1))['checks']}
        self.assertNotEqual(stale['scheduler'], 'ok')            # the last round is over 20 minutes old

    def test_scheduled_posts_with_a_dead_scheduler_make_readiness_fail(self):
        service, _ = ready_service(self._dir.name)
        draft = service.create_carousel(SAMPLE, 'Caption')['id']
        service.store.approve(draft)
        service.store.schedule(draft, (datetime.now(timezone.utc) + timedelta(days=1)).isoformat())
        report = service.readiness()
        self.assertFalse(report['ready_for_scheduled_posts'])
        installer = 'install-mac-agent' if sys.platform == 'darwin' else 'install-windows-task'
        self.assertIn(installer, [c for c in report['checks'] if c['id'] == 'scheduler'][0]['action'])

    def test_old_databases_are_migrated_in_place(self):
        import sqlite3
        db = Path(self._dir.name) / 'repertica.db'
        con = sqlite3.connect(db)
        con.executescript('''CREATE TABLE drafts (id TEXT PRIMARY KEY, manifest_path TEXT NOT NULL, created_at TEXT NOT NULL,
            approved_digest TEXT, approved_at TEXT, publish_state TEXT NOT NULL DEFAULT 'draft', media_id TEXT,
            published_at TEXT, last_error TEXT);
            CREATE TABLE jobs (id TEXT PRIMARY KEY, draft_id TEXT NOT NULL, publish_at TEXT NOT NULL, public_urls TEXT,
            status TEXT NOT NULL DEFAULT 'scheduled', created_at TEXT NOT NULL, claimed_at TEXT, finished_at TEXT,
            last_error TEXT, media_id TEXT);
            INSERT INTO drafts(id,manifest_path,created_at) VALUES('old','x','2026-01-01');
            INSERT INTO jobs(id,draft_id,publish_at,created_at) VALUES('j','old','2026-01-01','2026-01-01');''')
        con.commit(); con.close()
        service, _ = ready_service(self._dir.name)
        self.assertEqual(service.list_scheduled()[0]['attempts'], 0)
        self.assertEqual(service.list_drafts()[0]['id'], 'old')

    def test_a_database_from_before_the_comment_automations_gets_their_tables_and_keeps_its_rows(self):
        import sqlite3
        from repertica_instagram.automation_store import AutomationStore
        db = Path(self._dir.name) / 'repertica.db'
        con = sqlite3.connect(db)
        con.executescript('''CREATE TABLE drafts (id TEXT PRIMARY KEY, manifest_path TEXT NOT NULL, created_at TEXT NOT NULL,
            approved_digest TEXT, approved_at TEXT, publish_state TEXT NOT NULL DEFAULT 'draft', media_id TEXT,
            published_at TEXT, last_error TEXT);
            INSERT INTO drafts(id,manifest_path,created_at,publish_state) VALUES('keep','x','2026-01-01','approved');''')
        con.commit(); con.close()
        service, posted = ready_service(self._dir.name)
        con = sqlite3.connect(db)
        tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        con.close()
        self.assertGreaterEqual(tables, {'automations', 'automation_events', 'automation_media', 'automation_state'})
        autos = AutomationStore(service.store)
        self.assertEqual(autos.list(), [])
        self.assertEqual(autos.counts(), {})
        self.assertEqual(autos.dm_attempts_since('2026-01-01T00:00:00+00:00'), 0)
        record = service.store.record('keep')
        self.assertEqual((record['id'], record['publish_state']), ('keep', 'approved'))      # nothing of the old data moved
        self.assertEqual(service.run_due(NOW), [])             # a round without automations has nothing to do and posts nothing
        self.assertEqual(posted, [])


class TestResolve(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.service, self.posted = ready_service(self._dir.name, outcomes=['uncertain'])
        self.draft, self.job = due_job(self.service, minutes_ago=1)
        self.service.run_due(NOW)

    def test_owner_confirms_the_post_is_online(self):
        self.service.resolve(self.draft, True, '17900000001')
        record = self.service.store.record(self.draft)
        self.assertEqual((record['publish_state'], record['media_id']), ('published', '17900000001'))
        with self.assertRaisesRegex(ValueError, 'già pubblicata'):
            self.service.publish(self.draft)

    def test_owner_confirms_it_is_not_online_and_must_approve_again(self):
        self.service.resolve(self.draft, False)
        self.assertEqual(self.service.store.record(self.draft)['publish_state'], 'draft')
        with self.assertRaisesRegex(ValueError, 'approvata'):
            self.service.publish(self.draft)
        self.service.store.approve(self.draft)
        self.assertEqual(self.service.publish(self.draft)['state'], 'published')

    def test_only_uncertain_drafts_can_be_resolved(self):
        fresh = self.service.create_carousel(SAMPLE, 'Altra')['id']
        with self.assertRaisesRegex(ValueError, 'needs_review'):
            self.service.resolve(fresh, True)


class TestMetaBehaviour(unittest.TestCase):
    def api(self, handler):
        class Response:
            def __init__(self, data): self.data = data
            def __enter__(self): return self
            def __exit__(self, *args): return None
            def read(self, *args): return json.dumps(self.data).encode()
        calls = []
        def opener(request, timeout):
            calls.append((request.get_method(), request.full_url))
            return Response(handler(request))
        sleeps = []
        api = MetaAPI(connected_settings(tempfile.gettempdir()), opener=opener, sleep=sleeps.append)
        return api, calls, sleeps

    def test_container_never_ready_waits_about_five_minutes_then_fails_before_publishing(self):
        def handler(request):
            if request.get_method() == 'GET': return {'status_code': 'IN_PROGRESS'}
            return {'id': '5551'}
        api, calls, sleeps = self.api(handler)
        with self.assertRaises(MetaPrePublishError):
            api.publish_carousel(['https://media.example.com/a.jpg', 'https://media.example.com/b.jpg'], 'c')
        self.assertTrue(240 <= sum(sleeps) <= 330, sum(sleeps))
        self.assertFalse(any('media_publish' in url for _, url in calls))

    def test_failure_of_media_publish_itself_is_uncertain_not_safe_to_retry(self):
        def handler(request):
            if 'media_publish' in request.full_url: raise OSError('connection reset')
            if request.get_method() == 'GET': return {'status_code': 'FINISHED'}
            return {'id': '5551'}
        api, calls, sleeps = self.api(handler)
        with self.assertRaises(MetaError) as caught:
            api.publish_carousel(['https://media.example.com/a.jpg', 'https://media.example.com/b.jpg'], 'c')
        self.assertNotIsInstance(caught.exception, MetaPrePublishError)

    def test_refresh_uses_the_documented_unversioned_endpoint(self):
        api, calls, _ = self.api(lambda request: {'access_token': 'NEWTOKEN' + 'x' * 30, 'token_type': 'bearer', 'expires_in': 5183944})
        token, seconds = api.refresh_token()
        self.assertEqual(seconds, 5183944)
        method, url = calls[0]
        self.assertTrue(url.startswith('https://graph.instagram.com/refresh_access_token?'), url)
        self.assertIn('grant_type=ig_refresh_token', url)

    def test_refresh_rejects_nonsense_responses(self):
        api, _, _ = self.api(lambda request: {'expires_in': 'soon'})
        with self.assertRaisesRegex(MetaError, 'non valida'):
            api.refresh_token()


class TestRefreshToken(unittest.TestCase):
    OLD = 'IGAAold' + 'x' * 40
    NEW = 'IGAAnew' + 'y' * 40

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.env = Path(self._dir.name) / '.env'
        self.env.write_text(f'# note\nR2_BUCKET=media\nIG_ACCESS_TOKEN={self.OLD}\nIG_USER_ID=180000000001\n'
                            f'IG_EXPECTED_USERNAME=repertica\n', encoding='utf-8')
        self.settings = connected_settings(self._dir.name, access_token=self.OLD)

    def factory(self, identity_ok=True):
        outer = self
        class Api:
            def __init__(self, settings): self.settings = settings
            def refresh_token(self): return outer.NEW, 5183944
            def check_identity(self):
                if not identity_ok: raise MetaError('Account diverso')
                return {'user_id': '180000000001', 'username': 'repertica'}
        return Api

    def test_new_token_replaces_the_old_one_and_is_never_printed(self):
        said = []
        result = refresh_instagram_token(self.settings, self.env, ask=lambda _: 'RINNOVA @repertica',
                                         say=said.append, api_factory=self.factory(), now=NOW)
        text = self.env.read_text(encoding='utf-8')
        self.assertIn(f'IG_ACCESS_TOKEN={self.NEW}', text)
        self.assertNotIn(self.OLD, text)
        self.assertIn('R2_BUCKET=media', text)
        self.assertNotIn(self.NEW, json.dumps(said) + json.dumps(result))
        status = read_token_status(self.settings)
        self.assertTrue(status['expires_at'].startswith('2099-07-09'))

    def test_wrong_confirmation_or_wrong_account_changes_nothing(self):
        before = self.env.read_text(encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Conferma'):
            refresh_instagram_token(self.settings, self.env, ask=lambda _: 'si', api_factory=self.factory())
        with self.assertRaises(MetaError):
            refresh_instagram_token(self.settings, self.env, ask=lambda _: 'RINNOVA @repertica',
                                    api_factory=self.factory(identity_ok=False))
        self.assertEqual(self.env.read_text(encoding='utf-8'), before)
        self.assertEqual(read_token_status(self.settings), {})

    def test_readiness_warns_when_the_token_is_close_to_expiry(self):
        service, _ = ready_service(self._dir.name)
        statuses = lambda: {c['id']: c['status'] for c in service.readiness(NOW)['checks']}
        self.assertEqual(statuses()['token'], 'warn')                        # never verified
        (Path(self._dir.name) / 'token-status.json').write_text(json.dumps({'expires_at': (NOW + timedelta(days=4)).isoformat()}))
        self.assertEqual(statuses()['token'], 'warn')
        (Path(self._dir.name) / 'token-status.json').write_text(json.dumps({'expires_at': (NOW + timedelta(days=40)).isoformat()}))
        self.assertEqual(statuses()['token'], 'ok')
        (Path(self._dir.name) / 'token-status.json').write_text(json.dumps({'expires_at': (NOW - timedelta(days=1)).isoformat()}))
        self.assertEqual(statuses()['token'], 'fail')


class TestHostingCheck(unittest.TestCase):
    def response(self, body=b'\xff\xd8\xff\xe0data', content_type='image/jpeg'):
        class Headers:
            def get(self, name, default=''): return content_type
        class Response:
            headers = Headers()
            def __enter__(self): return self
            def __exit__(self, *args): return None
            def read(self, *args): return body
        return Response()

    def test_round_trip_ok_and_cleanup(self):
        with tempfile.TemporaryDirectory() as d:
            service, _ = ready_service(d)
            created = []
            class Tracking(FakeUploader):
                def __init__(self, settings): super().__init__(settings); created.append(self)
            service.r2_factory = Tracking
            report = service.check_hosting(opener=lambda request, timeout: self.response())
            self.assertEqual(report['hosting'], 'ok')
            self.assertEqual(len(created[0].deleted), 1)
            self.assertTrue(created[0].deleted[0].startswith('instagram/_healthcheck/'))
            self.assertFalse((Path(d) / 'healthcheck.jpg').exists())

    def test_wrong_content_type_or_html_page_is_reported(self):
        with tempfile.TemporaryDirectory() as d:
            service, _ = ready_service(d)
            with self.assertRaisesRegex(RuntimeError, 'Content-Type'):
                service.check_hosting(opener=lambda request, timeout: self.response(content_type='application/octet-stream'))
            with self.assertRaisesRegex(RuntimeError, 'non restituisce il JPEG'):
                service.check_hosting(opener=lambda request, timeout: self.response(body=b'<html>'))

    def test_requires_r2_settings(self):
        with tempfile.TemporaryDirectory() as d:
            service, _ = ready_service(d)
            service.settings = replace(service.settings, r2_bucket='')
            with self.assertRaisesRegex(ValueError, 'R2 non configurato'):
                service.check_hosting()

    def test_r2_delete_is_a_signed_request(self):
        sent = []
        class Response:
            status = 204
            def __enter__(self): return self
            def __exit__(self, *args): return None
        uploader = R2Uploader(connected_settings(tempfile.gettempdir()), opener=lambda request, timeout: sent.append(request) or Response())
        uploader.delete('instagram/_healthcheck/x.jpg')
        self.assertEqual(sent[0].get_method(), 'DELETE')
        self.assertTrue(sent[0].get_header('Authorization').startswith('AWS4-HMAC-SHA256'))
        with self.assertRaises(ValueError):
            uploader.delete('../etc')


class TestSettingsAndCli(unittest.TestCase):
    def test_new_settings_are_validated(self):
        with patch.dict(os.environ, {'REPERTICA_TIMEZONE': 'Mars/Olympus'}):
            with self.assertRaisesRegex(ValueError, 'REPERTICA_TIMEZONE'):
                Settings.from_env()
        with patch.dict(os.environ, {'REPERTICA_LATE_GRACE_MINUTES': '1'}):
            with self.assertRaisesRegex(ValueError, 'GRACE'):
                Settings.from_env()
        with patch.dict(os.environ, {'REPERTICA_LATE_GRACE_MINUTES': '45', 'REPERTICA_TIMEZONE': 'Europe/Rome'}):
            settings = Settings.from_env()
            self.assertEqual((settings.late_grace_minutes, settings.timezone), (45, 'Europe/Rome'))

    def test_human_only_commands_refuse_non_interactive_use(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {'REPERTICA_DATA_DIR': d}), \
             patch('repertica_instagram.__main__.sys.stdin.isatty', return_value=False):
            for command in (['review'], ['resolve', 'abc'], ['refresh-token'], ['approve', 'abc']):
                with patch('sys.stderr', new=StringIO()) as err:
                    self.assertEqual(main(command), 2, command)
                    self.assertIn('terminale interattivo', err.getvalue())

    def test_import_calendar_and_plan_commands_end_to_end(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as cal, \
             patch.dict(os.environ, {'REPERTICA_DATA_DIR': d}):
            make_post(cal, '01_2099-05-10_uno')
            with patch('sys.stdout', new=StringIO()) as out:
                self.assertEqual(main(['import-calendar', cal, '--time', '18:00']), 0)
                self.assertIn('imported', out.getvalue())
            with patch('sys.stdout', new=StringIO()) as out:
                self.assertEqual(main(['plan']), 0)
                self.assertIn('da approvare', out.getvalue())
            with patch('sys.stderr', new=StringIO()) as err:
                self.assertEqual(main(['import-calendar', cal]), 0)       # idempotent, time not needed again
                self.assertEqual(main(['plan-set', '01', '2020-01-01T10:00']), 2)
                self.assertIn('futuro', err.getvalue())

    def test_emoji_in_captions_survive_a_cp1252_pipe(self):
        # Windows pipes default to cp1252; the CLI must still print captions with emoji.
        import io
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as cal,              patch.dict(os.environ, {'REPERTICA_DATA_DIR': d}):
            make_post(cal, '01_2099-05-10_uno', caption='Zero commissioni 😎 — per gli artisti #repertica')
            self.assertEqual(main(['import-calendar', cal, '--time', '18:00']), 0)
            raw = io.BytesIO()
            pipe = io.TextIOWrapper(raw, encoding='cp1252', write_through=True)
            with patch('sys.stdout', new=pipe):
                self.assertEqual(main(['plan', '--json']), 0)
            self.assertIn('😎', raw.getvalue().decode('utf-8'))

    def test_mcp_exposes_the_plan(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as cal:
            service, _ = ready_service(d)
            make_post(cal, '01_2099-05-10_uno')
            service.import_calendar(Path(cal), '18:00')
            reply = rpc_response({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                                  'params': {'name': 'repertica_calendar_plan', 'arguments': {}}}, service)
            self.assertFalse(reply['result']['isError'])
            view = json.loads(reply['result']['content'][0]['text'])
            self.assertEqual(view['entries'][0]['state'], 'to_approve')
            self.assertEqual((view['in_calendar'], view['matching'], view['truncated']), (1, 1, False))
            names = [t['name'] for t in rpc_response({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'}, service)['result']['tools']]
            # Owner decision (v0.3.0): agents get full read/write on drafts, calendar and
            # measurement. Only what proves the human is present stays out of MCP.
            for forbidden in ('approve', 'resolve', 'refresh', 'connect', 'review'):
                self.assertFalse([n for n in names if forbidden in n], forbidden)


if __name__ == '__main__':
    unittest.main()
