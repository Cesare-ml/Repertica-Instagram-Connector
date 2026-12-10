"""Comment automations in the cloud, end to end: the app's own calls, the real Worker code, a fake Instagram.

Also checks that the cloud reads and writes comments exactly like the PC (same rules in two languages).
"""
import json
import subprocess
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import test_cloud
from test_cloud import NODE
from repertica_instagram.automations import match_comment, render_dm, render_reply, user_key
from repertica_instagram.gui_bridge import Bridge

RULES = Path(__file__).resolve().parents[1] / 'cloud' / 'src' / 'rules.js'


class Helpers(test_cloud.CloudEndToEnd):
    def setUp(self):
        super().setUp()
        # The fake Instagram of the Worker is account 1789 @repertica_demo.
        self.bridge = Bridge(self.service, now=lambda: self.now)
        self.comments = 0

    def activate(self, **changes):
        data = {'name': 'Catalogo', 'media_id': '17900000000000555', 'keywords': ['catalogo'], 'dm_text': 'Ciao {{username}}! (risposta automatica)',
                'reply_enabled': True, 'reply_variants': ['Ti ho scritto in privato'], **changes}
        item = self.bridge.do_automation_save(data)['item']
        self.bridge.do_automation_activate(item['id'], item['phrase'], item['digest'])
        return item['id']

    def comment(self, who='anna', text='Catalogo!', minutes=1):
        self.comments += 1
        stamp = (self.now + timedelta(minutes=minutes)).strftime('%Y-%m-%dT%H:%M:%S+0000')
        self._server('/_comment', {'id': str(17800000000007000 + self.comments), 'text': text, 'timestamp': stamp,
                                   'username': who, 'from': {'id': f'id-{who}', 'username': who}})

    def world(self):
        return self._server('/_world')

    def events(self, automation_id):
        return self.bridge.do_automation(automation_id)['events']


# Only the tests below run here, not the ones inherited from the posts.
for name in [n for n in dir(test_cloud.CloudEndToEnd) if n.startswith('test_')]:
    setattr(Helpers, name, None)


@unittest.skipUnless(NODE, 'Node non installato')
class CloudAutomations(Helpers):
    def test_a_comment_is_answered_with_the_pc_off_and_the_history_comes_back(self):
        automation = self.activate()
        self.comment()
        self.comment(who='bruno', text='bello')
        self.cloud_minute(self.now + timedelta(minutes=2))
        world = self.world()
        self.assertEqual([d['text'] for d in world['dms']], ['Ciao anna! (risposta automatica)'])
        self.assertEqual([r['text'] for r in world['replies']], ['Ti ho scritto in privato'])
        self.run_pc(60)
        events = self.events(automation)
        self.assertEqual([(e['username'], e['dm_state'], e['reply_state']) for e in events], [('anna', 'sent', 'sent')])
        self.assertTrue(any('prima risposta' in body for _, body in self.toasts))

    def test_nobody_is_answered_twice(self):
        self.activate()
        self.comment()
        for minute in (2, 5, 8):
            self.cloud_minute(self.now + timedelta(minutes=minute))
        self.comment(who='anna', text='catalogo ancora', minutes=9)
        self.cloud_minute(self.now + timedelta(minutes=11))
        self.assertEqual(len(self.world()['dms']), 1)

    def test_a_pause_pressed_in_the_app_reaches_the_cloud_at_once(self):
        automation = self.activate()
        self.bridge.do_automation_pause(automation)
        self.comment()
        self.cloud_minute(self.now + timedelta(minutes=2))
        self.assertEqual(self.world()['dms'], [])

    def test_the_general_pause_too(self):
        self.activate()
        self.bridge.do_automation_engine(paused=True)
        self.comment()
        self.cloud_minute(self.now + timedelta(minutes=2))
        self.assertEqual(self.world()['dms'], [])

    def test_editing_an_automation_switches_it_off_in_the_cloud(self):
        automation = self.activate()
        self.bridge.do_automation_save({'name': 'Catalogo', 'media_id': '17900000000000555', 'keywords': ['catalogo'],
                                        'dm_text': 'Testo mai confermato'}, automation)
        self.comment()
        self.cloud_minute(self.now + timedelta(minutes=2))
        self.assertEqual(self.world()['dms'], [])

    def test_without_internet_a_pause_says_the_cloud_has_not_heard_it(self):
        automation = self.activate()
        self.online = False
        with self.assertRaisesRegex(ValueError, 'il cloud non l.ha ancora ricevuto'):
            self.bridge.do_automation_pause(automation)

    def test_an_uncertain_message_is_not_repeated_until_the_owner_asks(self):
        automation = self.activate(reply_enabled=False)
        self.comment()
        self._server('/_fail', {'dm': 'network'})
        self.cloud_minute(self.now + timedelta(minutes=2))
        self._server('/_fail', {})
        self.cloud_minute(self.now + timedelta(minutes=30))
        self.assertEqual(self.world()['dms'], [])
        self.run_pc(31)
        event = self.events(automation)[0]
        self.assertEqual(event['state'], 'uncertain')
        self.bridge.do_automation_event(event['id'], 'retry')
        self.cloud_minute(self.now + timedelta(minutes=33))
        self.assertEqual(len(self.world()['dms']), 1)
        self.run_pc(35)
        self.assertEqual(self.events(automation)[0]['state'], 'done')

    def test_the_hourly_limit_holds(self):
        self.activate(reply_enabled=False)
        self.bridge.do_automation_engine(max_per_hour=2)
        for who in ('a', 'b', 'c', 'd'):
            self.comment(who=who)
        for minute in (2, 3, 4, 5):
            self.cloud_minute(self.now + timedelta(minutes=minute))
        self.assertEqual(len(self.world()['dms']), 2)

    def test_meta_asking_to_slow_down_stops_the_sending(self):
        self.activate(reply_enabled=False)
        self.comment(who='a')
        self.comment(who='b')
        self._server('/_fail', {'dm': 'rate'})
        self.cloud_minute(self.now + timedelta(minutes=2))
        self._server('/_fail', {})
        self.cloud_minute(self.now + timedelta(minutes=10))
        self.assertEqual(self.world()['dms'], [])
        self.cloud_minute(self.now + timedelta(minutes=20))
        self.assertEqual(len(self.world()['dms']), 2)

    def test_people_already_answered_by_the_pc_are_not_answered_again_by_the_cloud(self):
        item = self.bridge.do_automation_save({'name': 'Catalogo', 'media_id': '17900000000000555', 'keywords': ['catalogo'],
                                               'dm_text': 'Ciao'})['item']
        stored = self.service.automations.get(item['id'])
        self.service.automations.activate(item['id'], item['digest'], self.now.isoformat())
        key = user_key({'user_id': 'id-anna'})
        self.service.automations.record_comment(stored, {'id': '17800000000006999', 'text': 'catalogo', 'username': 'anna'},
                                                state='done', claim=f'u:{key}', user_key=key, now_iso=self.now.isoformat())
        self.run_pc()
        self.comment()
        self.cloud_minute(self.now + timedelta(minutes=2))
        self.assertEqual(self.world()['dms'], [])


