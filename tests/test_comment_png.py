"""The "PNG commenti" screen: reading a post's comments when asked, and saving the picture the app drew."""
import base64
import tempfile
import unittest
from pathlib import Path

from support import connected_settings, FakeUploader, meta_factory
from repertica_instagram.gui_bridge import Bridge
from repertica_instagram.meta import MetaError
from repertica_instagram.service import Service

PNG = b'\x89PNG\r\n\x1a\n' + b'0' * 40


class CommentPng(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        factory, _ = meta_factory()
        self.comments = [{'id': '1', 'username': 'anna', 'text': 'Bellissima', 'timestamp': None},
                         {'id': '2', 'username': 'Repertica', 'text': 'Grazie!', 'timestamp': None},
                         {'id': '3', 'username': 'bruno', 'text': '   ', 'timestamp': None}]
        test = self

        class WithComments(factory):
            def list_comments(self, media_id, limit=50, after=None):
                if isinstance(test.comments, Exception):
                    raise test.comments
                return {'data': test.comments, 'next': None}

        service = Service(connected_settings(Path(self.tmp.name) / 'data'), meta_factory=WithComments, r2_factory=FakeUploader)
        self.bridge = Bridge(service)
        self.out = Path(self.tmp.name)

    def save(self, name, data=PNG, **more):
        return self.bridge.do_save_png(str(self.out / name), base64.b64encode(data).decode(), **more)['path']

    def test_comments_of_others_are_listed(self):
        found = self.bridge.do_post_comments('17900000000000001')['comments']
        self.assertEqual([c['username'] for c in found], ['anna'], 'not my own replies, not empty ones')

    def test_a_refusal_by_instagram_is_a_sentence_for_the_owner(self):
        self.comments = MetaError('permesso mancante')
        with self.assertRaisesRegex(ValueError, 'non mi ha dato i commenti'):
            self.bridge.do_post_comments('17900000000000001')

    def test_the_picture_is_written_where_the_owner_chose(self):
        path = self.save('commento.png')
        self.assertEqual(Path(path).read_bytes(), PNG)

    def test_saving_many_never_overwrites(self):
        first = self.save('c.png', keep_existing=True)
        second = self.save('c.png', keep_existing=True)
        self.assertEqual((Path(first).name, Path(second).name), ('c.png', 'c-2.png'))

    def test_only_a_real_png_to_a_png_file(self):
        for name, data in (('evil.exe', PNG), ('x.png', b'MZ not a picture'), ('missing/x.png', PNG)):
            with self.assertRaises(ValueError, msg=name):
                self.save(name, data)
        with self.assertRaises(ValueError):
            self.bridge.do_save_png('relativo.png', base64.b64encode(PNG).decode())
        self.assertEqual(list(self.out.glob('*.exe')), [])


if __name__ == '__main__':
    unittest.main()
