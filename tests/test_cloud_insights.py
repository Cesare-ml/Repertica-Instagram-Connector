"""The cloud reads the numbers of the posts while the PC is off; the PC collects them later."""
import unittest
from datetime import timedelta

import test_cloud
from test_cloud import NODE
from repertica_instagram import cloud


class Base(test_cloud.CloudEndToEnd):
    def publish_from_the_cloud(self):
        draft, _ = self.queue(2)
        self.run_pc()
        self.cloud_minute(self.now + timedelta(minutes=2))
        return draft

    def milestones(self, draft):
        return [s['milestone'] for s in self.service.store.snapshots(draft)]

    def reading_calls(self):
        return [c for c in self._server('/_world')['calls'] if c['path'].endswith('/insights')]


for name in [n for n in dir(test_cloud.CloudEndToEnd) if n.startswith('test_')]:
    setattr(Base, name, None)


@unittest.skipUnless(NODE, 'Node non installato')
class NumbersFromTheCloud(Base):
    def test_readings_taken_with_the_pc_off_arrive_later(self):
        draft = self.publish_from_the_cloud()
        for hours in (25, 73, 169):                      # the PC stays off for a week
            for minute in range(3):
                self.cloud_minute(self.now + timedelta(hours=hours, minutes=minute))
        self.run_pc(8 * 24 * 60)
        self.assertEqual(self.milestones(draft), [24, 72, 168])
        reading = self.service.store.snapshots(draft)[0]
        self.assertEqual(reading['metrics']['reach'], 100)
        self.assertEqual(reading['fields'], {'like_count': 7, 'comments_count': 2})
        self.assertEqual(self.service.store.account_snapshots()[-1]['followers'], 112)

    def test_each_age_is_read_only_once(self):
        draft = self.publish_from_the_cloud()
        for minute in range(10):
            self.cloud_minute(self.now + timedelta(hours=25, minutes=minute))
        self.assertEqual(len(self.reading_calls()), 1)
        self.run_pc(26 * 60)
        self.run_pc(27 * 60)
        self.assertEqual(self.milestones(draft), [24])

    def test_a_post_the_pc_had_published_before_the_cloud_is_read_too(self):
        draft, job = self.queue(600)
        published = (self.now - timedelta(hours=30)).isoformat()
        self.service.store.published_elsewhere(job, draft, '17900000000000001', published)
        self.run_pc()
        self.cloud_minute(self.now + timedelta(minutes=1))
        self.run_pc(5)
        self.assertEqual(self.milestones(draft), [24])

    def test_a_reading_the_pc_already_has_is_not_taken_again(self):
        draft, job = self.queue(600)
        published = (self.now - timedelta(hours=30)).isoformat()
        self.service.store.published_elsewhere(job, draft, '17900000000000001', published)
        self.service.store.snapshot_add(draft, '17900000000000001', self.now.isoformat(), 24, 25.0, {'reach': 9}, [], {}, None)
        self.run_pc()
        self.cloud_minute(self.now + timedelta(minutes=1))
        self.assertEqual(self.reading_calls(), [])

    def test_with_a_cloud_not_yet_updated_the_pc_keeps_reading_itself(self):
        called = []
        self.service._sync_insights_quietly = called.append

        def old_cloud(body):
            raise cloud.CloudError('Il cloud ha risposto HTTP 404: non trovato', 404)

        make = self.service.cloud_factory

        def factory(url, key):
            client = make(url, key)
            client.insights = old_cloud
            return client

        self.service.cloud_factory = factory
        self.run_pc()
        self.assertEqual(len(called), 1)


if __name__ == '__main__':
    unittest.main()