@unittest.skipUnless(NODE, 'Node non installato')
class SameRulesOnBothSides(unittest.TestCase):
    def test_matching_and_messages_agree(self):
        keywords = ['Catalogo', "l'asta", 'prezzo opera', 'sì']
        comments = ['catalogo', 'CATALOGOOOO!!!', 'vorrei il catàlogo', 'cataloghi', "quando è l’asta?", 'prezzo dell opera',
                    'il prezzo opera?', 'Siiiii', 'palla', '', '🔥 catalogo 🔥', 'ﬁne catalogo']
        modes = ['ANY_TERM', 'ALL_TERMS', 'EXACT_COMMENT', 'CONTAINS_TEXT']
        definition = {'dm_text': 'Ciao {{username}}, hai scritto «{{commento}}» il {{data}} alle {{ora}}: {{link}} {{titolo}}',
                      'destination_url': 'https://repertica.com/asta', 'destination_title': 'Asta {d\'autunno}'}
        people = [{'username': 'anna.rossi', 'text': 'catalogo {{link}}   per   favore'}, {'username': None, 'text': 'x'},
                  {'username': 'b', 'text': 'lungo ' * 200}, {'username': 'c', 'text': 'è' * 900, 'user_id': '42'}]
        now = datetime(2026, 12, 31, 23, 30, tzinfo=timezone.utc)
        local = now.astimezone(ZoneInfo('Europe/Rome'))
        cases = {'comments': comments, 'keywords': keywords, 'modes': modes, 'definition': definition, 'people': people,
                 'now': int(now.timestamp())}
        script = (
            f'import * as r from {json.dumps(RULES.as_uri())};'
            'let input="";process.stdin.setEncoding("utf8");for await (const c of process.stdin) input+=c;'
            'const d=JSON.parse(input);'
            'const matches=d.modes.flatMap(m=>d.comments.map(c=>{const v=r.matchComment(c,d.keywords,m);return [v.matched,v.keyword];}));'
            'const dms=d.people.map(p=>r.renderDm(d.definition,p,d.now,"Europe/Rome").text??null);'
            'const replies=d.people.map(p=>r.renderReply(d.definition,"Grazie {{username}}, {{data}}",p,d.now,"Europe/Rome"));'
            'const keys=await Promise.all(d.people.map(p=>r.userKey(p)));'
            'process.stdout.write(JSON.stringify({matches,dms,replies,keys}));'
        )
        run = subprocess.run([NODE, '--input-type=module', '-e', script], input=json.dumps(cases), capture_output=True,
                             text=True, encoding='utf-8', timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        cloud_side = json.loads(run.stdout)

        expected = []
        for mode in modes:
            for comment in comments:
                verdict = match_comment(comment, keywords, mode)
                expected.append([verdict['matched'], verdict['keyword']])
        self.assertEqual(cloud_side['matches'], expected)
        self.assertEqual(cloud_side['dms'], [render_dm(definition, p, local).get('text') for p in people])
        self.assertEqual(cloud_side['replies'], [render_reply(definition, 'Grazie {{username}}, {{data}}', p, local) for p in people])
        self.assertEqual(cloud_side['keys'], [user_key(p) for p in people])


if __name__ == '__main__':
    unittest.main()
