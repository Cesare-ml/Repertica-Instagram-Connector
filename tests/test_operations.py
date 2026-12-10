"""Running without a person at the keyboard: stay awake, toasts, token renewal, queue on approval, status."""
import io
import json
import os
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from repertica_instagram import notify as notify_module, power
from repertica_instagram.__main__ import main
from repertica_instagram.meta import MetaError
from repertica_instagram.onboarding import auto_refresh_token, read_token_status
from repertica_instagram.overview import format_overview, overview
from repertica_instagram.review import review_plan
from repertica_instagram.service import Service, uses_store_python
from support import FakeUploader, connected_settings, make_post, meta_factory, ready_service, settings_for

NOW = datetime(2099, 5, 10, 16, 0, tzinfo=timezone.utc)
FUTURE = '2099-05-%02d'
SAMPLE = [{'layout': 'cover', 'title': 'Uno'}, {'layout': 'content', 'title': 'Due', 'body': 'Testo'}]
OLD = 'IGAAold' + 'x' * 40
NEW = 'IGAAnew' + 'y' * 40


class TestKeepAwake(unittest.TestCase):
    def test_asks_for_the_system_to_stay_awake_and_gives_it_back(self):
        calls = []
        with power.keep_awake(lambda flags: calls.append(flags) or 1) as accepted:
            self.assertTrue(accepted)
            self.assertEqual(calls, [power.ES_CONTINUOUS | power.ES_SYSTEM_REQUIRED])
        self.assertEqual(calls, [power.ES_CONTINUOUS | power.ES_SYSTEM_REQUIRED, power.ES_CONTINUOUS])

    def test_gives_it_back_even_when_the_work_fails(self):
        calls = []
        with self.assertRaises(RuntimeError):
            with power.keep_awake(lambda flags: calls.append(flags) or 1):
                raise RuntimeError('boom')
        self.assertEqual(calls[-1], power.ES_CONTINUOUS)

    def test_a_system_that_refuses_never_stops_the_work(self):
        def refusing(flags):
            raise OSError('no')
        with power.keep_awake(refusing) as accepted:
            self.assertFalse(accepted)

    def test_does_nothing_outside_windows(self):
        with patch.object(power.os, 'name', 'posix'):
            with power.keep_awake() as accepted:
                self.assertFalse(accepted)

    @unittest.skipUnless(os.name == 'nt', 'the real call exists only on Windows')
    def test_the_real_windows_call_accepts_the_flags(self):
        with power.keep_awake() as accepted:
            self.assertTrue(accepted)


