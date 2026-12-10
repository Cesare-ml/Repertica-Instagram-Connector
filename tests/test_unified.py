"""Unified Login (graph.facebook.com, system user token): what changes, and that Instagram Login does not.

Meta no longer lets NEW apps set up Instagram Login, so the connector must work with a token from the
other setup. No network and no real secrets: a scripted stand-in for urlopen records every request.
"""
import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl

from repertica_instagram.meta import MetaAPI, MetaError, MetaNetworkError
from repertica_instagram.onboarding import (
    _get_saved_values, _replace_pins, auto_refresh_token, connect_instagram, read_token_status,
    record_connection, refresh_instagram_token, write_token_status,
)
from repertica_instagram.service import Service
from repertica_instagram.settings import Settings
from support import FakeUploader, connected_settings, meta_factory, settings_for

TOKEN = 'EAAUNIFIED' + 'z' * 60
ID = '17841400000001'
NOW = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)


class Reply:
    def __init__(self, payload):
        self._data = json.dumps(payload).encode('utf-8')

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size=-1):
        return self._data


def meta_error(code=190, message='Invalid OAuth access token - Cannot parse access token', status=400):
    body = json.dumps({'error': {'type': 'OAuthException', 'message': message, 'code': code}}).encode('utf-8')
    return HTTPError('https://example.invalid/', status, 'Bad Request', {}, io.BytesIO(body))


class FakeHTTP:
    """Stands in for urlopen: records each request and answers from a routing function."""

    def __init__(self, respond):
        self.respond = respond
        self.calls = []                                   # (method, url without query, params, headers)

    def __call__(self, req, timeout=30):
        base, _, query = req.full_url.partition('?')
        params = dict(parse_qsl(query))
        if req.data:
            params.update(dict(parse_qsl(req.data.decode('utf-8'))))
        headers = {key.lower(): value for key, value in req.header_items()}
        self.calls.append((req.get_method(), base, params, headers))
        outcome = self.respond(req.get_method(), base, params)
        if isinstance(outcome, BaseException):
            raise outcome
        return Reply(outcome)

    def hosts(self):
        return {url.split('/')[2] for _, url, _, _ in self.calls}


def unified(tmp, **changes):
    return connected_settings(tmp, access_token=TOKEN, ig_user_id=ID, expected_username='repertica',
                              api_mode='unified', **changes)


def shared(*usernames):
    return {'data': [{'id': ID if i == 0 else str(int(ID) + i), 'username': name} for i, name in enumerate(usernames)]}


def system_user_world(accounts=('repertica',)):
    """What Meta answers to a system user token: refused by graph.instagram.com, accepted by the other host."""
    def respond(method, url, params):
        if url.startswith('https://graph.instagram.com/'):
            return meta_error()
        if url.endswith('/me/assigned_instagram_accounts'):
            return shared(*accounts)
        if url.endswith('/content_publishing_limit'):
            return {'data': [{'quota_usage': 0}]}
        raise AssertionError('unexpected request ' + method + ' ' + url)
    return FakeHTTP(respond)


class TestSettingsMode(unittest.TestCase):
    def read(self, **env):
        with patch('repertica_instagram.settings.load_dotenv'), \
                patch.dict(os.environ, {key: value for key, value in env.items()}, clear=False):
            if 'IG_API_MODE' not in env:
                os.environ.pop('IG_API_MODE', None)
            return Settings.from_env()

    def test_instagram_login_stays_the_default(self):
        settings = self.read()
        self.assertEqual(settings.api_mode, 'instagram')
        self.assertEqual(settings.graph_host, 'graph.instagram.com')

    def test_unified_login_uses_the_facebook_host(self):
        settings = self.read(IG_API_MODE=' Unified ')
        self.assertEqual(settings.api_mode, 'unified')
        self.assertEqual(settings.graph_host, 'graph.facebook.com')

    def test_an_unknown_mode_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'IG_API_MODE'):
            self.read(IG_API_MODE='facebook')


