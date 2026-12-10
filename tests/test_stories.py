"""Stories: from the chosen file to Instagram, from the computer and from the cloud."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image

import test_cloud
from repertica_instagram import media
from repertica_instagram.gui_bridge import Bridge
from repertica_instagram.meta import MetaAPI
from support import connected_settings, make_video, ready_service
from test_cloud import NODE

NOW = datetime(2099, 5, 10, 16, 0, tzinfo=timezone.utc)


class Stories(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.service, self.posted = ready_service(self.dir / 'data')
        self.bridge = Bridge(self.service)

    def photo(self, size=(1200, 1500)):
        path = self.dir / 'opera.jpg'
        Image.new('RGB', size, '#C04020').save(path)
        return path

    def publish(self, draft):
        self.service.store.approve(draft)
        self.service.store.schedule(draft, NOW.isoformat())
        return self.service.run_due(NOW)

    def test_a_photo_story_fills_the_screen_without_cutting_the_photo(self):
        made = self.bridge.do_new_post_create([str(self.photo((1600, 900)))], story=True, background='black')
        post = self.bridge.do_post(made['draft_id'])
        self.assertEqual((post['kind'], post['title'], post['caption'], post['video']), ('story', 'Storia', '', None))
        self.assertEqual(post['blockers'], [])
        with Image.open(post['slides'][0]) as image:
            self.assertEqual(image.size, (1080, 1920))
            self.assertLess(max(image.getpixel((540, 30))), 30)
            self.assertGreater(image.getpixel((5, 960))[0], 150)
        results = self.publish(made['draft_id'])
        self.assertEqual(results[0]['status'], 'published', results)
        urls, caption = self.posted[0]
        self.assertEqual((len(urls), urls[0].endswith('/story.jpg'), caption), (1, True, ''))

    def test_a_video_story_sends_the_video_and_its_bytes_are_approved(self):
        made = self.bridge.do_new_post_create([str(make_video(self.dir / 'v.mp4'))], story=True)
        draft = made['draft_id']
        self.service.approve(draft)
        video = Path(self.service.store.get(draft)['manifest']['video'])
        original = video.read_bytes()
        video.write_bytes(original + b'\0')
        with self.assertRaisesRegex(ValueError, 'non approvata'):
            self.service.store.ensure_approved(draft)
        video.write_bytes(original)
        self.publish(draft)
        self.assertTrue(self.posted[0][0][0].endswith('/video.mp4'))

    def test_a_story_has_limits_a_reel_does_not(self):
        long = str(make_video(self.dir / 'lungo.mp4', seconds=90))
        with self.assertRaisesRegex(ValueError, '60 secondi'):
            self.bridge.do_new_post_create([long], story=True)
        self.assertTrue(self.bridge.do_new_post_create([long], 'Va bene come reel'))
        with self.assertRaisesRegex(ValueError, 'una sola foto'):
            self.bridge.do_new_post_create([str(self.photo()), long], story=True)

    def test_a_story_has_no_description_to_edit(self):
        made = self.bridge.do_new_post_create([str(self.photo())], story=True)
        with self.assertRaisesRegex(ValueError, 'non hanno una descrizione'):
            self.bridge.do_set_caption(made['draft_id'], 'ciao')

    def test_stories_stay_out_of_the_statistics(self):
        made = self.bridge.do_new_post_create([str(self.photo())], story=True)
        self.publish(made['draft_id'])
        self.assertEqual(len(self.service.store.published_posts()), 1)
        self.assertEqual(self.service.measurable_posts(), [])
        self.assertEqual(self.service.sync_insights(NOW + timedelta(days=2), force=True), [])


class WhatInstagramIsAsked(unittest.TestCase):
    def test_picture_and_video(self):
        for video, field in ((False, 'image_url'), (True, 'video_url')):
            calls = []

            class Recording(MetaAPI):
                def _request(self, method, path, params=None, **_):
                    calls.append((path, dict(params or {})))
                    if path.endswith('/media_publish'):
                        return {'id': '17900000000000001'}
                    return {'id': 'c1'} if path.endswith('/media') else {'status_code': 'FINISHED'}

            with tempfile.TemporaryDirectory() as tmp:
                api = Recording(connected_settings(tmp))
                api.publish_story('https://media.example.com/a', video=video)
            self.assertEqual(calls[0][1], {'media_type': 'STORIES', field: 'https://media.example.com/a'})


class Base(test_cloud.CloudEndToEnd):
    pass


for name in [n for n in dir(test_cloud.CloudEndToEnd) if n.startswith('test_')]:
    setattr(Base, name, None)


@unittest.skipUnless(NODE, 'Node non installato')
class StoriesFromTheCloud(Base):
    def story(self):
        path = Path(self.tmp.name) / 'opera.jpg'
        Image.new('RGB', (1200, 1500), '#24483F').save(path)
        draft = self.service.create_story(path)['id']
        self.service.approve(draft)
        return draft, self.service.schedule(draft, (self.now + timedelta(minutes=30)).isoformat())['job_id']

    def test_a_story_goes_out_with_the_pc_off(self):
        draft, _ = self.story()
        self.run_pc()
        self.cloud_minute(self.now + timedelta(minutes=30))
        self.assertEqual(self._server('/_world')['published'], 1)
        created = [c['params'] for c in self._server('/_world')['calls'] if c['path'].endswith('/media')]
        self.assertEqual(created[0]['media_type'], 'STORIES')
        self.run_pc(60)
        self.assertEqual(self.service.store.record(draft)['publish_state'], 'published')

    def test_a_cloud_without_stories_is_not_sent_one(self):
        make = self.service.cloud_factory

        def factory(url, key):
            client = make(url, key)
            real = client.status
            client.status = lambda: {**real(), 'features': ['photo', 'reel']}
            return client
        self.service.cloud_factory = factory
        _, job = self.story()
        self.run_pc()
        self.assertIn('Aggiorna il cloud', self.service.push_queue())
        self.cloud_minute(self.now + timedelta(minutes=30))
        self.assertEqual(self._server('/_world')['published'], 0)
        self.assertEqual(self.status(job), 'scheduled')


if __name__ == '__main__':
    unittest.main()
