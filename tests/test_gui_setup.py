"""The "Collegamenti" screen: everything that used to need a terminal, with stand-ins for Meta, Cloudflare and Windows."""
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import test_cloud
from test_cloud import KEY, NODE, PUBLIC
from support import FakeUploader, meta_factory, settings_for
from repertica_instagram import cloud, cloud_setup
from repertica_instagram.gui_bridge import Bridge
from repertica_instagram.meta import MetaError
from repertica_instagram.service import Service

TOKEN = 'EAAG' + 'x' * 60
R2_SECRET = 'a' * 64
JPEG = b'\xff\xd8\xff' + b'0' * 100


class FakeMetaLogin:
    """A Unified Login token that sees two accounts."""
    accounts = [{'id': '17841400000000001', 'username': 'artista'}, {'id': '17841400000000002', 'username': 'artista.studio'}]

    def __init__(self, settings):
        self.settings = settings

    def profile(self, fields=''):
        raise MetaError('not an Instagram Login token')

    def assigned_accounts(self):
        if self.settings.access_token != TOKEN:
            raise MetaError('token non valido')
        return self.accounts

    def publishing_limit(self):
        return {}


class Response:
    headers = {'Content-Type': 'image/jpeg'}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, *_):
        return JPEG


class Setup(unittest.TestCase):
    """A brand-new user: nothing connected, no .env at all."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        factory, _ = meta_factory()
        self.service = Service(settings_for(Path(self.tmp.name) / 'data'), meta_factory=factory, r2_factory=FakeUploader)
        self.bridge = Bridge(self.service)
        self.bridge.env_path = Path(self.tmp.name) / '.env'
        self.bridge.meta_api = FakeMetaLogin
        self.bridge.r2_wizard = {'uploader_factory': FakeUploader, 'opener': lambda *a, **k: Response()}
        self.commands = []
        self.bridge.system_run = self.run_system

    def run_system(self, command, **options):
        self.commands.append(command)
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    def connect(self):
        return self.bridge.do_connect_instagram('@artista', TOKEN)

    def test_a_new_user_starts_with_nothing_connected(self):
        state = self.bridge.do_setup()
        self.assertFalse(state['instagram']['connected'])
        self.assertFalse(state['hosting']['ready'])
        self.assertFalse(state['cloud']['active'])

    def test_instagram_is_connected_from_the_form_and_the_token_never_comes_back(self):
        answer = self.connect()
        self.assertEqual(answer['username'], 'artista')
        state = self.bridge.do_setup()
        self.assertTrue(state['instagram']['connected'])
        self.assertTrue(state['instagram']['no_expiry'])
        self.assertNotIn(TOKEN, json.dumps([answer, state, self.bridge.do_hello()]))
        self.assertIn(TOKEN, self.bridge.env_path.read_text(encoding='utf-8'))

    def test_a_token_for_someone_else_saves_nothing(self):
        with self.assertRaisesRegex(ValueError, 'non dà accesso'):
            self.bridge.do_connect_instagram('@un.altro', TOKEN)
        self.assertFalse(self.bridge.env_path.exists())

    def test_the_image_hosting_is_saved_after_a_real_round_trip(self):
        answer = self.bridge.do_connect_hosting('0' * 32, 'le-mie-immagini', 'K' * 32, R2_SECRET, 'https://pub-abc.r2.dev')
        self.assertEqual(answer['bucket'], 'le-mie-immagini')
        state = self.bridge.do_setup()
        self.assertTrue(state['hosting']['ready'])
        self.assertNotIn(R2_SECRET, json.dumps([answer, state]))

    def test_the_two_connections_do_not_erase_each_other(self):
        self.connect()
        self.bridge.do_connect_hosting('0' * 32, 'le-mie-immagini', 'K' * 32, R2_SECRET, 'https://pub-abc.r2.dev')
        state = self.bridge.do_setup()
        self.assertTrue(state['instagram']['connected'] and state['hosting']['ready'])

    def test_a_second_account_needs_no_token_when_the_first_one_sees_it(self):
        self.connect()
        self.assertEqual(self.bridge.do_add_account('@artista.studio')['account'], 'artista.studio')
        self.assertEqual([a['id'] for a in self.bridge.do_accounts()['accounts']], ['', 'artista.studio'])

    def test_a_second_account_the_token_does_not_see_asks_for_one(self):
        self.connect()
        with self.assertRaisesRegex(ValueError, 'incolla il suo token'):
            self.bridge.do_add_account('@sconosciuto')

    def test_the_periodic_check_is_installed_with_a_button(self):
        self.assertTrue(self.bridge.do_scheduler(True)['installed'])
        self.assertIn('install-windows-task.ps1' if __import__('os').name == 'nt' else 'install-mac-agent.sh',
                      ' '.join(self.commands[-1]))
        self.assertFalse(self.bridge.do_scheduler(False)['installed'])

    def test_a_failure_of_the_periodic_check_is_a_sentence(self):
        self.bridge.system_run = lambda *a, **k: SimpleNamespace(returncode=1, stdout='', stderr='accesso negato')
        with self.assertRaisesRegex(ValueError, 'accesso negato'):
            self.bridge.do_scheduler(True)


@unittest.skipUnless(NODE, 'Node non installato')
class CloudFromTheApp(test_cloud.CloudEndToEnd):
    def setUp(self):
        super().setUp()
        cloud.config_path(self.service.store.base).unlink()
        self.service.settings = replace(self.service.settings, expected_username='repertica_demo')
        factory = self.service.cloud_factory
        self.service.cloud_factory = lambda url, key: factory(PUBLIC, key)
        scratch = Path(self.tmp.name) / 'cloud'
        scratch.mkdir()
        (scratch / 'wrangler.toml').write_text((cloud_setup.CLOUD_DIR / 'wrangler.toml').read_text(encoding='utf-8'),
                                               encoding='utf-8')
        for patched in (mock.patch.object(cloud_setup, 'CLOUD_DIR', scratch),
                        mock.patch.object(cloud_setup.secrets, 'token_urlsafe', lambda n: KEY)):
            patched.start()
            self.addCleanup(patched.stop)
        self.bridge = Bridge(self.service)
        self.bridge.which = lambda _: 'npx'
        self.bridge.system_run = self.wrangler
        self.fail_at = None

    def wrangler(self, command, **options):
        step = command[3]
        if step == self.fail_at:
            return SimpleNamespace(returncode=1, stdout='', stderr='You need to register a workers.dev subdomain')
        if command[3:5] == ['d1', 'list']:
            return SimpleNamespace(returncode=0, stderr='', stdout=json.dumps(
                [{'name': 'repertica-instagram', 'uuid': '11111111-2222-3333-4444-555555555555'}]))
        if step == 'deploy':
            Path(options['env']['WRANGLER_OUTPUT_FILE_PATH']).write_text(
                json.dumps({'type': 'deploy', 'targets': ['https://x.example.workers.dev']}), encoding='utf-8')
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    def finish(self):
        self.bridge.job_thread.join(timeout=60)
        return self.bridge.do_cloud_job()

    def test_one_button_switches_the_cloud_on_and_one_off(self):
        self.bridge.do_cloud_start(True)
        job = self.finish()
        self.assertTrue(job['ok'], job['lines'])
        self.assertTrue(self.bridge.do_setup()['cloud']['active'])
        self.assertNotIn('FAKE_TOKEN', '\n'.join(job['lines']))
        self.bridge.do_cloud_start(False)
        self.assertTrue(self.finish()['ok'])
        self.assertFalse(self.bridge.do_setup()['cloud']['active'])

    def test_what_cloudflare_complains_about_is_shown_in_the_window(self):
        self.fail_at = 'deploy'
        self.bridge.do_cloud_start(True)
        job = self.finish()
        self.assertFalse(job['ok'])
        self.assertIn('workers.dev subdomain', '\n'.join(job['lines']))
        self.assertFalse(self.bridge.do_setup()['cloud']['active'])


for name in [n for n in dir(test_cloud.CloudEndToEnd) if n.startswith('test_')]:
    if name not in CloudFromTheApp.__dict__:
        setattr(CloudFromTheApp, name, None)


if __name__ == '__main__':
    unittest.main()
