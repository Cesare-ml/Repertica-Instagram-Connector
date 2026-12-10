"""Cloudflare R2 connection wizard (`connect-r2`): the keys are saved only after a real round trip.

No network and no real keys: one scripted stand-in plays both the R2 storage API and the public address.
"""
import io
import os
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit

from repertica_instagram.__main__ import main
from repertica_instagram.mcp import HUMAN_ONLY, TOOLS
from repertica_instagram.onboarding import (
    R2_KEYS, _get_saved_values, _normalize_public_url, _parse_r2_account, connect_r2,
)
from repertica_instagram.r2 import R2Error, R2Uploader, check_public_hosting
from support import connected_settings, ready_service, settings_for

ACCOUNT = '0123456789abcdef0123456789abcdef'
KEY_ID = 'fedcba9876543210fedcba9876543210'
SECRET = 'c0ffee' * 10 + 'beef'
PUBLIC = 'https://pub-0123456789abcdef0123456789abcdef.r2.dev'
S3_ADDRESS = f'https://{ACCOUNT}.r2.cloudflarestorage.com'
NOW = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)


class Reply:
    def __init__(self, status=200, body=b'', content_type='image/jpeg'):
        self.status = status
        self._body = body
        self.headers = {'Content-Type': content_type}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, size=-1):
        return self._body


def refusal(url, code):
    return HTTPError(url, code, 'refused', {}, io.BytesIO(b''))


class FakeCloudflare:
    """R2 storage (signed S3 calls) and its public address, in one stand-in for urlopen."""

    def __init__(self, keys_ok=True, bucket_exists=True, public=True, content_type='image/jpeg', offline=False):
        self.keys_ok, self.bucket_exists, self.public = keys_ok, bucket_exists, public
        self.content_type, self.offline = content_type, offline
        self.objects = {}
        self.calls = []                      # (method, host, path, headers)

    def __call__(self, req, timeout=30):
        parts = urlsplit(req.full_url)
        method = req.get_method()
        self.calls.append((method, parts.hostname, parts.path, dict(req.header_items())))
        if self.offline:
            raise URLError('offline')
        if parts.hostname.endswith('.r2.cloudflarestorage.com'):
            if not self.keys_ok:
                raise refusal(req.full_url, 403)
            if not self.bucket_exists:
                raise refusal(req.full_url, 404)
            key = parts.path.split('/', 2)[2]
            if method == 'PUT':
                self.objects[key] = req.data
                return Reply(200)
            self.objects.pop(key, None)
            return Reply(204)
        key = parts.path.lstrip('/')
        if not self.public or key not in self.objects:
            raise refusal(req.full_url, 404)
        return Reply(200, self.objects[key], self.content_type)

    def methods(self):
        return [call[0] for call in self.calls]


class WizardCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.dir = Path(self._dir.name)
        self.env = self.dir / '.env'
        self.said = []

    def run_wizard(self, answers=None, secret=SECRET, cloud=None):
        cloud = cloud or FakeCloudflare()
        asked = iter([S3_ADDRESS, '', KEY_ID, PUBLIC] if answers is None else answers)
        result = connect_r2(
            settings_for(self.dir), self.env,
            ask=lambda prompt: next(asked), ask_secret=lambda prompt: secret, say=self.said.append,
            uploader_factory=lambda s: R2Uploader(s, opener=cloud), opener=cloud)
        return result, cloud


