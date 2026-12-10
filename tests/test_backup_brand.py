"""The daily copy of the archive, bringing it back, and whose name goes on the slides."""
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageChops

from repertica_instagram import backup, brand, cloud
from repertica_instagram.gui_bridge import Bridge
from repertica_instagram.service import Service
from support import FakeUploader, meta_factory, ready_service, settings_for

NOW = datetime(2099, 5, 10, 16, 0, tzinfo=timezone.utc)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.service, self.posted = ready_service(self.dir / 'dati')
        self.bridge = Bridge(self.service, now=lambda: NOW)
        self.base = self.service.store.base

    def post(self, caption='Un post'):
        picture = self.dir / 'opera.png'
        Image.new('RGB', (900, 1200), '#24483F').save(picture)
        return self.service.create_post([picture], caption)['id']


class Copy(Base):
    def test_posts_pictures_and_history_are_copied_never_the_keys(self):
        draft = self.post()
        for secret in ('account.env', 'cloud.json', '.env'):
            (self.base / secret).write_text('SEGRETO', encoding='utf-8')
        result = self.bridge.do_backup_now()
        folder = Path(result['folder'])
        self.assertEqual(folder, self.dir / 'dati-copie')
        self.assertTrue(list((folder / 'database').glob('repertica-*.db')))
        self.assertTrue((folder / 'drafts' / draft / 'slide-01.jpg').is_file())
        everything = [p for p in folder.rglob('*') if p.is_file()]
        self.assertFalse([p for p in everything if b'SEGRETO' in p.read_bytes()])
        self.assertEqual(result['last'], NOW.isoformat())

    def test_once_a_day_and_only_the_last_fourteen_databases(self):
        self.post()
        self.assertIsNotNone(backup.run_if_due(self.base, NOW))
        self.assertIsNone(backup.run_if_due(self.base, NOW + timedelta(hours=3)))
        for day in range(1, 20):
            self.assertIsNotNone(backup.run_if_due(self.base, NOW + timedelta(days=day)))
        self.assertEqual(len(list((self.dir / 'dati-copie' / 'database').glob('*.db'))), 14)

    def test_switched_off_means_off(self):
        self.bridge.do_backup_set(enabled=False)
        self.assertIsNone(backup.run_if_due(self.base, NOW))
        self.assertFalse((self.dir / 'dati-copie').exists())

    def test_the_copy_cannot_live_inside_the_original(self):
        for bad in (self.base, self.base / 'copie', self.dir):
            with self.assertRaisesRegex(ValueError, 'separata'):
                self.bridge.do_backup_set(folder=str(bad))

    def test_a_failure_is_written_down_and_does_not_stop_anything(self):
        blocker = self.dir / 'occupato'
        blocker.write_text('un file, non una cartella')
        backup.write_config(self.base, folder=str(blocker))
        self.assertIsNone(backup.run_if_due(self.base, NOW))
        self.assertIn('non è riuscita', self.bridge.do_backup()['error'])


class BringingItBack(Base):
    def test_a_deleted_archive_comes_back_and_nothing_goes_out_by_itself(self):
        draft = self.post('Prezioso')
        self.service.store.approve(draft)
        self.service.store.schedule(draft, NOW.isoformat())
        folder = Path(self.bridge.do_backup_now()['folder'])
        shutil.rmtree(self.base / 'drafts')
        with self.service.store.connect() as con:
            con.execute('DELETE FROM jobs')
            con.execute('DELETE FROM drafts')
        answer = self.bridge.do_backup_restore(str(folder))
        self.assertEqual(answer, {'posts': 1, 'taken_out_of_queue': 1})
        self.assertEqual(self.service.store.get(draft)['manifest']['caption'], 'Prezioso')
        self.service.store.ensure_approved(draft)               # same folder: the approval is still good
        self.assertEqual(self.service.run_due(NOW), [])
        self.assertEqual(self.posted, [])
        self.assertTrue(list(self.base.glob('prima-del-ripristino-*.db')))

    def test_on_another_computer_the_paths_follow(self):
        draft = self.post('Trasloco')
        folder = Path(self.bridge.do_backup_now()['folder'])
        factory, _ = meta_factory()
        other = Service(settings_for(self.dir / 'nuovo-pc' / 'dati'), meta_factory=factory, r2_factory=FakeUploader)
        Bridge(other, now=lambda: NOW).do_backup_restore(str(folder))
        manifest = other.store.get(draft)['manifest']
        self.assertIn(other.store.base.resolve(), Path(manifest['images'][0]).parents)
        self.assertEqual(other.approval_blockers(draft), [])
        self.assertTrue(other.store.content_digest(draft))

    def test_not_while_the_cloud_is_on(self):
        self.post()
        folder = Path(self.bridge.do_backup_now()['folder'])
        cloud.write_config(self.base, 'https://x.example.workers.dev', 'k' * 40)
        with self.assertRaisesRegex(ValueError, 'spegni il cloud'):
            self.bridge.do_backup_restore(str(folder))

    def test_any_other_folder_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'non c.è una copia'):
            self.bridge.do_backup_restore(str(self.dir))


class Brand(Base):
    SLIDES = [{'layout': 'cover', 'title': 'Uno'}, {'layout': 'content', 'title': 'Due', 'body': 'Testo'}]

    def service_for(self, username):
        factory, _ = meta_factory()
        return Service(settings_for(self.dir / username, expected_username=username), meta_factory=factory,
                       r2_factory=FakeUploader)

    def first_slide(self, service):
        with Image.open(service.create_carousel(self.SLIDES, 'x')['images'][0]) as image:
            return image.convert('RGB')

    def test_each_user_gets_their_own_name_and_repertica_keeps_its_look(self):
        self.assertEqual(brand.brand_for(self.service_for('repertica').settings)['house'], True)
        artist = brand.brand_for(self.service_for('maria.pittrice').settings)
        self.assertEqual((artist['house'], artist['name'], artist['logo']), (False, '@maria.pittrice', None))

    def test_the_slides_of_another_artist_do_not_carry_repertica(self):
        house = self.first_slide(self.service_for('repertica'))
        artist = self.first_slide(self.service_for('maria.pittrice'))
        header, footer = (0, 60, 1080, 150), (60, 1240, 700, 1300)
        for area in (header, footer):
            self.assertIsNotNone(ImageChops.difference(house.crop(area), artist.crop(area)).getbbox())

    def test_a_chosen_name_and_logo_are_used(self):
        logo = self.dir / 'logo.png'
        Image.new('RGBA', (400, 100), (255, 0, 0, 255)).save(logo)
        answer = self.bridge.do_brand_save('  Studio   Maria ', logo=str(logo))
        self.assertEqual((answer['name'], answer['has_logo']), ('Studio Maria', True))
        self.assertTrue(Path(answer['preview']).is_file())
        slide = self.first_slide(self.service)
        red, green, blue = slide.getpixel((100, 90))
        self.assertTrue(red > 200 and green < 60 and blue < 60)
        self.assertFalse(self.bridge.do_brand_save('Studio Maria', remove_logo=True)['has_logo'])

    def test_what_is_not_a_logo_is_refused(self):
        text = self.dir / 'x.txt'
        text.write_text('x')
        with self.assertRaisesRegex(ValueError, 'PNG, JPG'):
            self.bridge.do_brand_save('x', logo=str(text))
        with self.assertRaisesRegex(ValueError, 'troppo lungo'):
            self.bridge.do_brand_save('x' * 41)


if __name__ == '__main__':
    unittest.main()
