"""A packaged Windows app (the Claude desktop app, the Store Python) keeps a private copy of AppData.

Drafts imported through such an app land in %LOCALAPPDATA%\\Packages\\<app>\\LocalCache\\Local\\...; the Windows
scheduled task and the double-click launchers run outside it, look at another folder and never find them.
The connector must say so (status, doctor) and tell the owner from the runner, once a day.
"""
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from repertica_instagram.overview import format_overview, overview
from repertica_instagram.service import PRIVATE_COPY_NOTICE_FILE, private_copy_of
from repertica_instagram.settings import DEFAULT_DATA_FOLDER, default_data_dir
from support import ready_service

NOW = datetime(2099, 5, 10, 16, 0, tzinfo=timezone.utc)


def make_local_appdata(tmp: str, *packages: str, folder: str = 'ReperticaInstagram') -> tuple[Path, Path, dict]:
    """A fake %LOCALAPPDATA% with the connector data folder and, for each package name, its private copy."""
    root = Path(tmp) / 'Local'
    data = root / folder
    data.mkdir(parents=True)
    for package in packages:
        copy = root / 'Packages' / package / 'LocalCache' / 'Local' / folder
        copy.mkdir(parents=True)
        (copy / 'repertica.db').write_bytes(b'')
    return root, data, {'LOCALAPPDATA': str(root)}