class TestConnectR2(WizardCase):
    def test_saves_all_five_values_after_a_real_round_trip(self):
        self.env.write_text('# mie impostazioni\nIG_ACCESS_TOKEN=TOKEN\nR2_BUCKET=\nREPERTICA_TIMEZONE=Europe/Rome\n',
                            encoding='utf-8')
        result, cloud = self.run_wizard()
        saved = self.env.read_text(encoding='utf-8')
        self.assertEqual(_get_saved_values(saved, R2_KEYS), {
            'R2_ACCOUNT_ID': ACCOUNT, 'R2_BUCKET': 'repertica-instagram', 'R2_ACCESS_KEY_ID': KEY_ID,
            'R2_SECRET_ACCESS_KEY': SECRET, 'R2_PUBLIC_BASE_URL': PUBLIC})
        self.assertEqual(saved.count('R2_BUCKET='), 1)                         # the empty line was filled, not repeated
        for kept in ('# mie impostazioni', 'IG_ACCESS_TOKEN=TOKEN', 'REPERTICA_TIMEZONE=Europe/Rome'):
            self.assertIn(kept, saved)
        self.assertEqual((result['connected'], result['bucket'], result['public_base_url']),
                         (True, 'repertica-instagram', PUBLIC))
        # The proof: it went up (signed), came back from the public address, and was deleted again.
        self.assertEqual(cloud.methods(), ['PUT', 'GET', 'DELETE'])
        self.assertEqual(cloud.objects, {})
        put = cloud.calls[0]
        self.assertEqual(put[1], f'{ACCOUNT}.r2.cloudflarestorage.com')
        self.assertTrue(put[2].startswith('/repertica-instagram/instagram/_healthcheck/'))
        self.assertTrue(put[3]['Authorization'].startswith(f'AWS4-HMAC-SHA256 Credential={KEY_ID}/'))
        self.assertEqual(cloud.calls[1][1], urlsplit(PUBLIC).hostname)

    def test_the_secret_is_never_printed_returned_or_sent_in_clear(self):
        result, cloud = self.run_wizard()
        self.assertNotIn(SECRET, ' '.join(self.said) + repr(result) + repr(cloud.calls))

    def test_a_previous_connection_is_the_default_and_is_replaced_only_when_the_test_passes(self):
        old = ('IG_ACCESS_TOKEN=T\nR2_ACCOUNT_ID=' + 'b' * 32 + '\nR2_BUCKET=old-bucket\nR2_ACCESS_KEY_ID=oldkeyoldkeyoldkey\n'
               'R2_SECRET_ACCESS_KEY=oldsecretoldsecretoldsecret\nR2_PUBLIC_BASE_URL=https://old.example.com\n')
        self.env.write_text(old, encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'rifiutato le chiavi'):
            self.run_wizard(cloud=FakeCloudflare(keys_ok=False))
        self.assertEqual(self.env.read_text(encoding='utf-8'), old)
        result, _ = self.run_wizard()                                        # empty bucket answer -> the previous bucket
        self.assertEqual(result['bucket'], 'old-bucket')
        saved = self.env.read_text(encoding='utf-8')
        self.assertIn('IG_ACCESS_TOKEN=T', saved)
        self.assertNotIn('old.example.com', saved)
        self.assertNotIn('oldsecret', saved)
        self.assertIn('già R2', ' '.join(self.said))

    def test_keys_refused_by_cloudflare_save_nothing_and_say_what_to_check(self):
        cloud = FakeCloudflare(keys_ok=False)
        with self.assertRaises(ValueError) as caught:
            self.run_wizard(cloud=cloud)
        text = str(caught.exception)
        for part in ('HTTP 403', 'Secret Access Key', 'Token value', 'Object Read & Write', 'Nessun valore'):
            self.assertIn(part, text)
        self.assertNotIn(SECRET, text)
        self.assertFalse(self.env.exists())
        self.assertEqual(cloud.methods(), ['PUT'])                            # it never got as far as the public address

    def test_a_missing_bucket_is_named(self):
        with self.assertRaisesRegex(ValueError, "bucket 'repertica-instagram' non esiste"):
            self.run_wizard(cloud=FakeCloudflare(bucket_exists=False))
        self.assertFalse(self.env.exists())

    def test_a_bucket_that_is_not_public_yet_is_explained_and_the_test_image_is_removed(self):
        cloud = FakeCloudflare(public=False)
        with self.assertRaises(ValueError) as caught:
            self.run_wizard(cloud=cloud)
        self.assertIn('Public Development URL', str(caught.exception))
        self.assertIn('HTTP 404', str(caught.exception))
        self.assertEqual(cloud.objects, {})                                  # nothing left behind in the bucket
        self.assertFalse(self.env.exists())

    def test_an_image_served_with_the_wrong_content_type_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'Content-Type'):
            self.run_wizard(cloud=FakeCloudflare(content_type='application/octet-stream'))
        self.assertFalse(self.env.exists())

    def test_no_network_saves_nothing(self):
        with self.assertRaisesRegex(ValueError, 'non è raggiungibile'):
            self.run_wizard(cloud=FakeCloudflare(offline=True))
        self.assertFalse(self.env.exists())

    def test_an_error_that_mentions_a_key_is_redacted(self):
        def exploding(settings):
            raise R2Error(f'strano {SECRET} e {KEY_ID}', stage='other', code=500)
        asked = iter([S3_ADDRESS, '', KEY_ID, PUBLIC])
        with self.assertRaises(ValueError) as caught:
            connect_r2(settings_for(self.dir), self.env, ask=lambda p: next(asked), ask_secret=lambda p: SECRET,
                       say=self.said.append, uploader_factory=exploding)
        self.assertNotIn(SECRET, str(caught.exception))
        self.assertNotIn(KEY_ID, str(caught.exception))
        self.assertIn('[REDACTED]', str(caught.exception))
        self.assertFalse(self.env.exists())

    def test_bad_input_is_refused_before_anything_is_sent(self):
        cases = [
            ([S3_ADDRESS, 'Repertica_Instagram', KEY_ID, PUBLIC], SECRET, 'Nome del bucket'),
            ([S3_ADDRESS, '', 'corta', PUBLIC], SECRET, 'Access Key ID'),
            ([S3_ADDRESS, '', KEY_ID, PUBLIC], 'con spazio nel mezzo di una chiave lunga', 'Secret Access Key'),
            ([S3_ADDRESS, '', KEY_ID, PUBLIC], KEY_ID, 'Secret Access Key'),
            ([S3_ADDRESS, '', KEY_ID, PUBLIC], 'x' * 5, 'Secret Access Key'),
            ([S3_ADDRESS, '', KEY_ID, 'http://pub-x.r2.dev'], SECRET, 'HTTPS'),
            ([S3_ADDRESS, '', KEY_ID, S3_ADDRESS], SECRET, 'indirizzo S3 privato'),
            ([S3_ADDRESS, '', KEY_ID, 'https://localhost'], SECRET, 'locale'),
            ([S3_ADDRESS, '', KEY_ID, ''], SECRET, 'Manca'),
            (['non-un-id', '', KEY_ID, PUBLIC], SECRET, 'ID account'),
        ]
        for answers, secret, expected in cases:
            cloud = FakeCloudflare()
            with self.subTest(expected=expected, answers=answers):
                with self.assertRaisesRegex(ValueError, expected):
                    self.run_wizard(answers, secret=secret, cloud=cloud)
                self.assertEqual(cloud.calls, [])
                self.assertFalse(self.env.exists())

    def test_a_secret_of_an_unusual_shape_is_tried_with_a_hint(self):
        self.run_wizard(secret='Z' * 40)                                     # e.g. the "Token value": let R2 decide
        self.assertIn('Token value', ' '.join(self.said))

    def test_symbolic_link_env_is_refused(self):
        target = self.dir / 'elsewhere'
        target.write_text('X=1', encoding='utf-8')
        try:
            self.env.symlink_to(target)
        except OSError:
            self.skipTest('symbolic links not supported on this OS')
        with self.assertRaisesRegex(ValueError, 'simbolico'):
            self.run_wizard()
        self.assertEqual(target.read_text(encoding='utf-8'), 'X=1')


