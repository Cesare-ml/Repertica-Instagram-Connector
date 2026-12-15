"""The Instagram chats: the real PC code talking to the real Worker code (inbox/), with a fake Instagram.

Needs Node 22 (for the Worker's own test server); skipped without it. No network beyond this computer.
"""
import json
import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.error import URLError
from urllib.request import Request, urlopen

from support import connected_settings
from repertica_instagram import backup, inbox, inbox_setup
from repertica_instagram.gui_bridge import Bridge
from repertica_instagram.service import Service

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / 'inbox' / 'test' / 'serve.mjs'
NODE = shutil.which('node')
PUBLIC = 'https://repertica-chats.example.workers.dev'
KEY = 'k' * 40                                  # the two inbox/test/support.mjs expects
PASSWORD = 'codice-di-prova-molto-lungo-123'


@unittest.skipUnless(NODE, 'Node non installato')
class Chats(unittest.TestCase):
    def setUp(self):
        self.server = subprocess.Popen([NODE, str(SERVER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(self._stop)
        self.port = int(self.server.stdout.readline())
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.online = True
        self.commands = []
        self.said = []
        # The activation writes a local copy of the service's settings: into a scratch folder here.
        scratch = Path(self.tmp.name) / 'inbox'
        scratch.mkdir()
        (scratch / 'wrangler.toml').write_text((ROOT / 'inbox' / 'wrangler.toml').read_text(encoding='utf-8'), encoding='utf-8')
        patched = mock.patch.object(inbox_setup, 'INBOX_DIR', scratch)
        patched.start()
        self.addCleanup(patched.stop)
        self.scratch = scratch
        self.service = Service(connected_settings(Path(self.tmp.name) / 'data', expected_username='repertica_demo'))

    def _stop(self):
        self.server.stdin.close()
        self.server.wait(timeout=10)
        self.server.stdout.close()

    def client(self, url, key):
        def opener(request, timeout=None):
            if not self.online:
                raise URLError('offline')
            local = Request(request.full_url.replace(PUBLIC, f'http://127.0.0.1:{self.port}'), data=request.data,
                            headers=dict(request.header_items()), method=request.get_method())
            return urlopen(local, timeout=timeout)
        return inbox.InboxClient(url, key, opener=opener)

    def wrangler(self, command, **options):
        self.assertEqual(command[2], 'wrangler@4.165.0')
        self.assertNotIn('FAKE_TOKEN', ' '.join(command))
        if command[3:5] == ['d1', 'list']:
            return SimpleNamespace(returncode=0, stdout=json.dumps(
                [{'name': 'repertica-chats', 'uuid': '11111111-2222-3333-4444-555555555555'}]))
        self.assertEqual(Path(options['cwd']), self.scratch, 'never from the publishing service\'s folder')
        self.commands.append((command[3:], options.get('input')))
        if command[3] == 'deploy':
            Path(options['env']['WRANGLER_OUTPUT_FILE_PATH']).write_text(
                json.dumps({'type': 'deploy', 'targets': [PUBLIC]}), encoding='utf-8')
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    def switch_on(self, phrase='ATTIVA CHAT'):
        return inbox_setup.switch_on(self.service, say=self.said.append, ask=lambda _: phrase, run=self.wrangler,
                                     which=lambda _: 'npx', factory=self.client,
                                     new_secret=lambda size: KEY if size == 32 else PASSWORD)

    def bridge(self):
        bridge = Bridge(self.service)
        bridge.inbox_factory = self.client
        bridge.system_run = self.wrangler
        bridge.which = lambda _: 'npx'
        return bridge

    def call(self, bridge, method, **params):
        reply = bridge.handle({'id': 1, 'method': method, 'params': params})
        self.assertTrue(reply['ok'], reply)
        return reply['result']

    def test_switching_on_creates_a_separate_service_and_reads_the_chats(self):
        self.assertTrue(self.switch_on())
        self.assertEqual([c[0][0] for c in self.commands], ['login', 'd1', 'deploy', 'secret'])
        sent = json.loads(self.commands[-1][1])
        self.assertEqual((sent['IG_ACCESS_TOKEN'], sent['INBOX_KEY'], sent['INBOX_PASSWORD']), ('FAKE_TOKEN', KEY, PASSWORD))
        self.assertIn('database_name = "repertica-chats"', (self.scratch / 'wrangler.local.toml').read_text(encoding='utf-8'))
        self.assertEqual(inbox.read_config(self.service.store.base),
                         {'url': PUBLIC, 'key': KEY, 'password': PASSWORD, 'send': False})
        self.assertEqual(sent['INBOX_SEND'], 'off')
        said = '\n'.join(self.said)
        self.assertIn('8 chat lette', said)
        self.assertNotIn('FAKE_TOKEN', said)
        self.assertNotIn(PASSWORD, said)
        self.assertFalse(self.service.cloud_enabled(), 'the publishing stays as it was')

    def test_without_the_typed_phrase_nothing_happens(self):
        self.assertFalse(self.switch_on(phrase='si'))
        self.assertEqual(self.commands, [])
        self.assertFalse(inbox.enabled(self.service.store.base))

    def test_an_update_keeps_the_same_secrets(self):
        self.switch_on()
        inbox.write_config(self.service.store.base, PUBLIC, KEY, PASSWORD)
        self.commands.clear()
        inbox_setup.switch_on(self.service, say=self.said.append, ask=lambda _: 'ATTIVA CHAT', run=self.wrangler,
                              which=lambda _: 'npx', factory=self.client,
                              new_secret=lambda size: self.fail('the secrets already exist'))
        self.assertEqual(json.loads(self.commands[-1][1])['INBOX_PASSWORD'], PASSWORD)

    def test_sending_is_switched_on_and_off_only_by_its_own_phrase(self):
        def activate(*answers):
            replies = iter(answers)
            self.commands.clear()
            self.assertTrue(inbox_setup.switch_on(self.service, say=self.said.append, ask=lambda _: next(replies),
                                                  run=self.wrangler, which=lambda _: 'npx', factory=self.client,
                                                  new_secret=lambda size: KEY if size == 32 else PASSWORD))
            return (inbox.read_config(self.service.store.base)['send'],
                    json.loads(self.commands[-1][1])['INBOX_SEND'])

        self.assertEqual(activate('ATTIVA CHAT', 'si'), (False, 'off'))
        self.assertEqual(activate('ATTIVA CHAT', 'ATTIVA INVIO'), (True, 'on'))
        self.assertEqual(activate('ATTIVA CHAT', ''), (True, 'on'), 'an update keeps it')
        bridge = self.bridge()
        self.commands.clear()
        self.call(bridge, 'inbox_start', on=True)          # the app's button types neither phrase
        bridge.inbox_thread.join(30)
        self.assertEqual(json.loads(self.commands[-1][1])['INBOX_SEND'], 'on')
        self.assertEqual(activate('ATTIVA CHAT', 'SPEGNI INVIO'), (False, 'off'))

    def test_the_screen_lists_reads_and_marks(self):
        bridge = self.bridge()
        state = self.call(bridge, 'inbox')
        self.assertEqual((state['active'], state['ready']), (False, True))
        self.switch_on()
        screen = self.call(bridge, 'inbox')
        self.assertEqual(sorted(c['user'] for c in screen['chats']),
                         ['giulia.esempio', 'marco.prova', 'non.leggibile', 'offerte.bot', 'sara.demo'])
        self.assertEqual(screen['counts']['reactions'], 2)
        chat = self.call(bridge, 'inbox_chat', chat_id='quote')['chat']
        self.assertEqual([m['from'] for m in chat['messages']], ['them', 'me', 'them'])
        marked = self.call(bridge, 'inbox_mark', chat_id='quote', label='quote', note='50x70')['chat']
        self.assertEqual((marked['label'], marked['note']), ('quote', '50x70'))
        self.assertEqual(self.call(bridge, 'inbox', filter_name='clients')['chats'][0]['id'], 'quote')
        self.assertTrue(self.call(bridge, 'inbox_mark', chat_id='show', handled=True)['chat']['handled'])
        self.assertEqual(self.call(bridge, 'inbox_refresh'), {'error': None})
        access = self.call(bridge, 'inbox_access')
        self.assertEqual((access['address'], access['code'], access['assistants']), (PUBLIC + '/mcp', PASSWORD, 0))
        self.assertEqual(self.call(bridge, 'inbox_disconnect'), {'assistants': 0})

    def test_offline_the_screen_says_so_and_keeps_its_buttons(self):
        self.switch_on()
        self.online = False
        screen = self.call(self.bridge(), 'inbox')
        self.assertTrue(screen['active'])
        self.assertIn('non è raggiungibile', screen['problem'])
        reply = self.bridge().handle({'id': 1, 'method': 'inbox_chat', 'params': {'chat_id': 'quote'}})
        self.assertEqual(reply['error']['kind'], 'user')

    def test_owner_reviews_a_saved_draft_from_the_screen(self):
        self.switch_on()
        bridge = self.bridge()
        cfg = self.call(bridge, 'inbox_reply_settings', revision='', instructions='Scrivi in italiano', review_only=True)
        screen = self.call(bridge, 'inbox', channel='instagram')
        self.assertEqual(screen['settings'], cfg)
        self.assertEqual(self.call(bridge, 'inbox', channel='messenger')['total'], 0)
        chat = self.call(bridge, 'inbox_chat', chat_id='quote')['chat']
        data = dict(chat_id='quote', last_message_id=chat['last_message_id'], revision=cfg['revision'],
                    draft_id='', text='Ti rispondo presto.')
        saved = self.call(bridge, 'inbox_draft', **data)
        self.assertFalse(saved['sent'])
        draft = self.call(bridge, 'inbox', filter_name='drafts')['chats'][0]['draft']
        self.assertEqual(draft['text'], data['text'])
        self.call(bridge, 'inbox_discard', chat_id='quote', draft_id=draft['id'])
        self.assertEqual(self.call(bridge, 'inbox', filter_name='drafts')['total'], 0)

    def test_page_credentials_are_checked_by_reading_only_and_never_appear_in_errors(self):
        seen = []
        token = 'page-fake-token-for-test'

        def opener(request, timeout):
            self.assertEqual(request.get_method(), 'GET')
            self.assertEqual(request.get_header('Authorization'), 'Bearer ' + token)
            self.assertNotIn(token, request.full_url)
            seen.append(request.full_url)
            return io.BytesIO(b'{"id":"712","name":"Demo"}' if '/me?' in request.full_url else b'{"data":[]}')

        checked = inbox_setup.page_secrets({'page_id': '712', 'token': token}, 'v27.0', opener)
        self.assertEqual(checked['FB_PAGE_NAME'], 'Demo')
        self.assertIn('712/conversations?platform=messenger', seen[-1])
        with self.assertRaisesRegex(ValueError, 'altra Pagina'):
            inbox_setup.page_secrets({'page_id': '713', 'token': token}, 'v27.0', opener)
        with self.assertRaises(ValueError) as fault:
            inbox_setup.page_secrets({'page_id': '712', 'token': token}, 'v27.0', mock.Mock(side_effect=URLError(token)))
        self.assertNotIn(token, str(fault.exception))
        self.assertEqual(inbox_setup.page_secrets({'disconnect': True}, 'v27.0'), inbox_setup.PAGE_OFF)

    def test_connecting_a_page_uses_only_secret_input_and_does_not_store_the_page_token(self):
        self.switch_on()
        token = 'page-fake-token-for-test'
        page = {'FB_PAGE_ID': '712', 'FB_PAGE_NAME': 'Demo', 'FB_PAGE_TOKEN': token}
        client = mock.Mock()
        client.status.return_value = {'messenger': None}
        client.check.return_value = {'account': 'repertica_demo', 'messenger_page': '712'}
        client.sync.return_value = {'counts': {'all': 1}, 'complete': True}
        with mock.patch.object(inbox_setup, 'page_secrets', return_value=page):
            inbox_setup.switch_on(self.service, say=self.said.append, ask=lambda _: 'ATTIVA CHAT', run=self.wrangler,
                                  which=lambda _: 'npx', factory=lambda *_: client, messenger={'page_id': '712', 'token': token})
        self.assertEqual(json.loads(self.commands[-1][1])['FB_PAGE_TOKEN'], token)
        self.assertNotIn(token, repr([cmd for cmd, _ in self.commands]))
        self.assertNotIn(token, repr(self.said))
        self.assertNotIn(token, inbox.config_path(self.service.store.base).read_text(encoding='utf-8'))
        client.status.return_value = {'messenger': {'page_id': '712'}}
        client.check.return_value['messenger_page'] = None
        inbox_setup.switch_on(self.service, say=self.said.append, ask=lambda _: 'ATTIVA CHAT', run=self.wrangler,
                              which=lambda _: 'npx', factory=lambda *_: client, messenger={'disconnect': True})
        self.assertEqual(json.loads(self.commands[-1][1])['FB_PAGE_TOKEN'], 'spento')
        client.clear_messenger.assert_called_once()

    def test_the_owner_switches_on_and_off_from_the_app(self):
        bridge = self.bridge()
        with mock.patch.object(inbox_setup.secrets, 'token_urlsafe', lambda size: KEY if size == 32 else PASSWORD):
            self.call(bridge, 'inbox_start', on=True)
            bridge.inbox_thread.join(30)
        job = self.call(bridge, 'inbox_job')
        self.assertEqual((job['done'], job['ok']), (True, True), job['lines'])
        self.assertNotIn(PASSWORD, '\n'.join(job['lines']))
        with mock.patch.object(inbox_setup.secrets, 'token_urlsafe', lambda size: self.fail('not needed')):
            self.call(bridge, 'inbox_start', on=False)
            bridge.inbox_thread.join(30)
        self.assertTrue(self.call(bridge, 'inbox_job')['ok'])
        self.assertFalse(self.call(bridge, 'inbox')['active'])

    def test_the_terminal_shows_how_to_sign_an_assistant_in(self):
        self.switch_on()
        self.assertNotIn(PASSWORD, '\n'.join(self.said))        # the app shows these lines: no code among them
        shown = []
        inbox_setup.show_access(self.service, say=shown.append)
        self.assertIn(f'{PUBLIC}/mcp', shown[0])
        self.assertIn(PASSWORD, shown[0])

    def test_switching_off_forgets_the_chats_and_removes_the_token(self):
        self.switch_on()
        self.commands.clear()
        self.assertTrue(inbox_setup.switch_off(self.service, say=self.said.append, ask=lambda _: 'SPEGNI CHAT',
                                               run=self.wrangler, which=lambda _: 'npx', factory=self.client))
        self.assertFalse(inbox.enabled(self.service.store.base))
        self.assertEqual(json.loads(self.commands[-1][1]),
                         {'IG_ACCESS_TOKEN': 'spento', 'INBOX_PASSWORD': 'spento', 'INBOX_KEY': 'spento',
                          'INBOX_SEND': 'spento', **inbox_setup.PAGE_OFF})

    def test_switching_off_needs_the_service_to_answer(self):
        self.switch_on()
        self.online = False
        with self.assertRaisesRegex(ValueError, 'resta attivo'):
            inbox_setup.switch_off(self.service, say=self.said.append, ask=lambda _: 'SPEGNI CHAT', run=self.wrangler,
                                   which=lambda _: 'npx', factory=self.client)
        self.assertTrue(inbox.enabled(self.service.store.base))

    def test_the_backup_never_copies_the_secrets_of_the_chats(self):
        self.switch_on()
        folder = Path(self.tmp.name) / 'copia'
        folder.mkdir()
        base = self.service.store.base
        backup.write_config(base, folder=str(folder), enabled=True)
        backup.make_backup(base)
        self.assertEqual(list(folder.rglob(inbox.CONFIG_FILE)), [])


if __name__ == '__main__':
    unittest.main()