class TestUnifiedRequests(unittest.TestCase):
    def api(self, respond, **changes):
        http = FakeHTTP(respond)
        return MetaAPI(unified(tempfile.gettempdir(), **changes), opener=http, sleep=lambda _: None), http

    def test_the_account_is_found_through_the_assigned_accounts_with_a_bearer_header(self):
        api, http = self.api(lambda m, u, p: shared('repertica'))
        identity = api.check_identity()
        self.assertEqual(identity, {'user_id': ID, 'username': 'repertica', 'account_type': None})
        method, url, params, headers = http.calls[0]
        self.assertEqual((method, url), ('GET', 'https://graph.facebook.com/v27.0/me/assigned_instagram_accounts'))
        self.assertEqual(params['fields'], 'id,username')
        self.assertEqual(headers['authorization'], 'Bearer ' + TOKEN)
        self.assertNotIn(TOKEN, str(http.calls[0][:3]))                  # never in the address or the body

    def test_instagram_login_is_unchanged(self):
        http = FakeHTTP(lambda m, u, p: {'user_id': ID, 'username': 'repertica', 'account_type': 'BUSINESS'})
        api = MetaAPI(connected_settings(tempfile.gettempdir(), ig_user_id=ID), opener=http)
        self.assertEqual(api.check_identity()['account_type'], 'BUSINESS')
        self.assertEqual(http.calls[0][1], 'https://graph.instagram.com/v27.0/me')
        self.assertEqual(http.hosts(), {'graph.instagram.com'})

    def test_an_account_the_token_does_not_cover_is_refused(self):
        api, _ = self.api(lambda m, u, p: {'data': [{'id': '999999999', 'username': 'repertica'}]})
        with self.assertRaisesRegex(MetaError, 'non dà accesso'):
            api.check_identity()

    def test_another_username_is_refused(self):
        api, _ = self.api(lambda m, u, p: shared('someone_else'))
        with self.assertRaisesRegex(MetaError, 'diverso da IG_EXPECTED_USERNAME'):
            api.check_identity()

    def test_a_missing_username_is_asked_for_on_the_account_itself(self):
        def respond(method, url, params):
            if url.endswith('/me/assigned_instagram_accounts'):
                return {'data': [{'id': ID}]}
            self.assertEqual(url, f'https://graph.facebook.com/v27.0/{ID}')
            return {'id': ID, 'username': 'repertica'}
        api, http = self.api(respond)
        self.assertEqual(api.check_identity()['username'], 'repertica')
        self.assertEqual(len(http.calls), 2)

    def test_the_profile_is_read_from_the_account_id_not_from_me(self):
        api, http = self.api(lambda m, u, p: {'id': ID, 'username': 'repertica', 'followers_count': 12, 'media_count': 3})
        profile = api.profile(fields='user_id,username,account_type,media_count,followers_count')
        self.assertEqual(http.calls[0][1], f'https://graph.facebook.com/v27.0/{ID}')
        self.assertEqual(http.calls[0][2]['fields'], 'id,username,media_count,followers_count')   # no Instagram-Login-only fields
        self.assertEqual(profile['user_id'], ID)
        self.assertEqual(profile['followers_count'], 12)

    def test_publishing_uses_the_same_paths_on_the_other_host(self):
        ids = iter(['c1', 'c2', 'carousel'])

        def respond(method, url, params):
            if url.endswith('/media'):
                return {'id': next(ids)}
            if url.endswith('/media_publish'):
                self.assertEqual(params['creation_id'], 'carousel')
                return {'id': '1800000001'}
            return {'status_code': 'FINISHED'}
        api, http = self.api(respond)
        media_id = api.publish_carousel(['https://media.example.com/1.jpg', 'https://media.example.com/2.jpg'], 'Ciao')
        self.assertEqual(media_id, '1800000001')
        self.assertEqual(http.hosts(), {'graph.facebook.com'})
        posts = [url for method, url, _, _ in http.calls if method == 'POST']
        self.assertEqual(posts, [f'https://graph.facebook.com/v27.0/{ID}/media'] * 3 +
                         [f'https://graph.facebook.com/v27.0/{ID}/media_publish'])

    def test_a_token_in_an_error_message_is_redacted(self):
        api, _ = self.api(lambda m, u, p: meta_error(message='Invalid token ' + TOKEN))
        with self.assertRaises(MetaError) as caught:
            api.check_identity()
        self.assertNotIn(TOKEN, str(caught.exception))

    def test_the_instagram_renewal_endpoint_is_never_called(self):
        api, http = self.api(lambda m, u, p: self.fail('no request expected'))
        with self.assertRaisesRegex(MetaError, 'non si rinnova'):
            api.refresh_token()
        self.assertEqual(http.calls, [])