class TestInputParsing(unittest.TestCase):
    def test_account_from_the_id_or_the_s3_address(self):
        for typed in (ACCOUNT, f'  <{ACCOUNT.upper()}>  ', S3_ADDRESS, S3_ADDRESS + '/', S3_ADDRESS + '/repertica-instagram'):
            with self.subTest(typed=typed):
                self.assertEqual(_parse_r2_account(typed), ACCOUNT)
        for typed in ('', 'abc', 'z' * 32, ACCOUNT + '0', f'https://{ACCOUNT}.eu.r2.cloudflarestorage.com',
                      f'http://{ACCOUNT}.r2.cloudflarestorage.com', f'https://{ACCOUNT}.example.com'):
            with self.subTest(typed=typed):
                with self.assertRaisesRegex(ValueError, 'ID account'):
                    _parse_r2_account(typed)

    def test_public_address_is_tidied_and_checked(self):
        self.assertEqual(_normalize_public_url('pub-abc.r2.dev/'), 'https://pub-abc.r2.dev')
        self.assertEqual(_normalize_public_url('  https://media.example.com//  '), 'https://media.example.com')
        self.assertEqual(_normalize_public_url('https://example.com/immagini/'), 'https://example.com/immagini')
        for typed, expected in (('https://x.dev/?a=1', r'\?'), ('https://x.dev/#p', r'#'),
                                ('https://user:pw@x.dev', 'credenziali'), ('https://10.0.0.5', 'IP privato')):
            with self.subTest(typed=typed):
                with self.assertRaisesRegex(ValueError, expected):
                    _normalize_public_url(typed)


