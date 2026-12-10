"""No live network or real user secrets are exercised here."""
import io
import os
import stat
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from unittest.mock import patch

from repertica_instagram.onboarding import (
    connect_instagram, _replace_pins, _get_saved_values, _atomic_save,
)
from repertica_instagram.meta import MetaError
from repertica_instagram.__main__ import main
from repertica_instagram.settings import Settings


def demo_settings(directory):
    return Settings(
        data_dir=Path(directory), access_token='', ig_user_id='', expected_username='',
        graph_version='v27.0', r2_account_id='', r2_access_key_id='', r2_secret_key='',
        r2_bucket='', r2_public_base_url='', logo_path='', allow_replies=False,
    )


def factory_for(username='repertica', user_id='17841400000001', account_type='BUSINESS', quota_error=False):
    calls=[]
    class FakeAPI:
        def __init__(self, settings):
            self.settings=settings
            calls.append(settings)

        def profile(self, fields=None):
            if fields != 'user_id,username,account_type':
                raise AssertionError('The wizard must probe only minimal identity fields')
            return {'user_id':user_id,'username':username,'account_type':account_type}

        def publishing_limit(self):
            if quota_error:
                raise MetaError('no scope')
            return {'quota_usage': 0}
    return FakeAPI,calls


class TestOnboarding(unittest.TestCase):
    def test_links_verified_profile_preserves_r2_and_never_prints_token(self):
        secret='IGAA' + 'x'*100
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'.env'
            original='# Repertica settings\nR2_BUCKET=media\nIG_ACCESS_TOKEN=\nIG_USER_ID=\nIG_EXPECTED_USERNAME=\nR2_PUBLIC_BASE_URL=https://cdn.example.com\n'
            path.write_text(original,encoding='utf-8')
            say=[]
            api,calls=factory_for()
            result=connect_instagram(demo_settings(d),path,
                ask=lambda _, seq=iter(['@repertica','COLLEGA @repertica']): next(seq),
                ask_secret=lambda _:secret, say=say.append, api_factory=api)
            saved=path.read_text(encoding='utf-8')
            self.assertEqual(result['user_id'],'17841400000001')
            self.assertEqual(result['publishing_check'],'quota_readable')
            self.assertIn('R2_BUCKET=media',saved)
            self.assertIn('R2_PUBLIC_BASE_URL=https://cdn.example.com',saved)
            self.assertIn('IG_ACCESS_TOKEN='+secret,saved)
            self.assertIn('IG_USER_ID=17841400000001',saved)
            self.assertIn('IG_EXPECTED_USERNAME=repertica',saved)
            self.assertEqual(len(calls),2)
            self.assertEqual(calls[0].ig_user_id,'pending')
            self.assertEqual(calls[1].ig_user_id,'17841400000001')
            self.assertNotIn(secret,str(result)+' '.join(say))
            if os.name != 'nt':
                self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)

    def test_rejects_mismatched_token_before_saving(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'.env'
            path.write_text('R2_BUCKET=keep\n')
            api,_=factory_for(username='someone_else')
            with self.assertRaisesRegex(ValueError,'non a @repertica'):
                connect_instagram(demo_settings(d),path,
                    ask=lambda _: 'repertica',ask_secret=lambda _:'IGAA'+'x'*50,
                    say=lambda _:None,api_factory=api)
            self.assertEqual(path.read_text(),'R2_BUCKET=keep\n')

    def test_blocks_switching_a_pinned_account(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'.env'
            original='IG_ACCESS_TOKEN=OLD\nIG_USER_ID=1234567890\nIG_EXPECTED_USERNAME=repertica\n'
            path.write_text(original)
            api,_=factory_for()
            with self.assertRaisesRegex(ValueError,'IG_USER_ID'):
                connect_instagram(demo_settings(d),path,
                    ask=lambda _: 'repertica',ask_secret=lambda _: 'IGAA'+'x'*50,
                    say=lambda _:None,api_factory=api)
            self.assertEqual(path.read_text(),original)

    def test_same_account_can_rotate_token(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'.env'
            path.write_text('IG_ACCESS_TOKEN=OLD\nIG_USER_ID=17841400000001\nIG_EXPECTED_USERNAME=repertica\nR2_BUCKET=media\n')
            api,_=factory_for(quota_error=True)
            result=connect_instagram(demo_settings(d),path,
                ask=lambda _, seq=iter(['@repertica','COLLEGA @repertica']): next(seq),
                ask_secret=lambda _:'IGAA'+'a'*90,say=lambda _:None,api_factory=api)
            self.assertEqual(result['publishing_check'],'needs_verification')
            self.assertIn('IG_ACCESS_TOKEN=IGAA'+'a'*90,path.read_text())
            self.assertIn('R2_BUCKET=media',path.read_text())

    def test_requires_explicit_human_confirmation(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'.env'
            api,_=factory_for()
            with self.assertRaisesRegex(ValueError,'Conferma'):
                connect_instagram(demo_settings(d),path,
                    ask=lambda _, seq=iter(['repertica','NO']): next(seq),
                    ask_secret=lambda _:'IGAA'+'x'*50,say=lambda _:None,api_factory=api)
            self.assertFalse(path.exists())

    def test_rejects_personal_account_and_invalid_token(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'.env'
            api,_=factory_for(account_type='PERSONAL')
            with self.assertRaisesRegex(ValueError,'Business/Creator'):
                connect_instagram(demo_settings(d),path,
                    ask=lambda _: 'repertica',ask_secret=lambda _:'IGAA'+'x'*50,
                    say=lambda _:None,api_factory=api)
            with self.assertRaisesRegex(ValueError,'Token non valido'):
                connect_instagram(demo_settings(d),path,
                    ask=lambda _: 'repertica',ask_secret=lambda _:'bad\ntoken',
                    say=lambda _:None,api_factory=api)
            self.assertFalse(path.exists())

    def test_duplicates_and_symlinks_are_rejected(self):
        with self.assertRaisesRegex(ValueError,'più righe'):
            _get_saved_values('IG_USER_ID=1\nIG_USER_ID=2\n')
        with tempfile.TemporaryDirectory() as d:
            secret=Path(d)/'elsewhere'
            secret.write_text('R2_BUCKET=original')
            link=Path(d)/'.env'
            try:
                link.symlink_to(secret)
            except OSError:
                self.skipTest('symbolic links not supported on this OS')
            with self.assertRaisesRegex(ValueError,'simbolico'):
                _atomic_save(link,'IG_ACCESS_TOKEN=TEST')
            self.assertEqual(secret.read_text(),'R2_BUCKET=original')

    def test_cli_cannot_connect_via_pipe_or_env_override(self):
        with patch('repertica_instagram.__main__.sys.stdin.isatty',return_value=False):
            stderr=io.StringIO()
            with patch('sys.stderr',stderr):
                self.assertEqual(main(['connect']),2)
            self.assertIn('terminale interattivo',stderr.getvalue())
        with patch('repertica_instagram.__main__.sys.stdin.isatty',return_value=True),\
             patch('repertica_instagram.__main__.sys.stdout.isatty',return_value=True),\
             patch.dict(os.environ, {'IG_ACCESS_TOKEN':'SENSITIVE_EXPORTED_TOKEN'}):
            stderr=io.StringIO()
            with patch('sys.stderr',stderr):
                self.assertEqual(main(['connect']),2)
            self.assertIn('IG_ACCESS_TOKEN',stderr.getvalue())
            self.assertNotIn('SENSITIVE_EXPORTED_TOKEN',stderr.getvalue())


if __name__ == '__main__':
    unittest.main()
