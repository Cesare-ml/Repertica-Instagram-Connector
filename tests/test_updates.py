"""New versions from GitHub releases, with a stand-in for GitHub."""
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError, URLError

from support import FakeUploader, meta_factory, settings_for
from repertica_instagram import updates
from repertica_instagram.gui_bridge import Bridge
from repertica_instagram.service import Service

INSTALLER = b'MZ the installer' * 100
BASE = f'https://github.com/{updates.REPOSITORY}/releases/download/v9.1.0/'
NAME = 'Repertica-Instagram_9.1.0_windows-x64-setup.exe'


def release(**changes):
    asset = {'name': NAME, 'browser_download_url': BASE + NAME, 'size': len(INSTALLER),
             'digest': 'sha256:' + hashlib.sha256(INSTALLER).hexdigest()}
    asset.update(changes.pop('asset', {}))
    return {'tag_name': 'v9.1.0', 'body': 'Novità', 'draft': False, 'prerelease': False, 'assets': [asset], **changes}


def github(data=None, file=INSTALLER, error=None):
    def opener(request, timeout=None):
        if error:
            raise error
        if 'api.github.com' in request.full_url:
            return io.BytesIO(json.dumps(data if data is not None else release()).encode())
        return io.BytesIO(file)
    return opener


class Checking(unittest.TestCase):
    def check(self, current, **kw):
        return updates.check(current, github(**kw), suffix='_windows-x64-setup.exe')

    def test_a_newer_release_is_reported(self):
        found = self.check('9.0.0')
        self.assertEqual((found['available'], found['version'], found['download']), (True, '9.1.0', True))

    def test_versions_are_compared_as_numbers(self):
        self.assertFalse(self.check('9.1.0')['available'])
        self.assertFalse(self.check('10.0.0')['available'])
        self.assertTrue(self.check('9.0.99')['available'])

    def test_drafts_and_previews_are_not_offered(self):
        for flag in ('draft', 'prerelease'):
            self.assertFalse(self.check('1.0.0', data=release(**{flag: True}))['available'])

    def test_no_release_or_private_repository_means_no_update(self):
        missing = HTTPError('u', 404, 'Not Found', {}, None)
        self.assertFalse(self.check('1.0.0', error=missing)['available'])

    def test_no_internet_is_a_sentence(self):
        with self.assertRaisesRegex(updates.UpdateError, 'connessione'):
            self.check('1.0.0', error=URLError('offline'))

    def test_each_computer_gets_its_own_installer(self):
        self.assertEqual(updates.installer_suffix('win32'), '_windows-x64-setup.exe')
        self.assertEqual(updates.installer_suffix('darwin', 'arm64'), '_macos-arm64.dmg')
        self.assertEqual(updates.installer_suffix('darwin', 'x86_64'), '_macos-x64.dmg')
        self.assertIsNone(updates.installer_suffix('linux'))


class Downloading(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)

    def download(self, **kw):
        return updates.download('9.0.0', self.folder, github(**kw), suffix='_windows-x64-setup.exe')

    def test_the_installer_arrives_complete(self):
        self.assertEqual(self.download().read_bytes(), INSTALLER)

    def test_a_file_that_differs_from_the_published_one_is_thrown_away(self):
        for bad in (b'something else' * 100, INSTALLER[:-3]):
            with self.assertRaisesRegex(updates.UpdateError, 'non corrisponde'):
                self.download(file=bad)
            self.assertEqual(list(self.folder.iterdir()), [])

    def test_only_files_of_this_repository_are_downloaded(self):
        for asset in ({'browser_download_url': 'https://evil.example/x.exe'}, {'name': '..\\x_windows-x64-setup.exe'}):
            with self.assertRaisesRegex(updates.UpdateError, 'installer'):
                self.download(data=release(asset=asset))
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_from_the_app_the_installer_is_downloaded_then_opened(self):
        factory, _ = meta_factory()
        bridge = Bridge(Service(settings_for(self.folder / 'data'), meta_factory=factory, r2_factory=FakeUploader))
        opened = []
        suffix = updates.installer_suffix()
        if not suffix:
            self.skipTest('nessun installer per questo sistema')
        name = f'Repertica-Instagram_9.1.0{suffix}'
        bridge.update_opener = github(data=release(asset={'name': name, 'browser_download_url': BASE + name}))
        bridge.open_installer = opened.append
        bridge.downloads = self.folder / 'Downloads'
        self.assertTrue(bridge.do_update_check('9.0.0')['available'])
        bridge.do_update_install('9.0.0')
        self.assertEqual([p.name for p in opened], [name])


if __name__ == '__main__':
    unittest.main()
