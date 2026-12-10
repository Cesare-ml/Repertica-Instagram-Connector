"""More than one Instagram account: each in its own world, never mixing."""
import json
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from support import FakeUploader, connected_settings, make_post, meta_factory
from repertica_instagram import accounts, cloud_setup
from repertica_instagram.gui_bridge import Bridge
from repertica_instagram.meta import MetaError
from repertica_instagram.service import Service

TOKEN = 'T' * 40


class FakeLogin:
    """Meta's answer while connecting: the one system user token sees these accounts."""
    sees = {'artista.studio': '17841400000000002'}

    def __init__(self, settings):
        pass


def discover(settings, token, handle, api_factory):
    if handle not in FakeLogin.sees:
        raise MetaError('account non visibile')
    return 'unified', FakeLogin.sees[handle], handle, 'CREATOR'


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        factory, self.posted = meta_factory()
        self.settings = connected_settings(Path(self.tmp.name) / 'data', api_mode='unified', access_token=TOKEN)
        self.main = Service(self.settings, meta_factory=factory, r2_factory=FakeUploader)
        self.said = []

    def add(self, answers):
        answers = iter(answers)
        with mock.patch('repertica_instagram.onboarding._discover_account', discover):
            return accounts.add_account(self.settings, ask=lambda _: next(answers),
                                        ask_secret=lambda _: self.fail('no token needed'), say=self.said.append)

    def queue(self, service, name, minutes=5):
        folder = make_post(Path(self.tmp.name) / 'in', name, caption=f'{name} #arte')
        draft = service.import_folder(folder)['id']
        service.approve(draft)
        service.schedule(draft, (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat())
        return draft


class AddingAnAccount(Base):
    def test_the_token_already_in_use_is_enough_when_it_sees_the_account(self):
        self.assertEqual(self.add(['@Artista.Studio', 'COLLEGA @artista.studio']), 'artista.studio')
        self.assertEqual(accounts.list_accounts(self.settings.data_dir), ['artista.studio'])
        other = accounts.settings_for(self.settings, 'artista.studio')
        self.assertEqual((other.ig_user_id, other.expected_username, other.access_token),
                         ('17841400000000002', 'artista.studio', TOKEN))
        self.assertNotEqual(other.data_dir, self.settings.data_dir)
        self.assertEqual(other.r2_bucket, self.settings.r2_bucket)
        self.assertNotIn(TOKEN, '\n'.join(self.said))

    def test_nothing_is_saved_without_the_typed_confirmation(self):
        with self.assertRaises(ValueError):
            self.add(['@artista.studio', 'si'])
        self.assertEqual(accounts.list_accounts(self.settings.data_dir), [])

    def test_the_main_account_cannot_be_added_again_and_names_cannot_escape_the_folder(self):
        with self.assertRaisesRegex(ValueError, 'principale'):
            self.add(['@repertica'])
        for bad in ('../..', 'a..b', 'a/b', '', 'x' * 31):
            with self.assertRaises(ValueError, msg=bad):
                accounts.account_name(bad)

    def test_a_missing_value_is_never_borrowed_from_the_main_account(self):
        folder = self.settings.data_dir / 'accounts' / 'vuoto'
        folder.mkdir(parents=True)
        (folder / 'account.env').write_text('IG_EXPECTED_USERNAME=vuoto\n', encoding='utf-8')
        other = accounts.settings_for(self.settings, 'vuoto')
        self.assertEqual((other.access_token, other.ig_user_id), ('', ''))


class TwoAccounts(Base):
    def setUp(self):
        super().setUp()
        self.add(['@artista.studio', 'COLLEGA @artista.studio'])
        self.bridge = Bridge(self.main)

    def test_each_account_sees_only_its_own_posts(self):
        mine = self.queue(self.main, 'repertica-post')
        hello = self.bridge.do_switch_account('artista.studio')
        self.assertEqual((hello['account'], hello['account_id'], hello['calendar_dir']),
                         ('artista.studio', 'artista.studio', None))
        self.assertEqual(self.bridge.do_queue()['jobs'], [])
        with self.assertRaises(ValueError):
            self.bridge.do_post(mine)
        self.assertEqual(self.bridge.do_switch_account('')['account'], 'repertica')
        self.assertEqual(len(self.bridge.do_queue()['jobs']), 1)
        self.assertEqual([a['id'] for a in self.bridge.do_accounts()['accounts']], ['', 'artista.studio'])

    def test_the_periodic_run_publishes_for_every_account_with_its_own_connection(self):
        used = []
        factory = self.main.meta_factory

        class Recording(factory):
            def __init__(self, settings):
                super().__init__(settings)
                self.who = settings.expected_username

            def publish_carousel(self, urls, caption):
                used.append((self.who, caption.split()[0]))
                return super().publish_carousel(urls, caption)

        self.main.meta_factory = Recording
        other = accounts.service_for(self.main, accounts.settings_for(self.settings, 'artista.studio'))
        self.queue(self.main, 'di-repertica', 2)
        self.queue(other, 'di-studio', 2)
        later = datetime.now(timezone.utc) + timedelta(minutes=3)
        with mock.patch.object(Service, 'run_due', lambda service, now=None, real=Service.run_due: real(service, later)):
            self.main.run_due()
            accounts.run_others(self.main)
        self.assertEqual(sorted(used), [('artista.studio', 'di-studio'), ('repertica', 'di-repertica')])

    def test_one_broken_account_does_not_stop_the_others(self):
        folder = self.settings.data_dir / 'accounts' / 'rotto'
        folder.mkdir(parents=True)
        (folder / 'account.env').write_bytes(b'\xff\xfe\x00 non e un file')
        self.assertIn('artista.studio', accounts.run_others(self.main))

    def test_the_cloud_scripts_ask_which_account(self):
        chosen = accounts.choose_account(self.settings, ask=lambda _: '2', say=self.said.append)
        self.assertEqual(chosen.account, 'artista.studio')
        self.assertEqual(accounts.choose_account(self.settings, ask=lambda _: '1', say=self.said.append).account, '')
        with self.assertRaises(ValueError):
            accounts.choose_account(self.settings, ask=lambda _: '9', say=self.said.append)


class CloudForAnotherAccount(unittest.TestCase):
    def test_it_gets_its_own_worker_and_database(self):
        calls = []
        databases = []

        def wrangler(command, **options):
            args = command[3:]
            calls.append(args)
            if args[:2] == ['d1', 'create']:
                databases.append({'name': args[2], 'uuid': '11111111-2222-3333-4444-555555555555'})
            return SimpleNamespace(returncode=0, stdout='wrangler 4\n' + json.dumps(databases))

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / 'wrangler.toml').write_text(
                (cloud_setup.CLOUD_DIR / 'wrangler.toml').read_text(encoding='utf-8'), encoding='utf-8')
            with mock.patch.object(cloud_setup, 'CLOUD_DIR', folder):
                name, extra = cloud_setup._prepare_config(wrangler, 'npx', 'artista.studio')
                self.assertEqual((name, extra), ('repertica-instagram-artista-studio',
                                                 ['--config', 'wrangler.artista-studio.toml']))
                config = (folder / 'wrangler.artista-studio.toml').read_text(encoding='utf-8')
                self.assertIn('name = "repertica-instagram-artista-studio"', config)
                self.assertIn('database_id = "11111111-2222-3333-4444-555555555555"', config)
                self.assertEqual(cloud_setup._prepare_config(wrangler, 'npx', ''),
                                 ('repertica-instagram', ['--config', 'wrangler.local.toml']))
                self.assertIn('database_name = "repertica-instagram"\n', (folder / 'wrangler.local.toml').read_text(encoding='utf-8'))
        self.assertEqual(sum(1 for c in calls if c[:2] == ['d1', 'create']), 2)


if __name__ == '__main__':
    unittest.main()
