"""Single photos and reels: what goes into a draft, and what Instagram is asked."""
import hashlib
import json
import struct
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image

from repertica_instagram import media
from repertica_instagram.meta import MetaAPI, MetaError, MetaPrePublishError
from repertica_instagram.r2 import R2Uploader
from support import connected_settings, make_video, ready_service

NOW = datetime(2099, 5, 10, 16, 0, tzinfo=timezone.utc)


def photo(folder, name, size, colour='#A85E49'):
    path = Path(folder) / name
    Image.new('RGB', size, colour).save(path)
    return path


def publish_due(service, draft):
    service.store.approve(draft)
    service.store.schedule(draft, NOW.isoformat())
    return service.run_due(NOW)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.service, self.posted = ready_service(self.dir / 'data')


class Photos(Base):
    def test_one_photo_is_a_photo_post_and_goes_out_alone(self):
        draft = self.service.create_post([photo(self.dir, 'opera.png', (1600, 2000))], 'La mia opera')['id']
        manifest = self.service.store.get(draft)['manifest']
        self.assertEqual(media.kind_of(manifest), 'photo')
        self.assertEqual(self.service.approval_blockers(draft), [])
        results = publish_due(self.service, draft)
        self.assertEqual(results[0]['status'], 'published', results)
        urls, caption = self.posted[0]
        self.assertEqual((len(urls), caption), (1, 'La mia opera'))

    def test_photos_of_different_shapes_are_placed_whole_on_one_size(self):
        tall = photo(self.dir, 'alta.jpg', (800, 1000), '#102030')
        wide = photo(self.dir, 'larga.jpg', (2000, 1000), '#C04020')
        draft = self.service.create_post([tall, wide], 'Due opere', background='white')['id']
        images = self.service.store.get(draft)['manifest']['images']
        sizes = []
        for path in images:
            with Image.open(path) as image:
                sizes.append(image.size)
        self.assertEqual(set(sizes), {(1080, 1350)})
        with Image.open(images[1]) as image:
            # the wide photo keeps all its width: white above and below, its colour in the middle
            self.assertGreater(min(image.getpixel((540, 20))), 240)
            red, green, blue = image.getpixel((540, 675))
            self.assertGreater(red, 150)
            self.assertLess(blue, 80)
            self.assertGreater(image.getpixel((3, 675))[0], 150, 'edge to edge: nothing cut, nothing shrunk')

    def test_the_shape_stays_inside_what_instagram_accepts(self):
        for first in ((4000, 400), (400, 4000), (1000, 1000), (1910, 1000), (4, 5)):
            width, height = media.post_size(first)
            self.assertEqual(width, 1080)
            self.assertTrue(0.8 <= width / height <= 1.91, (first, width, height))

    def test_files_that_cannot_be_posted_say_why(self):
        tiny = photo(self.dir, 'francobollo.png', (100, 100))
        text = self.dir / 'note.txt'
        text.write_text('ciao')
        broken = self.dir / 'rotta.jpg'
        broken.write_bytes(b'not a picture')
        for file, why in ((tiny, 'troppo piccola'), (text, 'JPG, PNG'), (broken, 'non riesco ad aprire')):
            with self.assertRaisesRegex(ValueError, why):
                self.service.create_post([file], 'x')
        self.assertEqual(list(self.service.store.drafts_dir.iterdir()), [], 'nothing left behind')

    def test_carousel_approvals_given_before_stay_valid(self):
        """The digest of a carousel is computed exactly as before reels existed."""
        files = [photo(self.dir, f'{n}.jpg', (1080, 1350)) for n in (1, 2)]
        draft = self.service.create_post(files, 'Carosello')['id']
        manifest = self.service.store.get(draft)['manifest']
        expected = hashlib.sha256(json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode('utf-8'))
        for file in [*manifest['images'], manifest['preview']]:
            expected.update(Path(file).read_bytes())
        self.assertEqual(self.service.store.content_digest(draft), expected.hexdigest())


