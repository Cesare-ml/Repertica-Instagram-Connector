"""The "Nuovo post" screen, from the chosen files to a draft waiting for approval."""
import base64
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

from PIL import Image

from repertica_instagram.gui_bridge import Bridge
from support import make_video, ready_service


class NewPost(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.service, self.posted = ready_service(self.dir / 'data')
        self.bridge = Bridge(self.service)
        self.tomorrow = (datetime.now() + timedelta(days=1)).strftime('%Y-%m-%dT18:00')

    def photo(self, name='opera.png', size=(900, 1200), colour='#24483F'):
        path = self.dir / name
        Image.new('RGB', size, colour).save(path)
        return str(path)

    def frame(self, colour):
        out = BytesIO()
        Image.new('RGB', (1080, 1920), colour).save(out, 'JPEG')
        return 'data:image/jpeg;base64,' + base64.b64encode(out.getvalue()).decode()

    def test_previews_are_made_inside_the_data_folder(self):
        found = self.bridge.do_new_post_prepare([self.photo(), self.photo('due.jpg', (1600, 900))])
        self.assertEqual(found['kind'], 'photos')
        self.assertEqual([(p['width'], p['height']) for p in found['photos']], [(900, 1200), (1600, 900)])
        for item in found['photos']:
            self.assertIn(self.service.store.base, Path(item['view']).parents)
            self.assertTrue(Path(item['view']).is_file())

    def test_one_photo_with_a_date_becomes_a_post_to_approve_on_that_date(self):
        made = self.bridge.do_new_post_create([self.photo()], 'La mia opera', when=self.tomorrow)
        post = self.bridge.do_post(made['key'])
        self.assertEqual((post['kind'], post['state'], post['when']['time']), ('photo', 'to_approve', '18:00'))
        self.assertTrue(post['fixed_date'], 'the date chosen by hand is kept when approving')
        self.assertEqual(self.posted, [], 'making a post never publishes it')
        answer = self.bridge.do_approve(made['draft_id'], post['digest'], fixed_date=True)
        self.assertEqual(answer['queued'], [made['key']], answer)

    def test_without_a_date_it_waits_outside_the_calendar(self):
        made = self.bridge.do_new_post_create([self.photo()], 'Senza data')
        self.assertIsNone(made['key'])
        loose = self.bridge.do_plan()['loose']
        self.assertEqual([(item['draft_id'], item['kind']) for item in loose], [(made['draft_id'], 'photo')])

    def test_the_very_first_post_of_a_new_user_can_be_approved_without_a_date(self):
        made = self.bridge.do_new_post_create([self.photo()], 'Il primo')
        post = self.bridge.do_post(made['draft_id'])
        answer = self.bridge.do_approve(made['draft_id'], post['digest'], fixed_date=False)
        self.assertTrue(answer['queued'] or answer['messages'], 'either queued, or told why not')

    def test_a_reel_from_a_video_with_a_frame_to_recognise_it(self):
        video = str(make_video(self.dir / 'studio.mp4'))
        found = self.bridge.do_new_post_prepare([video])
        self.assertEqual((found['kind'], found['video']['seconds'], found['video']['width']), ('reel', 8.0, 1080))
        made = self.bridge.do_new_post_create([video], 'Un reel', frame=self.frame('#FF0000'))
        post = self.bridge.do_post(made['draft_id'])
        self.assertEqual(post['kind'], 'reel')
        self.assertTrue(Path(post['video']).is_file())
        manifest = self.service.store.get(made['draft_id'])['manifest']
        self.assertFalse(manifest['cover_chosen'], 'a frame for the app is not sent to Instagram')
        with Image.open(post['slides'][0]) as image:
            self.assertGreater(image.getpixel((500, 500))[0], 200)

    def test_a_chosen_cover_is_sent(self):
        video = str(make_video(self.dir / 'studio.mp4'))
        cover = self.bridge.do_new_post_cover(self.photo('copertina.png'))['data']
        made = self.bridge.do_new_post_create([video], 'Con copertina', cover=cover)
        self.assertTrue(self.service.store.get(made['draft_id'])['manifest']['cover_chosen'])

    def test_what_cannot_be_a_post_is_refused_with_a_sentence(self):
        video = str(make_video(self.dir / 'v.mp4'))
        short = str(make_video(self.dir / 'c.mp4', seconds=1))
        for paths, why in (([video, self.photo()], 'un solo video'), ([short], 'troppo corto'),
                           ([str(self.dir / 'manca.jpg')], 'Non trovo'), ([], 'Scegli almeno'),
                           ([self.photo(f'{n}.png') for n in range(21)], 'Al massimo 20')):
            with self.assertRaisesRegex(ValueError, why):
                self.bridge.do_new_post_prepare(paths)
        past = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%dT18:00')
        with self.assertRaisesRegex(ValueError, 'futuro'):
            self.bridge.do_new_post_create([self.photo()], 'x', when=past)
        with self.assertRaisesRegex(ValueError, 'caption'):
            self.bridge.do_new_post_create([self.photo()], '   ')
        self.assertEqual(list(self.service.store.drafts_dir.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
