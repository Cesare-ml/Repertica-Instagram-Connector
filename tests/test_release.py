"""What has to stay in step for a release to reach the installed apps."""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import release_asset                                   # noqa: E402
from repertica_instagram import __version__, updates   # noqa: E402


def read(path):
    return (ROOT / path).read_text(encoding='utf-8')


class Release(unittest.TestCase):
    def test_one_version_everywhere(self):
        versions = {
            'engine': __version__,
            'pyproject': re.search(r'(?m)^version = "(.+)"', read('pyproject.toml')).group(1),
            'app': json.loads(read('app/package.json'))['version'],
            'tauri': json.loads(read('app/src-tauri/tauri.conf.json'))['version'],
            'cargo': re.search(r'(?m)^version = "(.+)"', read('app/src-tauri/Cargo.toml')).group(1),
        }
        self.assertEqual(set(versions.values()), {__version__}, versions)

    def test_each_installer_name_is_the_one_the_app_looks_for(self):
        for label, system, machine in (('windows-x64', 'win32', None), ('macos-arm64', 'darwin', 'arm64'),
                                       ('macos-x64', 'darwin', 'x86_64')):
            self.assertIn(label, read('.github/workflows/release.yml'))
            self.assertTrue(release_asset.asset_name('1.2.3', label).endswith(updates.installer_suffix(system, machine)))

    def test_the_tag_must_match_the_version(self):
        release_asset.check(f'v{__version__}')
        with self.assertRaises(SystemExit):
            release_asset.check('v0.0.1')


if __name__ == '__main__':
    unittest.main()
