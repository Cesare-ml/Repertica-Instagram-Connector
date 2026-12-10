"""Deleting a post that has not gone out."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import test_cloud
from repertica_instagram.gui_bridge import Bridge
from support import make_post, ready_service
from test_cloud import NODE

NOW = datetime(2099, 5, 10, 16, 0, tzinfo=timezone.utc)


class Delete(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.service, self.posted = ready_service(self.dir / 'data')
        self.bridge = Bridge(self.service, now=lambda: NOW)

    def calendar(self):
        root = self.dir / 'cal'
        make_post(root, '01_2099-05-20_uno')
        make_post(root, '02_2099-05-21_due')
        self.service.import_calendar(root, '18:00')
        return root

    def listed(self):
        plan = self.bridge.do_plan()
        return [item['key'] for item in plan['entries']] + [item['draft_id'] for item in plan['loose']]

    def test_a_deleted_post_disappears_and_importing_again_does_not_bring_it_back(self):
        root = self.calendar()
        draft = self.bridge.do_post('01')['draft_id']
        self.assertTrue(self.bridge.do_post('01')['can_delete'])
        self.bridge.do_delete_post(draft)
        self.assertEqual(self.listed(), ['02'])
        results = {r['key']: r['status'] for r in self.service.import_calendar(root, '18:00')}
        self.assertEqual(results, {'01': 'unchanged', '02': 'unchanged'})
        self.assertEqual(self.listed(), ['02'])
        # even if the folder is changed afterwards
        (root / '01_2099-05-20_uno' / 'caption.txt').write_text('Cambiata #a', encoding='utf-8')
        results = {r['key']: r['status'] for r in self.service.import_calendar(root, '18:00')}
        self.assertEqual(results['01'], 'locked')
        self.assertEqual(self.listed(), ['02'])

    def test_a_queued_post_leaves_the_queue_and_never_goes_out(self):
        self.calendar()
        draft = self.bridge.do_post('01')['draft_id']
        self.service.store.approve(draft)
        self.service.store.schedule(draft, NOW.isoformat())
        self.bridge.do_delete_post(draft)
        self.assertEqual(self.service.run_due(NOW + timedelta(minutes=1)), [])
        self.assertEqual(self.posted, [])
        self.assertEqual(self.bridge.do_queue()['jobs'][0]['status'], 'cancelled')

    def test_what_is_already_out_cannot_be_deleted(self):
        self.calendar()
        draft = self.bridge.do_post('01')['draft_id']
        self.service.store.approve(draft)
        self.service.store.schedule(draft, NOW.isoformat())
        self.service.run_due(NOW)
        self.assertFalse(self.bridge.do_post(draft)['can_delete'])
        with self.assertRaisesRegex(ValueError, 'non sono ancora usciti'):
            self.bridge.do_delete_post(draft)

    def test_a_deleted_post_cannot_be_approved_or_queued(self):
        self.calendar()
        draft = self.bridge.do_post('01')['draft_id']
        self.bridge.do_delete_post(draft)
        with self.assertRaises(ValueError):
            self.service.store.approve(draft)
        with self.assertRaises(ValueError):
            self.bridge.do_delete_post(draft)


class WithTheCloud(test_cloud.CloudEndToEnd):
    pass


for name in [n for n in dir(test_cloud.CloudEndToEnd) if n.startswith('test_')]:
    setattr(WithTheCloud, name, None)


@unittest.skipUnless(NODE, 'Node non installato')
class DeletingWithTheCloudOn(WithTheCloud):
    def test_the_cloud_drops_its_copy_too(self):
        draft, _ = self.queue(30)
        self.run_pc()
        self.service.delete_post(draft)
        self.cloud_minute(self.now + timedelta(minutes=31))
        self.assertEqual(self._server('/_world')['published'], 0)

    def test_without_internet_nothing_is_deleted(self):
        draft, job = self.queue(30)
        self.run_pc()
        self.online = False
        with self.assertRaisesRegex(ValueError, 'resta programmato'):
            self.service.delete_post(draft)
        self.assertEqual(self.status(job), 'scheduled')
        self.assertEqual(self.service.store.record(draft)['publish_state'], 'draft')


if __name__ == '__main__':
    unittest.main()