class TestPrivateCopyOf(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = self._tmp.name

    def test_finds_the_copy_a_packaged_app_made_of_the_data_folder(self):
        root, data, env = make_local_appdata(self.tmp, 'Claude_pzs8sxrjxfjjc')
        expected = root / 'Packages' / 'Claude_pzs8sxrjxfjjc' / 'LocalCache' / 'Local' / 'ReperticaInstagram'
        self.assertEqual(private_copy_of(data, system='nt', environ=env), expected)

    def test_a_copy_of_something_else_is_not_ours(self):
        root, data, env = make_local_appdata(self.tmp, 'Claude_pzs8sxrjxfjjc')
        (root / 'Packages' / 'Claude_pzs8sxrjxfjjc' / 'LocalCache' / 'Local' / 'ReperticaInstagram' / 'repertica.db').unlink()
        self.assertIsNone(private_copy_of(data, system='nt', environ=env))     # a folder without our database

    def test_a_data_folder_outside_appdata_is_never_redirected(self):
        root, _, env = make_local_appdata(self.tmp, 'Claude_pzs8sxrjxfjjc')
        elsewhere = Path(self.tmp) / 'D' / 'ReperticaInstagram'
        elsewhere.mkdir(parents=True)
        self.assertIsNone(private_copy_of(elsewhere, system='nt', environ=env))

    def test_only_windows_has_these_copies(self):
        _, data, env = make_local_appdata(self.tmp, 'Claude_pzs8sxrjxfjjc')
        self.assertIsNone(private_copy_of(data, system='posix', environ=env))

    def test_nothing_to_find_without_packages_or_without_the_variable(self):
        root, data, env = make_local_appdata(self.tmp)
        self.assertIsNone(private_copy_of(data, system='nt', environ=env))
        self.assertIsNone(private_copy_of(data, system='nt', environ={}))

    def test_follows_the_folder_name_whatever_it_is(self):
        root, data, env = make_local_appdata(self.tmp, 'Claude_x', folder='Foo')
        sub = root / 'Foo' / 'Bar'
        sub.mkdir()
        deeper = root / 'Packages' / 'Claude_x' / 'LocalCache' / 'Local' / 'Foo' / 'Bar'
        deeper.mkdir()
        (deeper / 'repertica.db').write_bytes(b'')
        self.assertEqual(private_copy_of(sub, system='nt', environ=env), deeper)

    def test_with_several_apps_the_first_one_that_holds_our_database_wins(self):
        root, data, env = make_local_appdata(self.tmp, 'Zeta_app', 'Alpha_app')
        found = private_copy_of(data, system='nt', environ=env)
        self.assertEqual(found.parts[-4], 'Alpha_app')          # ...\Packages\<app>\LocalCache\Local\ReperticaInstagram

    def test_ties_in_with_where_the_program_puts_its_data_by_default(self):
        root, _, env = make_local_appdata(self.tmp, 'Claude_x')
        self.assertEqual(DEFAULT_DATA_FOLDER, 'ReperticaInstagram')
        if os.name != 'nt':
            self.skipTest('the default data folder is under LOCALAPPDATA only on Windows')
        with patch.dict(os.environ, {'LOCALAPPDATA': str(root), 'REPERTICA_DATA_DIR': ''}):
            self.assertEqual(default_data_dir(), root / DEFAULT_DATA_FOLDER)
            self.assertIsNotNone(private_copy_of(default_data_dir()))


class TestStatusSaysSo(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def test_readiness_fails_and_names_the_fix(self):
        service, _ = ready_service(self._tmp.name)
        copy = Path(self._tmp.name) / 'Packages' / 'App' / 'LocalCache' / 'Local' / 'ReperticaInstagram'
        with patch('repertica_instagram.service.private_copy_of', return_value=copy) as probe:
            report = service.readiness()
        probe.assert_called_with(service.settings.data_dir)               # it looks for THIS data folder's copy
        row = next(c for c in report['checks'] if c['id'] == 'data')
        self.assertEqual(row['status'], 'fail')
        self.assertIn(str(copy), row['detail'])
        self.assertIn('REPERTICA_DATA_DIR', row['action'])
        self.assertFalse(report['ready_for_scheduled_posts'])
        self.assertEqual(report['checks'][0]['id'], 'data')               # the first thing the owner reads

    def test_status_screen_shows_the_problem(self):
        service, _ = ready_service(self._tmp.name)
        with patch('repertica_instagram.service.private_copy_of', return_value=Path('copia-privata')):
            text = format_overview(overview(service))
        self.assertIn('[FAIL]', text)
        self.assertIn('copia privata', text)
        self.assertIn('NON ancora pronto', text)

    def test_no_row_when_there_is_no_private_copy(self):
        service, _ = ready_service(self._tmp.name)
        report = service.readiness()
        self.assertNotIn('data', [c['id'] for c in report['checks']])


class TestRunnerTellsTheOwner(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.toasts = []
        self.service, _ = ready_service(self._tmp.name)
        self.service.notifier = lambda title, body: self.toasts.append((title, body))
        self.marker = Path(self._tmp.name) / PRIVATE_COPY_NOTICE_FILE

    def run_at(self, when, found=True):
        with patch('repertica_instagram.service.private_copy_of', return_value=Path('copia') if found else None):
            return self.service.run_due(when)

    def test_one_toast_a_day_while_the_problem_lasts(self):
        self.run_at(NOW)
        self.assertEqual(len(self.toasts), 1)
        title, body = self.toasts[0]
        self.assertIn('serve la tua attenzione', title)
        self.assertIn('copia privata', body)
        self.assertIn('Stato.cmd', body)
        self.run_at(NOW + timedelta(minutes=5))
        self.run_at(NOW + timedelta(hours=23))
        self.assertEqual(len(self.toasts), 1)                              # not every five minutes
        self.run_at(NOW + timedelta(hours=25))
        self.assertEqual(len(self.toasts), 2)

    def test_quiet_when_the_data_is_where_it_should_be(self):
        self.run_at(NOW, found=False)
        self.assertEqual(self.toasts, [])
        self.assertFalse(self.marker.exists())

    def test_without_a_notifier_the_run_still_goes_on(self):
        self.service.notifier = None
        self.assertEqual(self.run_at(NOW), [])
        self.assertTrue(self.marker.exists())

    def test_a_marker_that_cannot_be_written_means_no_toast_not_a_toast_every_run(self):
        self.marker.mkdir()                                                # reading or writing it raises OSError
        self.assertEqual(self.run_at(NOW), [])
        self.assertEqual(self.toasts, [])


if __name__ == '__main__':
    unittest.main()