class TestNotify(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt', 'toasts are a Windows feature')
    def test_text_travels_in_the_environment_never_in_the_command(self):
        seen = {}

        def run(command, **kwargs):
            seen.update(command=command, **kwargs)
        body = 'G01-1 <b>"ciao" & ZZINJECTZZ $(calc)</b> è fatto'
        self.assertTrue(notify_module.notify('Pubblicato', body, run=run))
        self.assertNotIn('ZZINJECTZZ', ' '.join(seen['command']))
        self.assertEqual(seen['env']['REPERTICA_TOAST_BODY'], body)
        self.assertEqual(seen['env']['REPERTICA_TOAST_TITLE'], 'Pubblicato')
        self.assertEqual(seen['command'][0], 'powershell.exe')
        self.assertIn('-EncodedCommand', seen['command'])

    @unittest.skipUnless(os.name == 'nt', 'toasts are a Windows feature')
    def test_long_text_is_cut_to_fit_a_toast(self):
        seen = {}
        notify_module.notify('t' * 500, 'b' * 5000, run=lambda command, **kwargs: seen.update(kwargs))
        self.assertEqual(len(seen['env']['REPERTICA_TOAST_TITLE']), notify_module.TITLE_MAX)
        self.assertEqual(len(seen['env']['REPERTICA_TOAST_BODY']), notify_module.BODY_MAX)

    def test_not_being_able_to_start_is_not_an_error(self):
        def missing(*args, **kwargs):
            raise OSError('no powershell')
        self.assertFalse(notify_module.notify('a', 'b', run=missing))

    def test_can_be_switched_off(self):
        with patch.dict(os.environ, {'REPERTICA_NOTIFY': '0'}):
            self.assertIsNone(notify_module.notifier_from_env())
        with patch.dict(os.environ, {'REPERTICA_NOTIFY': '1'}):
            self.assertIs(notify_module.notifier_from_env(), notify_module.notify)


class TestAutoRefresh(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.env = Path(self._dir.name) / '.env'
        self.original = (f'# note\nR2_BUCKET=media\nIG_ACCESS_TOKEN={OLD}\nIG_USER_ID=180000000001\n'
                         f'IG_EXPECTED_USERNAME=repertica\n')
        self.env.write_text(self.original, encoding='utf-8')
        self.settings = connected_settings(self._dir.name, access_token=OLD)
        self.asked = []

    def status(self, **fields):
        (Path(self._dir.name) / 'token-status.json').write_text(json.dumps(fields), encoding='utf-8')

    def factory(self, identity_ok=True, refresh_error=None):
        outer = self

        class Api:
            def __init__(self, settings):
                self.settings = settings

            def refresh_token(self):
                outer.asked.append('refresh')
                if refresh_error:
                    raise MetaError(refresh_error)
                return NEW, 5183944

            def check_identity(self):
                if not identity_ok:
                    raise MetaError('Account diverso')
                return {'user_id': '180000000001', 'username': 'repertica'}
        return Api

    def run_it(self, now=NOW, **kwargs):
        return auto_refresh_token(self.settings, self.env, now=now, api_factory=self.factory(**kwargs))

    def test_renews_when_the_expiry_is_unknown_and_the_token_is_old_enough(self):
        self.status(saved_at=(NOW - timedelta(days=2)).isoformat())
        result = self.run_it()
        self.assertTrue(result['refreshed'])
        text = self.env.read_text(encoding='utf-8')
        self.assertIn(f'IG_ACCESS_TOKEN={NEW}', text)
        self.assertNotIn(OLD, text)
        self.assertIn('R2_BUCKET=media', text)
        self.assertNotIn(NEW, json.dumps(result))
        status = read_token_status(self.settings)
        self.assertTrue(status['expires_at'].startswith('2099-07-09'))
        self.assertEqual(status['auto_refresh_error'], '')

    def test_does_nothing_while_plenty_of_time_is_left(self):
        self.status(expires_at=(NOW + timedelta(days=40)).isoformat())
        self.assertIsNone(self.run_it())
        self.assertEqual(self.asked, [])
        self.assertEqual(self.env.read_text(encoding='utf-8'), self.original)

    def test_renews_once_fewer_than_thirty_days_are_left(self):
        self.status(expires_at=(NOW + timedelta(days=20)).isoformat(), refreshed_at=(NOW - timedelta(days=40)).isoformat())
        self.assertTrue(self.run_it()['refreshed'])

    def test_a_token_younger_than_a_day_is_left_alone(self):
        self.status(saved_at=(NOW - timedelta(hours=2)).isoformat())
        self.assertIsNone(self.run_it())
        self.assertEqual(self.asked, [])

    def test_a_failed_attempt_is_not_repeated_for_hours(self):
        self.status(saved_at=(NOW - timedelta(days=2)).isoformat())
        first = self.run_it(refresh_error='rete assente')
        self.assertFalse(first['refreshed'])
        self.assertEqual(self.env.read_text(encoding='utf-8'), self.original)
        self.assertIsNone(self.run_it(now=NOW + timedelta(hours=1)))
        self.assertEqual(len(self.asked), 1)
        self.assertTrue(self.run_it(now=NOW + timedelta(hours=13))['refreshed'])
        self.assertEqual(len(self.asked), 2)

    def test_the_new_token_must_still_belong_to_the_account(self):
        self.status(saved_at=(NOW - timedelta(days=2)).isoformat())
        result = self.run_it(identity_ok=False)
        self.assertFalse(result['refreshed'])
        self.assertEqual(self.env.read_text(encoding='utf-8'), self.original)

    def test_an_expired_token_is_reported_once_not_every_five_minutes(self):
        self.status(expires_at=(NOW - timedelta(days=1)).isoformat())
        first = self.run_it()
        self.assertTrue(first['expired'])
        self.assertEqual(self.asked, [])
        self.assertIsNone(self.run_it(now=NOW + timedelta(minutes=5)))
        self.assertTrue(self.run_it(now=NOW + timedelta(hours=13))['expired'])

    def test_a_token_that_does_not_come_from_the_env_file_is_never_replaced(self):
        self.status(saved_at=(NOW - timedelta(days=2)).isoformat())
        self.settings = replace(self.settings, access_token='IGAAfromwindows' + 'z' * 30)
        result = self.run_it()
        self.assertFalse(result['refreshed'])
        self.assertEqual(self.asked, [])
        self.assertEqual(self.env.read_text(encoding='utf-8'), self.original)

    def test_error_text_never_contains_the_token(self):
        self.status(saved_at=(NOW - timedelta(days=2)).isoformat())
        result = self.run_it(refresh_error=f'Meta says {OLD} is invalid')
        self.assertNotIn(OLD, json.dumps(result))
        self.assertNotIn(OLD, json.dumps(read_token_status(self.settings)))

    def test_no_account_or_no_env_file_means_nothing_to_do(self):
        self.status(saved_at=(NOW - timedelta(days=2)).isoformat())
        bare = settings_for(self._dir.name)
        self.assertIsNone(auto_refresh_token(bare, self.env, now=NOW, api_factory=self.factory()))
        self.env.unlink()
        self.assertIsNone(self.run_it())
        self.assertEqual(self.asked, [])


def due_job(service, minutes_ago=0, caption='Caption'):
    draft = service.create_carousel(SAMPLE, caption)['id']
    service.store.approve(draft)
    job = service.store.schedule(draft, (NOW - timedelta(minutes=minutes_ago)).isoformat())
    return draft, job


class TestRunnerNotices(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.toasts = []

    def service(self, outcomes=None):
        service, self.posted = ready_service(self._dir.name, outcomes=outcomes)
        service.notifier = lambda title, body: self.toasts.append((title, body))
        return service

    def test_a_published_post_is_announced_once(self):
        service = self.service()
        due_job(service)
        service.run_due(NOW)
        self.assertEqual(self.toasts, [('Repertica Instagram', 'Pubblicato: Caption')])

    def test_a_missed_post_asks_for_attention(self):
        service = self.service()
        due_job(service, minutes_ago=200)
        service.run_due(NOW)
        title, body = self.toasts[0]
        self.assertIn('serve la tua attenzione', title)
        self.assertTrue(body.startswith('SALTATO'), body)

    def test_an_uncertain_publication_is_flagged_for_a_look_at_the_profile(self):
        service = self.service(outcomes=['uncertain'])
        due_job(service)
        service.run_due(NOW)
        title, body = self.toasts[0]
        self.assertIn('serve la tua attenzione', title)
        self.assertIn('DA VERIFICARE sul profilo', body)

    def test_several_posts_in_one_run_make_one_toast(self):
        service = self.service()
        due_job(service, caption='Primo')
        due_job(service, caption='Secondo')
        due_job(service, minutes_ago=200, caption='Terzo')
        service.run_due(NOW)
        self.assertEqual(len(self.toasts), 1)
        self.assertEqual(self.toasts[0][1].count('|'), 2)
        self.assertIn('serve la tua attenzione', self.toasts[0][0])

    def test_quiet_when_nothing_happened_or_a_retry_is_just_waiting(self):
        service = self.service(outcomes=['pre'])
        service.run_due(NOW)
        due_job(service)
        self.assertEqual(service.run_due(NOW)[0]['status'], 'retry_scheduled')
        self.assertEqual(self.toasts, [])

    def test_a_broken_notifier_never_breaks_the_run(self):
        service = self.service()

        def broken(title, body):
            raise OSError('no desktop')
        service.notifier = broken
        due_job(service)
        self.assertEqual(service.run_due(NOW)[0]['status'], 'published')

    def test_without_a_notifier_nothing_is_shown(self):
        service, _ = ready_service(self._dir.name)
        due_job(service)
        self.assertIsNone(service.notifier)
        self.assertEqual(service.run_due(NOW)[0]['status'], 'published')

    def test_a_crash_leaves_a_line_in_the_log(self):
        service = self.service()
        service.log_failure(RuntimeError('boom'))
        log = (Path(self._dir.name) / 'logs' / 'run-due.log').read_text(encoding='utf-8')
        self.assertIn('runner_crashed', log)
        self.assertIn('boom', log)


class TestRunnerRenewsTheToken(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.env = Path(self._dir.name) / '.env'
        self.env.write_text(f'IG_ACCESS_TOKEN={OLD}\nIG_USER_ID=180000000001\nIG_EXPECTED_USERNAME=repertica\n', encoding='utf-8')
        (Path(self._dir.name) / 'token-status.json').write_text(
            json.dumps({'saved_at': (NOW - timedelta(days=5)).isoformat()}), encoding='utf-8')
        self.toasts = []
        self.refreshes = []

    def service(self, fail=False, with_env=True):
        base, _ = meta_factory()
        outer = self

        class Renewing(base):
            def refresh_token(self):
                outer.refreshes.append(1)
                if fail:
                    raise MetaError('rete assente')
                return NEW, 5183944
        return Service(connected_settings(self._dir.name, access_token=OLD), meta_factory=Renewing,
                       r2_factory=FakeUploader, notifier=lambda title, body: self.toasts.append((title, body)),
                       env_path=self.env if with_env else None)

    def log(self):
        path = Path(self._dir.name) / 'logs' / 'run-due.log'
        return path.read_text(encoding='utf-8') if path.exists() else ''

    def test_the_runner_renews_the_token_and_uses_it_for_the_rest_of_the_run(self):
        service = self.service()
        service.run_due(NOW)
        self.assertEqual(service.settings.access_token, NEW)
        self.assertIn(f'IG_ACCESS_TOKEN={NEW}', self.env.read_text(encoding='utf-8'))
        self.assertIn('token_refreshed_until', self.log())
        self.assertNotIn(NEW, self.log())
        self.assertEqual(self.toasts, [])                         # a routine renewal is not worth a toast

    def test_a_hiccup_is_retried_quietly_and_changes_nothing(self):
        service = self.service(fail=True)
        service.run_due(NOW)
        self.assertEqual(service.settings.access_token, OLD)
        self.assertIn(OLD, self.env.read_text(encoding='utf-8'))
        self.assertIn('token_refresh_failed', self.log())
        self.assertEqual(self.toasts, [])

    def test_a_failure_close_to_the_expiry_is_a_toast(self):
        (Path(self._dir.name) / 'token-status.json').write_text(
            json.dumps({'expires_at': (NOW + timedelta(days=5)).isoformat(),
                        'refreshed_at': (NOW - timedelta(days=55)).isoformat()}), encoding='utf-8')
        service = self.service(fail=True)
        service.run_due(NOW)
        self.assertEqual(len(self.toasts), 1)
        self.assertIn('Token Instagram', self.toasts[0][1])

    def test_a_token_that_does_not_come_from_the_env_file_is_a_toast(self):
        service = self.service()
        service.settings = replace(service.settings, access_token='IGAAfromwindows' + 'z' * 30)
        service.run_due(NOW)
        self.assertEqual(self.refreshes, [])
        self.assertEqual(len(self.toasts), 1)
        self.assertIn('.env', self.toasts[0][1])

    def test_an_expired_token_is_a_toast_because_only_the_owner_can_fix_it(self):
        (Path(self._dir.name) / 'token-status.json').write_text(
            json.dumps({'expires_at': (NOW - timedelta(days=1)).isoformat()}), encoding='utf-8')
        service = self.service()
        service.run_due(NOW)
        self.assertEqual(len(self.toasts), 1)
        self.assertIn('Token', self.toasts[0][1])
        self.assertEqual(self.refreshes, [])

    def test_without_an_env_path_the_token_is_never_touched(self):
        service = self.service(with_env=False)
        service.run_due(NOW)
        self.assertEqual(self.refreshes, [])
        self.assertIn(OLD, self.env.read_text(encoding='utf-8'))

    def test_the_cli_runner_logs_a_crash_and_still_reports_it(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {'REPERTICA_DATA_DIR': d}):
            with patch('repertica_instagram.__main__.project_env_path', return_value=Path(d) / 'no.env'), \
                    patch.object(Service, 'run_due', side_effect=RuntimeError('boom')), \
                    patch('sys.stderr', new=io.StringIO()):
                self.assertEqual(main(['run-due']), 2)
            log = (Path(d) / 'logs' / 'run-due.log').read_text(encoding='utf-8')
            self.assertIn('runner_crashed', log)


class TestQueueOnApproval(unittest.TestCase):
    def setUp(self):
        self._data = tempfile.TemporaryDirectory()
        self._cal = tempfile.TemporaryDirectory()
        self.addCleanup(self._data.cleanup)
        self.addCleanup(self._cal.cleanup)
        cal = Path(self._cal.name)
        for day, name in ((10, 'uno'), (11, 'due'), (12, 'tre')):
            make_post(cal, f'{day - 9:02d}_{FUTURE % day}_{name}')

    def make(self, **changes):
        service, _ = ready_service(self._data.name, **changes)
        service.import_calendar(Path(self._cal.name), '18:00')
        return service

    def review(self, service, answers, **kwargs):
        said, feed = [], iter(answers)
        result = review_plan(service, ask=lambda prompt: next(feed), say=said.append, **kwargs)
        return result, '\n'.join(said)

    @staticmethod
    def ids(service):
        return {e['key']: e['draft_id'] for e in service.plan()}

    @staticmethod
    def states(service):
        return {e['key']: e['state'] for e in service.plan()}

    def test_approving_queues_exactly_the_approved_posts(self):
        service = self.make()
        ids = self.ids(service)
        result, text = self.review(service, [f'APPROVO {ids["01"]}', '', f'APPROVO {ids["03"]}'])
        self.assertEqual(result['approved'], ['01', '03'])
        self.assertEqual(result['queued'], ['01', '03'])
        self.assertEqual(self.states(service), {'01': 'scheduled', '02': 'to_approve', '03': 'scheduled'})
        self.assertIn('In coda 2 post', text)

    def test_nothing_is_queued_while_instagram_or_hosting_is_not_connected(self):
        service = self.make(r2_bucket='')
        ids = self.ids(service)
        result, text = self.review(service, [f'APPROVO {ids["01"]}', '', ''])
        self.assertEqual(result['approved'], ['01'])
        self.assertEqual(result['queued'], [])
        self.assertEqual(self.states(service)['01'], 'approved')
        self.assertIn('non ancora in coda', text)

    def test_queueing_can_be_switched_off(self):
        service = self.make()
        ids = self.ids(service)
        result, _ = self.review(service, [f'APPROVO {ids["01"]}', '', ''], queue=False)
        self.assertEqual(result['queued'], [])
        self.assertEqual(self.states(service)['01'], 'approved')

    def test_a_post_cancelled_on_purpose_is_not_queued_again_by_a_later_review(self):
        service = self.make()
        ids = self.ids(service)
        self.review(service, [f'APPROVO {ids["01"]}', 'q'])
        job = next(e for e in service.plan() if e['key'] == '01')['job']
        service.cancel_scheduled(job['id'])
        self.assertEqual(self.states(service)['01'], 'approved')
        result, _ = self.review(service, [f'APPROVO {ids["02"]}', ''])
        self.assertEqual(result['queued'], ['02'])
        self.assertEqual(self.states(service)['01'], 'approved')          # still waiting for the owner's decision

    def test_schedule_plan_can_be_limited_to_some_posts(self):
        service = self.make()
        ids = self.ids(service)
        self.review(service, [f'APPROVO {ids[k]}' for k in ('01', '02', '03')], queue=False)
        rows = service.schedule_plan(keys=['02'])
        self.assertEqual([(r['key'], r['result']) for r in rows], [('02', 'programmato')])
        self.assertEqual(self.states(service), {'01': 'approved', '02': 'scheduled', '03': 'approved'})


class TestStorePythonWarning(unittest.TestCase):
    STORE = r'C:\Program Files\WindowsApps\PythonSoftwareFoundation.Python.3.13_3.13.3824.0_x64__qbz5n2kfra8p0'
    APPDATA = r'C:\Users\x\AppData\Local\ReperticaInstagram'

    def test_only_the_store_build_with_data_under_appdata_is_flagged(self):
        self.assertTrue(uses_store_python(self.APPDATA, system='nt', interpreter=self.STORE))
        self.assertFalse(uses_store_python(r'D:\dati\ReperticaInstagram', system='nt', interpreter=self.STORE))
        self.assertFalse(uses_store_python(self.APPDATA, system='nt', interpreter=r'C:\Python312'))
        self.assertFalse(uses_store_python(self.APPDATA, system='posix', interpreter=self.STORE))

    def test_readiness_warns_but_does_not_block(self):
        with tempfile.TemporaryDirectory() as d:
            service, _ = ready_service(d)
            # Not left to the interpreter running the tests: under the Store build (with a temp folder
            # inside AppData) the warning is the correct answer, so both cases are forced.
            with patch('repertica_instagram.service.uses_store_python', return_value=False):
                checks = {c['id']: c['status'] for c in service.readiness()['checks']}
            self.assertNotIn('python', checks)
            with patch('repertica_instagram.service.uses_store_python', return_value=True):
                report = service.readiness()
            self.assertEqual({c['id']: c['status'] for c in report['checks']}['python'], 'warn')
            self.assertFalse(any(c['status'] == 'fail' and c['id'] == 'python' for c in report['checks']))


class TestOverview(unittest.TestCase):
    def test_a_fresh_install_says_what_is_missing(self):
        with tempfile.TemporaryDirectory() as d:
            data = overview(Service(settings_for(d)))
            self.assertFalse(data['ready'])
            text = format_overview(data)
            self.assertIn('[FAIL]', text)
            self.assertIn('NON ancora pronto', text)
            self.assertIn('Calendario: vuoto', text)
            self.assertIn('nessun post in coda', text)

    def test_shows_what_goes_out_next_what_went_out_and_what_needs_a_look(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as c:
            for day, name in ((10, 'uno'), (11, 'due'), (12, 'tre')):
                make_post(c, f'{day - 9:02d}_{FUTURE % day}_{name}')
            service, _ = ready_service(d)
            service.import_calendar(Path(c), '18:00')
            ids = {e['key']: e['draft_id'] for e in service.plan()}
            for key in ('01', '02'):
                service.store.approve(ids[key])
            service.schedule_plan()
            service.run_due(NOW)                                            # 01 goes out at its time
            data = overview(service)
            self.assertEqual([p['key'] for p in data['next_posts']], ['02'])
            self.assertEqual([p['key'] for p in data['last_published']], ['01'])
            self.assertEqual(data['calendar'], {'published': 1, 'scheduled': 1, 'to_approve': 1})
            text = format_overview(data)
            self.assertIn('Prossimi invii (1 in coda)', text)
            self.assertIn('Ultimi pubblicati', text)
            self.assertIn('1 da approvare', text)

    def test_the_clock_is_the_owners_not_utc(self):
        with tempfile.TemporaryDirectory() as d:
            service = Service(settings_for(d))
            moment = datetime(2026, 7, 1, 22, 30, tzinfo=timezone.utc)       # already the next day in Rome
            text = format_overview(overview(service, moment))
            local = moment.astimezone(service.tz).strftime('%Y-%m-%d %H:%M')
            self.assertEqual(local[:10], '2026-07-02' if service.settings.timezone == 'Europe/Rome' else local[:10])
            self.assertIn(f'stato {local} ({service.settings.timezone})', text)
            self.assertNotIn('UTC', text.splitlines()[0])

    def test_the_status_command_prints_one_screen(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {'REPERTICA_DATA_DIR': d}):
            out = io.StringIO()
            with patch('sys.stdout', new=out):
                self.assertEqual(main(['status']), 0)
            self.assertIn('REPERTICA INSTAGRAM - stato', out.getvalue())
            self.assertIn('ESITO', out.getvalue())


if __name__ == '__main__':
    unittest.main()
