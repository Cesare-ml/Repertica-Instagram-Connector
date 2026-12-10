"""The app's Results screen: published posts compared at the same age, what is still waiting, and never any network."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image

from repertica_instagram import analytics
from repertica_instagram.gui_bridge import Bridge
from support import make_post, ready_service

NOW = datetime.now(timezone.utc).replace(microsecond=0)


def day(offset):
    return (datetime.now() + timedelta(days=offset)).strftime('%Y-%m-%d')


def hours_between(start: str, end: str) -> float:
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() / 3600


class ResultsCase(unittest.TestCase):
    def setUp(self):
        self._data = tempfile.TemporaryDirectory()
        self._cal = tempfile.TemporaryDirectory()
        self.addCleanup(self._data.cleanup)
        self.addCleanup(self._cal.cleanup)
        self.world = {}
        self.service, _ = ready_service(self._data.name, world=self.world)
        self.bridge = Bridge(self.service)
        for number in range(1, 5):
            make_post(Path(self._cal.name), f'{number:02d}_{day(number + 3)}_post{number}',
                      caption=f'Post numero {number}\n\n#repertica')
        imported = self.service.import_calendar(Path(self._cal.name), '18:00')
        self.assertTrue(all(r['status'] == 'imported' for r in imported), imported)

    def publish(self, key, hours_ago, **tags):
        """A published post written straight into the archive (publishing itself is tested elsewhere)."""
        draft = self.service.store.plan_get(key)['draft_id']
        when = (NOW - timedelta(hours=hours_ago)).isoformat()
        with self.service.store.connect() as con:
            con.execute("UPDATE drafts SET publish_state='published',media_id=?,published_at=? WHERE id=?",
                        (f'18000000000{key}', when, draft))
        if tags:
            self.service.tag_post(draft, tags)
        return draft

    def reading(self, draft, age_hours, error=None, **metrics):
        milestone = max(m for m in analytics.MILESTONES if m <= age_hours)
        self.service.store.snapshot_add(draft, self.service.store.record(draft)['media_id'], NOW.isoformat(),
                                        milestone, age_hours, metrics, [], {}, error)

    def status_file(self, text):
        (self.service.store.base / 'insights-status.json').write_text(text, encoding='utf-8')

    def results(self, **params):
        reply = self.bridge.handle({'id': 1, 'method': 'results', 'params': params})
        self.assertTrue(reply['ok'], reply)
        return json.loads(json.dumps(reply['result']))          # whatever the app receives must be plain JSON


class TestResults(ResultsCase):
    def test_nothing_published_yet(self):
        found = self.results()
        self.assertEqual((found['published'], found['posts'], found['waiting'], found['waiting_total']), (0, [], [], 0))
        self.assertEqual((found['groups'], found['signals'], found['followers']), ({}, [], []))
        self.assertIsNone(found['sync'])
        self.assertFalse(found['provisional'])
        self.assertTrue(found['instagram_ready'])

    def test_a_fresh_post_says_when_its_first_numbers_arrive(self):
        self.publish('01', hours_ago=2)
        found = self.results()
        self.assertEqual((found['published'], found['posts']), (1, []))
        [waiting] = found['waiting']
        self.assertEqual((waiting['key'], waiting['title']), ('01', 'Post numero 1'))
        self.assertEqual(hours_between(waiting['published_at'], waiting['first_at']), 24)
        self.assertFalse(waiting['has_numbers'])
        self.assertFalse(waiting['no_data'])
        with Image.open(waiting['thumb']) as cover:
            cover.verify()

    def test_posts_are_ranked_by_what_spreads_not_by_likes(self):
        spread = self.publish('01', 200, format='meme')
        self.reading(spread, 170, reach=1000, shares=40, saved=30, comments=5, likes=10, follows=4)
        liked = self.publish('02', 200, format='tip')
        self.reading(liked, 170, reach=1000, shares=2, saved=3, comments=1, likes=400)
        middle = self.publish('03', 200, format='tip')
        self.reading(middle, 170, reach=900, shares=5, saved=6, comments=2, likes=50)
        found = self.results()
        self.assertEqual((found['milestone_hours'], found['provisional'], found['waiting_total']), (168, False, 0))
        self.assertEqual([p['key'] for p in found['posts']], ['01', '03', '02'])
        best = found['posts'][0]
        self.assertGreater(best['viral_index'], 1)
        self.assertEqual((best['reach'], best['basis'], best['format']), (1000, 'reach', 'meme'))
        self.assertEqual((best['metrics']['shares'], best['metrics']['saved'], best['metrics']['follows']), (40, 30, 4))
        self.assertEqual({g['value'] for g in found['groups']['format']}, {'meme', 'tip'})

    def test_young_posts_give_a_provisional_comparison(self):
        for key in ('01', '02', '03'):
            draft = self.publish(key, 30)
            self.reading(draft, 25, reach=100 * int(key), shares=int(key))
        found = self.results()
        self.assertEqual((found['milestone_hours'], found['provisional'], len(found['posts'])), (24, True, 3))

    def test_a_chosen_age_leaves_the_younger_posts_waiting(self):
        old = self.publish('01', 100)
        self.reading(old, 80, reach=500, shares=3)
        young = self.publish('02', 30)
        self.reading(young, 25, reach=200, shares=1)
        found = self.results(milestone=72)
        self.assertEqual([p['key'] for p in found['posts']], ['01'])
        [waiting] = found['waiting']
        self.assertEqual((waiting['key'], waiting['has_numbers'], waiting['no_data']), ('02', True, False))
        self.assertEqual(hours_between(waiting['published_at'], waiting['compare_at']), 72)

    def test_when_meta_gives_no_numbers_the_screen_can_say_why(self):
        refused = self.publish('01', 30)
        self.reading(refused, 25, error='(#10) Application does not have permission')
        self.publish('02', 3)
        self.status_file(json.dumps({'at': NOW.isoformat(), 'ok': False, 'error': '(#10) permesso mancante', 'stored': 1}))
        found = self.results()
        self.assertEqual(found['no_data_total'], 1)
        self.assertEqual([(w['key'], w['no_data']) for w in found['waiting']], [('02', False), ('01', True)])
        self.assertFalse(found['sync']['ok'])
        self.assertIn('permesso', found['sync']['error'])

    def test_followers_over_time_and_an_unreadable_status_file(self):
        self.service.store.account_snapshot_add((NOW - timedelta(days=7)).isoformat(), 100, 4)
        self.service.store.account_snapshot_add(NOW.isoformat(), 112, 5)
        self.status_file('non è json')
        found = self.results()
        self.assertEqual([f['followers'] for f in found['followers']], [100, 112])
        self.assertIsNone(found['sync'])

    def test_it_never_talks_to_instagram(self):
        draft = self.publish('01', 200)
        self.reading(draft, 170, reach=10, shares=1)
        self.results()
        self.assertEqual(self.world['calls'], [])

    def test_only_the_known_ages_are_accepted(self):
        for bad in ('ciao', 100, '168'):
            reply = self.bridge.handle({'id': 1, 'method': 'results', 'params': {'milestone': bad}})
            self.assertFalse(reply['ok'], bad)
            self.assertEqual(reply['error']['kind'], 'user')

    def test_the_apps_own_bookkeeping_is_not_a_way_to_compare_posts(self):
        for key, fmt in (('01', 'meme'), ('02', 'tip'), ('03', 'meme')):
            draft = self.publish(key, 200, format=fmt, fixed_date='1')
            self.reading(draft, 170, reach=100, shares=int(key))
        for groups in (self.results()['groups'], self.service.report()['groups']):
            self.assertIn('format', groups)
            self.assertNotIn('fixed_date', groups)


if __name__ == '__main__':
    unittest.main()