class TestFailureReporting(WizardCase):
    def test_storage_errors_say_where_they_happened(self):
        def refuse(req, timeout):
            raise refusal(req.full_url, 403)

        def down(req, timeout):
            raise URLError('down')
        with self.assertRaises(R2Error) as caught:
            R2Uploader(connected_settings(self.dir), opener=refuse).delete('instagram/x.jpg')
        self.assertEqual((caught.exception.stage, caught.exception.code), ('storage', 403))
        self.assertIsInstance(caught.exception, RuntimeError)               # existing handlers keep working
        with self.assertRaises(R2Error) as caught:
            R2Uploader(connected_settings(self.dir), opener=down).delete('instagram/x.jpg')
        self.assertEqual((caught.exception.stage, caught.exception.code), ('network', None))

    def test_the_test_image_file_is_removed_even_when_the_upload_fails(self):
        class Refusing:
            def upload(self, path, key):
                raise R2Error('R2 upload HTTP 403', stage='storage', code=403)

            def delete(self, key):
                raise AssertionError('nothing was uploaded, nothing to delete')
        probe = self.dir / 'probe.jpg'
        with self.assertRaises(R2Error):
            check_public_hosting(Refusing(), probe)
        self.assertFalse(probe.exists())

    def test_public_failures_carry_the_status(self):
        cloud = FakeCloudflare(public=False)
        probe = self.dir / 'probe.jpg'
        with self.assertRaises(R2Error) as caught:
            check_public_hosting(R2Uploader(connected_settings(self.dir), opener=cloud), probe, cloud)
        self.assertEqual((caught.exception.stage, caught.exception.code), ('public', 404))
        self.assertFalse(probe.exists())


class TestEntryPoints(WizardCase):
    def test_the_command_is_for_humans_only(self):
        self.assertIn('connect-r2', HUMAN_ONLY)
        self.assertFalse([t['name'] for t in TOOLS if 'connect' in t['name'] or 'r2' in t['name'].lower()])

    def test_cli_refuses_pipes_and_variables_set_in_the_shell(self):
        with patch('repertica_instagram.__main__.sys.stdin.isatty', return_value=False):
            stderr = io.StringIO()
            with patch('sys.stderr', stderr):
                self.assertEqual(main(['connect-r2']), 2)
            self.assertIn('terminale interattivo', stderr.getvalue())
        with patch('repertica_instagram.__main__.sys.stdin.isatty', return_value=True), \
             patch('repertica_instagram.__main__.sys.stdout.isatty', return_value=True), \
             patch.dict(os.environ, {'R2_SECRET_ACCESS_KEY': 'SENSITIVE_EXPORTED_SECRET'}):
            stderr = io.StringIO()
            with patch('sys.stderr', stderr):
                self.assertEqual(main(['connect-r2']), 2)
            self.assertIn('R2_SECRET_ACCESS_KEY', stderr.getvalue())
            self.assertNotIn('SENSITIVE_EXPORTED_SECRET', stderr.getvalue())

    def test_cli_runs_the_wizard_on_the_project_env_file(self):
        clean = {key: value for key, value in os.environ.items() if key not in R2_KEYS}
        with patch.dict(os.environ, clean, clear=True), \
             patch('repertica_instagram.__main__.require_terminal'), \
             patch('repertica_instagram.__main__.Settings.from_env', return_value=settings_for(self.dir)), \
             patch('repertica_instagram.__main__.project_env_path', return_value=self.env), \
             patch('repertica_instagram.__main__.connect_r2', return_value={'connected': True}) as wizard, \
             patch('sys.stdout', io.StringIO()) as out:
            self.assertEqual(main(['connect-r2']), 0)
        self.assertEqual(wizard.call_args.args[1], self.env)
        self.assertIn('"connected": true', out.getvalue())

    def test_launcher_double_click_file_runs_the_command(self):
        launcher = Path(__file__).resolve().parents[1] / 'scripts' / 'Collega-R2.cmd'
        text = launcher.read_text(encoding='utf-8')
        self.assertIn('-m repertica_instagram connect-r2', text)
        self.assertIn('pause', text)

    def test_the_readiness_list_and_the_hosting_check_point_to_it(self):
        service, _ = ready_service(self.dir, r2_bucket='')
        hosting = {c['id']: c for c in service.readiness(NOW)['checks']}['hosting']
        self.assertEqual(hosting['status'], 'fail')
        self.assertIn('Collega-R2', hosting['action'])
        with self.assertRaisesRegex(ValueError, 'R2 non configurato.*Collega-R2'):
            service.check_hosting()


if __name__ == '__main__':
    unittest.main()