class TestConnectWithUnifiedLogin(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.env = Path(self.dir.name) / '.env'
        self.original = '# note\nR2_BUCKET=media\nIG_ACCESS_TOKEN=\nIG_USER_ID=\nIG_EXPECTED_USERNAME=\nR2_PUBLIC_BASE_URL=https://cdn.example.com\n'
        self.env.write_text(self.original, encoding='utf-8')
        self.settings = settings_for(self.dir.name)

    def connect(self, http, answers, token=TOKEN):
        said = []
        result = connect_instagram(self.settings, self.env, ask=lambda _, seq=iter(answers): next(seq),
                                   ask_secret=lambda _: token, say=said.append,
                                   api_factory=lambda s: MetaAPI(s, opener=http))
        self.assertNotIn(token, str(result) + ' '.join(said))
        return result

    def test_a_system_user_token_is_recognised_and_pinned(self):
        http = system_user_world()
        result = self.connect(http, ['@repertica', '60', 'COLLEGA @repertica'])
        saved = self.env.read_text(encoding='utf-8')
        self.assertEqual((result['api_mode'], result['user_id'], result['username']), ('unified', ID, 'repertica'))
        self.assertEqual(result['publishing_check'], 'quota_readable')
        self.assertEqual(_get_saved_values(saved), {'IG_ACCESS_TOKEN': TOKEN, 'IG_USER_ID': ID,
                                                    'IG_EXPECTED_USERNAME': 'repertica', 'IG_API_MODE': 'unified'})
        self.assertIn('R2_BUCKET=media', saved)
        self.assertIn('R2_PUBLIC_BASE_URL=https://cdn.example.com', saved)
        expires = datetime.fromisoformat(result['token_expires_at'])
        self.assertAlmostEqual((expires - datetime.now(timezone.utc)).total_seconds(), 60 * 86400, delta=120)
        self.assertEqual(http.hosts(), {'graph.instagram.com', 'graph.facebook.com'})

    def test_a_token_that_does_not_expire_is_recorded_as_such(self):
        result = self.connect(system_user_world(), ['@repertica', '', 'COLLEGA @repertica'])
        self.assertIsNone(result['token_expires_at'])
        self.assertTrue(result['token_no_expiry'])

    def test_the_expiry_can_be_a_date(self):
        result = self.connect(system_user_world(), ['@repertica', '2099-01-31', 'COLLEGA @repertica'])
        self.assertEqual(result['token_expires_at'][:10], '2099-01-31')

    def test_a_bad_expiry_stops_before_anything_is_saved(self):
        for typed in ('domani', '2020-01-01', '0', '99999'):
            with self.subTest(typed=typed), self.assertRaises(ValueError):
                self.connect(system_user_world(), ['@repertica', typed, 'COLLEGA @repertica'])
            self.assertEqual(self.env.read_text(encoding='utf-8'), self.original)

    def test_an_instagram_login_token_is_still_recognised(self):
        def respond(method, url, params):
            if url.endswith('/me'):
                return {'user_id': ID, 'username': 'repertica', 'account_type': 'BUSINESS'}
            return {'data': [{'quota_usage': 0}]}
        result = self.connect(FakeHTTP(respond), ['@repertica', 'COLLEGA @repertica'], token='IGAA' + 'x' * 80)
        self.assertEqual(result['api_mode'], 'instagram')
        self.assertIn('IG_API_MODE=instagram', self.env.read_text(encoding='utf-8'))

    def test_a_token_for_other_accounts_is_refused_and_names_the_shared_ones(self):
        with self.assertRaisesRegex(ValueError, r'@repertica.*@altro_profilo'):
            self.connect(system_user_world(('altro_profilo',)), ['@repertica', '', 'COLLEGA @repertica'])
        self.assertEqual(self.env.read_text(encoding='utf-8'), self.original)

    def test_a_token_neither_setup_accepts_says_why_on_both_sides(self):
        http = FakeHTTP(lambda m, u, p: meta_error(code=190, message='Invalid OAuth access token ' + TOKEN))
        with self.assertRaises(ValueError) as caught:
            self.connect(http, ['@repertica'])
        text = str(caught.exception)
        self.assertIn('Instagram Login', text)
        self.assertIn('Login unificato', text)
        self.assertNotIn(TOKEN, text)
        self.assertEqual(self.env.read_text(encoding='utf-8'), self.original)

    def test_being_offline_is_not_taken_for_a_wrong_kind_of_token(self):
        http = FakeHTTP(lambda m, u, p: URLError('offline'))
        with self.assertRaises(MetaNetworkError):
            self.connect(http, ['@repertica'])
        self.assertEqual(len(http.calls), 1)                      # the second setup is not even tried

    def test_connecting_the_same_account_again_keeps_it_pinned(self):
        self.env.write_text(f'IG_ACCESS_TOKEN=OLD\nIG_USER_ID={ID}\nIG_EXPECTED_USERNAME=repertica\nIG_API_MODE=instagram\n', encoding='utf-8')
        self.connect(system_user_world(), ['@repertica', '60', 'COLLEGA @repertica'])
        self.assertEqual(_get_saved_values(self.env.read_text(encoding='utf-8'))['IG_API_MODE'], 'unified')
        with self.assertRaisesRegex(ValueError, 'IG_USER_ID'):
            self.env.write_text(f'IG_ACCESS_TOKEN=OLD\nIG_USER_ID=1234567890\nIG_EXPECTED_USERNAME=repertica\n', encoding='utf-8')
            self.connect(system_user_world(), ['@repertica', '60', 'COLLEGA @repertica'])


class TestTokenLifetimeWithUnifiedLogin(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.env = Path(self.dir.name) / '.env'
        self.env.write_text(f'IG_ACCESS_TOKEN={TOKEN}\nIG_USER_ID={ID}\nIG_EXPECTED_USERNAME=repertica\nIG_API_MODE=unified\n', encoding='utf-8')
        self.settings = unified(self.dir.name)

    def refuse_factory(self, settings):
        raise AssertionError('Meta must not be contacted')

    def test_the_runner_never_tries_to_renew_a_system_user_token(self):
        write_token_status(self.settings, expires_at=(NOW + timedelta(days=2)).isoformat(), saved_at=(NOW - timedelta(days=58)).isoformat())
        self.assertIsNone(auto_refresh_token(self.settings, self.env, now=NOW, api_factory=self.refuse_factory))
        self.assertNotIn('auto_refresh_attempt_at', read_token_status(self.settings))

    def test_the_manual_command_explains_there_is_nothing_to_renew(self):
        with self.assertRaisesRegex(ValueError, 'login unificato'):
            refresh_instagram_token(self.settings, self.env, ask=lambda _: 'RINNOVA @repertica', api_factory=self.refuse_factory)

    def test_a_renewal_elsewhere_keeps_the_mode_pin(self):
        text = self.env.read_text(encoding='utf-8')
        values = _get_saved_values(text)
        values['IG_ACCESS_TOKEN'] = 'NEWTOKEN'
        del values['IG_API_MODE']                                   # callers that renew a token do not know it
        self.assertIn('IG_API_MODE=unified', _replace_pins(text, values))
        self.assertEqual(_get_saved_values(_replace_pins(text, values))['IG_ACCESS_TOKEN'], 'NEWTOKEN')

    def readiness(self, **status):
        write_token_status(self.settings, **status)
        service = Service(self.settings, meta_factory=meta_factory()[0], r2_factory=FakeUploader)
        return {c['id']: c for c in service.readiness(NOW)['checks']}['token']

    def test_readiness_follows_the_declared_expiry(self):
        far = self.readiness(expires_at=(NOW + timedelta(days=45)).isoformat())
        self.assertEqual(far['status'], 'ok')
        near = self.readiness(expires_at=(NOW + timedelta(days=3)).isoformat())
        self.assertEqual(near['status'], 'warn')
        self.assertIn('Genera un token nuovo su Meta', near['action'])
        self.assertNotIn('refresh-token', near['action'])
        gone = self.readiness(expires_at=(NOW - timedelta(days=1)).isoformat())
        self.assertEqual(gone['status'], 'fail')

    def test_a_token_declared_without_expiry_is_fine_and_an_unknown_one_is_a_warning(self):
        unknown = self.readiness()
        self.assertEqual(unknown['status'], 'warn')
        self.assertIn('connect', unknown['action'])
        os.remove(Path(self.dir.name) / 'token-status.json')
        declared = self.readiness(no_expiry=True)
        self.assertEqual(declared['status'], 'ok')

    def test_connecting_again_forgets_what_belonged_to_the_old_token(self):
        write_token_status(self.settings, expires_at=(NOW - timedelta(days=5)).isoformat(),
                           refreshed_at=(NOW - timedelta(days=70)).isoformat(),
                           auto_refresh_attempt_at=NOW.isoformat(), auto_refresh_error='Token scaduto',
                           expiry_notice_at=NOW.isoformat())
        record_connection(self.settings, {'token_expires_at': None, 'token_no_expiry': True}, now=NOW)
        status = read_token_status(self.settings)
        self.assertEqual((status['expires_at'], status['refreshed_at'], status['auto_refresh_attempt_at'],
                          status['auto_refresh_error'], status['expiry_notice_at']), ('', '', '', '', ''))
        self.assertEqual(status['saved_at'], NOW.isoformat())
        self.assertTrue(status['no_expiry'])

    def test_an_expired_token_that_was_replaced_is_no_longer_called_expired(self):
        """Instagram Login: the old expiry would make the runner give up on a token generated afterwards."""
        old = connected_settings(self.dir.name, ig_user_id=ID)
        write_token_status(old, expires_at=(NOW - timedelta(days=5)).isoformat())
        record_connection(old, {'token_expires_at': None, 'token_no_expiry': False}, now=NOW - timedelta(days=2))
        service = Service(old, meta_factory=meta_factory()[0], r2_factory=FakeUploader)
        token = {c['id']: c for c in service.readiness(NOW)['checks']}['token']
        self.assertNotEqual(token['status'], 'fail')


class TestExpiryReminder(unittest.TestCase):
    """Nobody renews a Unified Login token, so the unattended runner has to say so before the posts stop."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.toasts = []
        self.settings = unified(self.dir.name)

    def run_at(self, when, **status):
        if status:
            write_token_status(self.settings, **status)
        Service(self.settings, meta_factory=meta_factory()[0], r2_factory=FakeUploader,
                notifier=lambda title, body: self.toasts.append((title, body)),
                env_path=Path(self.dir.name) / '.env').run_due(when)

    def test_a_week_before_the_end_the_owner_is_told_once_a_day(self):
        self.run_at(NOW, expires_at=(NOW + timedelta(days=5)).isoformat())
        self.assertEqual(len(self.toasts), 1)
        title, body = self.toasts[0]
        self.assertIn('serve la tua attenzione', title)
        self.assertIn('scade tra 5 giorni', body)
        self.assertIn('connect', body)
        self.assertNotIn(TOKEN, title + body)
        self.run_at(NOW + timedelta(hours=1))                        # the runner comes back every 5 minutes
        self.assertEqual(len(self.toasts), 1)
        self.run_at(NOW + timedelta(hours=25))
        self.assertEqual(len(self.toasts), 2)
        self.assertIn('scade tra 3 giorni', self.toasts[1][1])

    def test_nothing_is_said_while_the_end_is_far_or_there_is_none(self):
        self.run_at(NOW, expires_at=(NOW + timedelta(days=8)).isoformat())
        self.run_at(NOW, expires_at='', no_expiry=True)
        self.run_at(NOW + timedelta(days=400))
        self.assertEqual(self.toasts, [])

    def test_an_expired_token_and_the_last_hours_are_worded_plainly(self):
        self.run_at(NOW, expires_at=(NOW + timedelta(hours=9)).isoformat())
        self.assertIn('scade entro 24 ore', self.toasts[0][1])
        self.run_at(NOW + timedelta(days=2))
        self.assertIn('è scaduto', self.toasts[1][1])

    def test_a_new_token_starts_over(self):
        self.run_at(NOW, expires_at=(NOW + timedelta(days=2)).isoformat())                 # reminder sent
        record_connection(self.settings, {'token_expires_at': (NOW + timedelta(days=60)).isoformat(),
                                          'token_no_expiry': False}, now=NOW + timedelta(hours=1))
        self.run_at(NOW + timedelta(hours=2))
        self.assertEqual(len(self.toasts), 1)                                              # far from its end now
        self.assertEqual(read_token_status(self.settings)['expiry_notice_at'], '')

    def test_instagram_login_keeps_its_own_renewal_and_no_reminder(self):
        old = connected_settings(self.dir.name, ig_user_id=ID)                              # api_mode='instagram'
        write_token_status(old, expires_at=(NOW + timedelta(days=3)).isoformat())
        Service(old, meta_factory=meta_factory()[0], r2_factory=FakeUploader,
                notifier=lambda title, body: self.toasts.append((title, body)), env_path=None).run_due(NOW)
        self.assertEqual(self.toasts, [])
        self.assertNotIn('expiry_notice_at', read_token_status(old))


if __name__ == '__main__':
    unittest.main()
