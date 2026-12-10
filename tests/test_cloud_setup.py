"""Switching the cloud on and off, with a stand-in for Cloudflare's tool and the real Worker code behind it."""
import json
import subprocess
import unittest
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import test_cloud
from support import FakeUploader
from test_cloud import KEY, NODE, PUBLIC
from repertica_instagram import cloud, cloud_setup
from repertica_instagram.service import Service


class Base(test_cloud.CloudEndToEnd):
    def setUp(self):
        super().setUp()
        # The activation writes a local copy of the cloud's settings: into a scratch folder here.
        scratch = Path(self.tmp.name) / 'cloud'
        scratch.mkdir()
        (scratch / 'wrangler.toml').write_text((cloud_setup.CLOUD_DIR / 'wrangler.toml').read_text(encoding='utf-8'), encoding='utf-8')
        patched = mock.patch.object(cloud_setup, 'CLOUD_DIR', scratch)
        patched.start()
        self.addCleanup(patched.stop)
        cloud.config_path(self.service.store.base).unlink()          # start as the owner does: no cloud yet
        self.service.settings = replace(self.service.settings, expected_username='repertica_demo')
        self.commands = []
        self.said = []

    def wrangler(self, command, **options):
        self.assertNotIn('FAKE_TOKEN', ' '.join(command))
        if command[3:5] == ['d1', 'list']:          # the database is looked up by name
            return SimpleNamespace(returncode=0, stdout=json.dumps(
                [{'name': 'repertica-instagram', 'uuid': '11111111-2222-3333-4444-555555555555'}]))
        self.commands.append((command[3:], options.get('input')))
        if command[3] == 'deploy':
            Path(options['env']['WRANGLER_OUTPUT_FILE_PATH']).write_text(
                json.dumps({'type': 'deploy', 'targets': ['https://repertica-instagram.example.workers.dev']}), encoding='utf-8')
        return SimpleNamespace(returncode=0)

    def switch_on(self, phrase='ATTIVA CLOUD', **extra):
        factory = self.service.cloud_factory
        self.service.cloud_factory = lambda url, key: factory(PUBLIC, key)
        return cloud_setup.switch_on(self.service, say=self.said.append, ask=lambda _: phrase, run=self.wrangler,
                                     which=lambda _: 'npx', new_key=lambda: KEY, now=self.now, **extra)

    def switch_off(self):
        return cloud_setup.switch_off(self.service, say=self.said.append, ask=lambda _: 'SPEGNI CLOUD')


for name in [n for n in dir(test_cloud.CloudEndToEnd) if n.startswith('test_')]:
    setattr(Base, name, None)


class FindingNode(unittest.TestCase):
    def test_on_windows_the_script_for_linux_is_never_picked(self):
        files = {'npx': r'C:\node\npx', 'npx.cmd': r'C:\node\npx.cmd'}
        self.assertEqual(cloud_setup.find_npx(files.get, 'nt'), files['npx.cmd'])
        self.assertEqual(cloud_setup.find_npx(files.get, 'posix'), files['npx'])

    @unittest.skipUnless(NODE and cloud_setup.find_npx(), 'Node non installato')
    def test_what_is_found_on_this_computer_really_starts(self):
        run = subprocess.run([cloud_setup.find_npx(), '--version'], capture_output=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)


@unittest.skipUnless(NODE, 'Node non installato')
class SwitchingTheCloud(Base):
    def test_switching_on_copies_the_queue_and_the_pc_stops_publishing(self):
        _, job = self.queue(60)
        self.assertTrue(self.switch_on())
        self.assertEqual([c[0][0] for c in self.commands], ['login', 'd1', 'deploy', 'secret'])
        self.assertEqual(json.loads(self.commands[-1][1])['IG_ACCESS_TOKEN'], 'FAKE_TOKEN')
        self.assertTrue(self.service.cloud_enabled())
        self.cloud_minute(self.now + timedelta(minutes=60))
        self.run_pc(61)
        self.assertEqual(self.status(job), 'published')
        self.assertEqual(self.posted_by_pc, [])
        self.assertNotIn('FAKE_TOKEN', '\n'.join(self.said))

    def test_without_the_typed_phrase_nothing_happens(self):
        self.assertFalse(self.switch_on(phrase='si'))
        self.assertEqual(self.commands, [])
        self.assertFalse(self.service.cloud_enabled())

    def test_not_while_a_post_is_about_to_go_out(self):
        self.queue(5)
        with self.assertRaisesRegex(ValueError, '15 minuti'):
            self.switch_on()
        self.assertFalse(self.service.cloud_enabled())

    def test_the_wrong_account_activates_nothing(self):
        self.service.settings = replace(self.service.settings, expected_username='altro')
        with self.assertRaisesRegex(ValueError, 'non attivo nulla'):
            self.switch_on()
        self.assertFalse(self.service.cloud_enabled())

    def test_switching_off_empties_the_cloud_and_the_pc_takes_over(self):
        _, job = self.queue(60)
        self.switch_on()
        self.assertTrue(self.switch_off())
        self.assertFalse(self.service.cloud_enabled())
        self.cloud_minute(self.now + timedelta(minutes=60))
        self.assertEqual(self._server('/_world')['published'], 0)
        self.run_pc(60)
        self.assertEqual(len(self.posted_by_pc), 1)
        self.assertEqual(self.status(job), 'published')

    def test_a_second_computer_cannot_take_over_the_queue_of_the_first(self):
        _, job = self.queue(600)
        self.switch_on()
        first = self.service
        other = Service(replace(first.settings, data_dir=Path(self.tmp.name) / 'altro'), cloud_factory=first.cloud_factory,
                        r2_factory=FakeUploader)
        with self.assertRaisesRegex(ValueError, 'un altro computer'):
            cloud_setup.switch_on(other, say=self.said.append, ask=lambda _: 'ATTIVA CLOUD', run=self.wrangler,
                                  which=lambda _: 'npx', new_key=lambda: KEY, now=self.now)
        self.assertFalse(other.cloud_enabled())
        self.cloud_minute(self.now + timedelta(minutes=600))
        self.assertEqual(self._server('/_world')['published'], 1)

    def test_the_status_screen_says_who_publishes(self):
        self.switch_on()
        checks = {c['id']: c for c in self.service.readiness()['checks']}
        self.assertEqual(checks['cloud']['status'], 'ok')


if __name__ == '__main__':
    unittest.main()
