"""Photos and reels published by the cloud, and what happens with a cloud that is not updated yet."""
import unittest
from datetime import timedelta
from pathlib import Path

from PIL import Image

import test_cloud
from support import make_video
from test_cloud import NODE


class Base(test_cloud.CloudEndToEnd):
    def scheduled(self, draft, minutes=30):
        self.service.approve(draft)
        return self.service.schedule(draft, (self.now + timedelta(minutes=minutes)).isoformat())['job_id']

    def photo(self):
        path = Path(self.tmp.name) / 'opera.png'
        Image.new('RGB', (1200, 1500), '#24483F').save(path)
        draft = self.service.create_post([path], 'Una sola opera')['id']
        return draft, self.scheduled(draft)

    def reel(self):
        draft = self.service.create_reel(make_video(Path(self.tmp.name) / 'v.mp4'), 'Un reel')['id']
        return draft, self.scheduled(draft)

    def created(self):
        return [c['params'] for c in self._server('/_world')['calls'] if c['path'].endswith('/media')]

    def old_cloud(self):
        """A cloud activated before this version: it does not say what it can publish."""
        make = self.service.cloud_factory

        def factory(url, key):
            client = make(url, key)
            real = client.status

            def status():
                answer = real()
                answer.pop('features', None)
                return answer
            client.status = status
            return client
        self.service.cloud_factory = factory


for name in [n for n in dir(test_cloud.CloudEndToEnd) if n.startswith('test_')]:
    setattr(Base, name, None)


@unittest.skipUnless(NODE, 'Node non installato')
class PhotosAndReelsFromTheCloud(Base):
    def test_a_photo_goes_out_with_the_pc_off(self):
        draft, _ = self.photo()
        self.run_pc()
        self.cloud_minute(self.now + timedelta(minutes=30))
        self.assertEqual(self._server('/_world')['published'], 1)
        self.assertEqual(self.created()[0]['caption'], 'Una sola opera')
        self.run_pc(60)
        self.assertEqual(self.service.store.record(draft)['publish_state'], 'published')

    def test_a_reel_goes_out_with_the_pc_off(self):
        draft, _ = self.reel()
        self.run_pc()
        self.cloud_minute(self.now + timedelta(minutes=30))
        self.assertEqual(self._server('/_world')['published'], 1)
        self.assertEqual(self.created()[0]['media_type'], 'REELS')
        self.assertTrue(self.created()[0]['video_url'].endswith('/video.mp4'))

    def test_an_old_cloud_is_not_sent_what_it_cannot_publish_and_the_rest_still_goes(self):
        self.old_cloud()
        _, carousel = self.queue(30)
        _, photo = self.photo()
        self.run_pc()
        from repertica_instagram import cloud
        state = cloud.read_state(self.service.store.base)
        self.assertIn(carousel, state['sent'])
        self.assertNotIn(photo, state['sent'])
        self.assertIn('Aggiorna il cloud', state['problem'])
        self.assertIn('Aggiorna il cloud', self.service.push_queue())
        self.assertEqual(self.status(photo), 'scheduled')
        self.cloud_minute(self.now + timedelta(minutes=30))
        self.assertEqual(self._server('/_world')['published'], 1, 'only the carousel')

    def test_if_the_cloud_is_never_updated_the_post_is_marked_missed_not_lost_in_silence(self):
        self.old_cloud()
        _, photo = self.photo()
        self.run_pc()
        results = self.run_pc(30 + 121)
        self.assertEqual([r['status'] for r in results], ['missed'])
        self.assertEqual(self.status(photo), 'missed')
        self.assertEqual(self.posted_by_pc, [], 'with the cloud on, the PC never publishes')


if __name__ == '__main__':
    unittest.main()
