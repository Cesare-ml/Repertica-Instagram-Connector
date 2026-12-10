"""The app's "Pubblica subito": queued for this very moment, published by the usual runner, never twice."""
import unittest
from datetime import timedelta
from pathlib import Path

import test_cloud
from test_cloud import NODE
from support import make_post
from repertica_instagram import cloud
from repertica_instagram.gui_bridge import Bridge


class Base(test_cloud.CloudEndToEnd):
    def setUp(self):
        super().setUp()
        self.bridge = Bridge(self.service, now=lambda: self.now)

    def draft(self):
        self.posts += 1
        folder = make_post(Path(self.tmp.name) / 'in', f'subito{self.posts}', caption=f'Subito {self.posts} #arte')
        draft = self.service.import_folder(folder)['id']
        return draft, self.bridge.do_post(draft)


for name in [n for n in dir(test_cloud.CloudEndToEnd) if n.startswith('test_')]:
    setattr(Base, name, None)


@unittest.skipUnless(NODE, 'Node non installato')
class PublishNowWithTheCloud(Base):
    def test_it_goes_out_at_the_next_minute_of_the_cloud_and_only_once(self):
        draft, post = self.draft()
        self.assertTrue(post['can_publish_now'])
        answer = self.bridge.do_publish_now(draft, post['digest'])
        self.assertTrue(answer['sent'])
        queued = self.bridge.do_post(draft)
        self.assertEqual(queued['state'], 'scheduled')
        self.assertFalse(queued['can_publish_now'], 'it is already going out')
        for minute in (1, 2, 8):
            self.cloud_minute(self.now + timedelta(minutes=minute))
        self.assertEqual(self._server('/_world')['published'], 1)
        self.run_pc(10)
        after = self.bridge.do_post(draft)
        self.assertEqual(after['state'], 'published')
        self.assertFalse(after['can_publish_now'])
        with self.assertRaisesRegex(ValueError, 'già uscito'):
            self.bridge.do_publish_now(draft, after['digest'])

    def test_a_post_already_queued_for_later_goes_out_now_instead(self):
        draft, job = self.queue(600)
        self.run_pc()
        self.bridge.do_publish_now(draft, self.bridge.do_post(draft)['digest'])
        self.cloud_minute(self.now + timedelta(minutes=1))
        self.cloud_minute(self.now + timedelta(minutes=601))
        self.assertEqual(self._server('/_world')['published'], 1)
        self.assertEqual(self.status(job), 'cancelled')

    def test_content_the_owner_did_not_see_is_not_published(self):
        draft, post = self.draft()
        self.service.set_caption(draft, 'Un altro testo')
        with self.assertRaisesRegex(ValueError, 'cambiato'):
            self.bridge.do_publish_now(draft, post['digest'])
        self.cloud_minute(self.now + timedelta(minutes=1))
        self.assertEqual(self._server('/_world')['published'], 0)

    def test_without_internet_it_says_so_and_stays_in_the_queue(self):
        draft, post = self.draft()
        self.online = False
        answer = self.bridge.do_publish_now(draft, post['digest'])
        self.assertFalse(answer['sent'])
        self.assertIn('Annulla', answer['message'])
        self.assertEqual(self.bridge.do_post(draft)['state'], 'scheduled')

    def test_without_the_cloud_the_windows_task_publishes_it(self):
        cloud.config_path(self.service.store.base).unlink()
        draft, post = self.draft()
        self.assertFalse(self.bridge.do_hello()['cloud'])
        self.bridge.do_publish_now(draft, post['digest'])
        self.assertEqual(self.posted_by_pc, [], 'the app itself never publishes')
        self.run_pc(3)
        self.assertEqual(len(self.posted_by_pc), 1)


@unittest.skipUnless(NODE, 'Node non installato')
class ThePcCanBeSwitchedOffAtOnce(Base):
    """No waiting for the five-minute task: what the app reports as queued is already in the cloud."""

    def approve(self, draft, post, fixed=False):
        return self.bridge.do_approve(draft, post['digest'], fixed_date=fixed)

    def test_an_approved_post_is_in_the_cloud_before_the_app_answers(self):
        self.queue(600)                       # the calendar needs a time slot to hand out
        draft, post = self.draft()
        self.bridge.do_plan_add(draft, (self.now + timedelta(minutes=60)).isoformat())
        answer = self.approve(draft, self.bridge.do_post(draft), fixed=True)
        self.assertEqual(len(answer['queued']), 1, answer)
        # The PC is switched off right now: run_due never runs.
        self.cloud_minute(self.now + timedelta(minutes=61))
        self.assertEqual(self._server('/_world')['published'], 1)

    def test_a_new_date_reaches_the_cloud_at_once(self):
        draft, post = self.draft()
        self.bridge.do_plan_add(draft, (self.now + timedelta(minutes=600)).isoformat())
        key = self.approve(draft, self.bridge.do_post(draft), fixed=True)['key']
        moved = self.bridge.do_plan_set(key, (self.now + timedelta(minutes=30)).isoformat())
        self.assertEqual(moved['queue']['problems'], [])
        self.cloud_minute(self.now + timedelta(minutes=31))
        self.assertEqual(self._server('/_world')['published'], 1)

    def test_without_internet_the_app_says_the_cloud_does_not_have_it_yet(self):
        draft, post = self.draft()
        self.bridge.do_plan_add(draft, (self.now + timedelta(minutes=60)).isoformat())
        self.online = False
        answer = self.approve(draft, self.bridge.do_post(draft), fixed=True)
        self.assertEqual(answer['queued'], [])
        self.assertIn('non è ancora nel cloud', ' '.join(answer['messages']))
        self.assertEqual(self.bridge.do_post(draft)['state'], 'scheduled')


if __name__ == '__main__':
    unittest.main()