class Reels(Base):
    def reel(self, **changes):
        cover = changes.pop('cover', None)
        video = make_video(self.dir / 'studio.mp4', **changes)
        return self.service.create_reel(video, 'Nello studio\n\n#arte', cover=cover)['id']

    def test_a_reel_is_published_as_a_video(self):
        draft = self.reel()
        manifest = self.service.store.get(draft)['manifest']
        self.assertEqual((media.kind_of(manifest), manifest['cover_chosen'], manifest['seconds']), ('reel', False, 8.0))
        results = publish_due(self.service, draft)
        self.assertEqual(results[0]['status'], 'published', results)
        urls, _ = self.posted[0]
        self.assertEqual(len(urls), 1)
        self.assertTrue(urls[0].endswith('/video.mp4'))

    def test_a_chosen_cover_goes_with_the_video(self):
        picture = photo(self.dir, 'copertina.png', (1080, 1920))
        draft = self.reel(cover=picture.read_bytes())
        publish_due(self.service, draft)
        urls, _ = self.posted[0]
        self.assertEqual([url.rsplit('/', 1)[1] for url in urls], ['video.mp4', 'cover.jpg'])

    def test_changing_the_video_withdraws_the_approval(self):
        draft = self.reel()
        self.service.approve(draft)
        video = Path(self.service.store.get(draft)['manifest']['video'])
        data = bytearray(video.read_bytes())
        data[-1] ^= 1
        video.write_bytes(bytes(data) + b'\0')
        with self.assertRaisesRegex(ValueError, 'non approvata'):
            self.service.store.ensure_approved(draft)

    def test_a_missing_video_blocks_the_post(self):
        draft = self.reel()
        Path(self.service.store.get(draft)['manifest']['video']).unlink()
        self.assertIn('file della bozza mancanti', self.service.approval_blockers(draft))

    def test_videos_instagram_would_refuse_are_refused_at_once(self):
        for changes, why in (({'seconds': 2}, 'troppo corto'), ({'seconds': 1000}, 'troppo lungo'),
                             ({'width': 3840, 'height': 2160}, '1080p')):
            with self.assertRaisesRegex(ValueError, why):
                self.reel(**changes)
        broken = self.dir / 'rotto.mp4'
        broken.write_bytes(b'\0\0\0\x10ftypisom0000garbage')
        with self.assertRaisesRegex(ValueError, 'rovinato'):
            self.service.create_reel(broken, 'x')
        with self.assertRaisesRegex(ValueError, 'MP4 o MOV'):
            self.service.create_reel(photo(self.dir, 'x.png', (400, 500)), 'x')

    def test_a_phone_video_turned_upright_is_measured_as_seen(self):
        info = media.probe_video(make_video(self.dir / 'v.mov', width=1920, height=1080, turned=True))
        self.assertEqual((info['width'], info['height']), (1080, 1920))
        self.assertIsNone(media.video_problem(info))

    def test_the_index_moves_to_the_front_and_still_points_at_the_same_data(self):
        source = make_video(self.dir / 'phone.mp4')
        target = self.dir / 'ready.mp4'
        media.copy_with_index_first(source, target)
        data = target.read_bytes()
        self.assertLess(data.index(b'moov'), data.index(b'mdat'))
        self.assertEqual(len(data), source.stat().st_size)
        at = data.index(b'stco')
        offset = struct.unpack('>I', data[at + 12:at + 16])[0]
        self.assertEqual(data[offset:offset + 8], bytes(range(8)))
        self.assertEqual(media.probe_video(target)['seconds'], 8.0)
        # already in front: copied as it is
        media.copy_with_index_first(target, self.dir / 'again.mp4')
        self.assertEqual((self.dir / 'again.mp4').read_bytes(), data)


class WhatInstagramIsAsked(unittest.TestCase):
    def api(self, status='FINISHED'):
        calls = []
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        class Recording(MetaAPI):
            def _request(self, method, path, params=None, **_):
                calls.append((method, path, dict(params or {})))
                if path.endswith('/media_publish'):
                    return {'id': '17900000000000001'}
                if path.endswith('/media'):
                    return {'id': 'container-1'}
                return {'status_code': status}

        api = Recording(connected_settings(tmp.name))
        api._sleep = lambda seconds: None
        return api, calls

    def test_a_single_photo(self):
        api, calls = self.api()
        self.assertEqual(api.publish_photo('https://media.example.com/a.jpg', 'Ciao'), '17900000000000001')
        self.assertEqual(calls[0][2], {'image_url': 'https://media.example.com/a.jpg', 'caption': 'Ciao'})

    def test_a_reel_with_its_cover(self):
        api, calls = self.api()
        api.publish_reel('https://media.example.com/v.mp4', 'Ciao', cover_url='https://media.example.com/c.jpg')
        self.assertEqual(calls[0][2], {'media_type': 'REELS', 'video_url': 'https://media.example.com/v.mp4', 'caption': 'Ciao',
                                       'share_to_feed': 'true', 'cover_url': 'https://media.example.com/c.jpg'})
        self.assertTrue(calls[-1][1].endswith('/media_publish'))

    def test_a_reel_that_is_never_ready_publishes_nothing_and_can_be_retried(self):
        api, calls = self.api(status='IN_PROGRESS')
        with self.assertRaises(MetaPrePublishError):
            api.publish_reel('https://media.example.com/v.mp4', 'Ciao')
        self.assertFalse(any(path.endswith('/media_publish') for _, path, _ in calls))


class VideoUpload(unittest.TestCase):
    def test_the_video_is_signed_and_sent_from_the_disk(self):
        seen = {}

        class Answer:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

        def opener(request, timeout=None):
            seen.update(headers={k.lower(): v for k, v in request.header_items()}, body=request.data.read(),
                        url=request.full_url)
            return Answer()

        with tempfile.TemporaryDirectory() as tmp:
            video = make_video(Path(tmp) / 'v.mp4')
            url = R2Uploader(connected_settings(tmp), opener=opener).upload_video(video, 'instagram/drafts/x/video.mp4')
            self.assertEqual(seen['body'], video.read_bytes())
            self.assertEqual(seen['headers']['content-type'], 'video/mp4')
            self.assertEqual(seen['headers']['content-length'], str(video.stat().st_size))
            self.assertEqual(seen['headers']['x-amz-content-sha256'], hashlib.sha256(video.read_bytes()).hexdigest())
        self.assertEqual(url, 'https://media.example.com/instagram/drafts/x/video.mp4')


if __name__ == '__main__':
    unittest.main()
