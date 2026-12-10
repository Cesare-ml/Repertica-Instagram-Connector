"""Importing Studio calendar folders, the editorial plan and its human-approval gates."""
import calendar
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from PIL import Image

from repertica_instagram.importer import (convert_slides, encode_jpeg, find_slides, local_instant,
                                          parse_hhmm, scan_calendar)
from repertica_instagram.review import review_plan, format_plan
from repertica_instagram.service import Service
from repertica_instagram.validate import find_placeholders, validate_caption
from support import make_post, ready_service, settings_for

FUTURE = '2099-05-%02d'


class TestSlideImport(unittest.TestCase):
    def test_slides_must_be_contiguous_and_2_to_20(self):
        with tempfile.TemporaryDirectory() as d:
            folder = make_post(d, '01_x', slides=3)
            self.assertEqual([p.name for p in find_slides(folder)], ['01.png', '02.png', '03.png'])
            (folder / '02.png').rename(folder / '05.png')
            with self.assertRaisesRegex(ValueError, 'buchi'):
                find_slides(folder)
            (folder / '05.png').rename(folder / '02.png')
            Image.new('RGB', (400, 500)).save(folder / '02.jpg')
            with self.assertRaisesRegex(ValueError, 'due volte'):
                find_slides(folder)
            self.assertEqual(len(find_slides(make_post(d, '02_y', slides=1))), 1)     # a photo post
            with self.assertRaisesRegex(ValueError, 'da 1 a 20'):
                find_slides(make_post(d, '03_z', slides=0))

    def test_transparency_is_flattened_and_size_kept(self):
        with tempfile.TemporaryDirectory() as d:
            folder = make_post(d, '01_x', mode='RGBA')
            target = Path(d) / 'out.jpg'
            self.assertEqual(encode_jpeg(folder / '01.png', target), (400, 500))
            self.assertTrue(target.read_bytes().startswith(b'\xff\xd8\xff'))
            with Image.open(target) as check:
                self.assertEqual(check.mode, 'RGB')
                self.assertEqual(check.size, (400, 500))

    def test_instagram_limits_are_enforced(self):
        with tempfile.TemporaryDirectory() as d:
            for size, message in (((400, 600), 'proporzioni'), ((300, 375), 'larghezza'), ((900, 400), 'proporzioni')):
                path = Path(d) / f'{size[0]}x{size[1]}.png'
                Image.new('RGB', size).save(path)
                with self.assertRaisesRegex(ValueError, message):
                    encode_jpeg(path, Path(d) / 'x.jpg')
            ok = Path(d) / 'ok.png'
            Image.new('RGB', (1080, 1350)).save(ok)           # exactly 4:5
            self.assertEqual(encode_jpeg(ok, Path(d) / 'ok.jpg'), (1080, 1350))

    def test_mixed_sizes_are_refused_because_instagram_would_crop(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d) / 'a.png', Path(d) / 'b.png'
            Image.new('RGB', (400, 500)).save(a)
            Image.new('RGB', (800, 1000)).save(b)
            with self.assertRaisesRegex(ValueError, 'ritaglierebbe'):
                convert_slides([a, b], Path(d) / 'out')

    def test_times_and_dst(self):
        self.assertEqual(local_instant('2026-12-10', '18:00', 'Europe/Rome').isoformat(), '2026-12-10T17:00:00+00:00')
        self.assertEqual(local_instant('2026-07-10', '18:00', 'Europe/Rome').isoformat(), '2026-07-10T16:00:00+00:00')
        for bad in ('25:00', '9', '18:60', ''):
            with self.assertRaises(ValueError):
                parse_hhmm(bad)

    def test_placeholders_and_hashtag_limit(self):
        self.assertEqual(find_placeholders('Ha raggiunto €[FINAL] con [N] offerte [FINAL]'), ['[FINAL]', '[N]'])
        self.assertEqual(find_placeholders('Offerte [nota] e URL [1]: niente segnaposto'), [])
        self.assertEqual(find_placeholders('TODO: completare'), ['TODO'])
        with self.assertRaisesRegex(ValueError, '30 hashtag'):
            validate_caption('ciao ' + ' '.join(f'#t{i}' for i in range(31)))
        validate_caption('ciao ' + ' '.join(f'#t{i}' for i in range(30)))

    def test_mention_limit_ignores_email_addresses(self):
        with self.assertRaisesRegex(ValueError, '20 menzioni'):
            validate_caption('con ' + ' '.join(f'@artista{i}' for i in range(21)))
        validate_caption('con ' + ' '.join(f'@artista{i}' for i in range(20)))
        validate_caption('scrivici a ' + ', '.join(f'info{i}@repertica.com' for i in range(25)))   # e-mail, not tags
        validate_caption('Seguici @repertica.studio, poi @repertica.')


class TestScanCalendar(unittest.TestCase):
    def test_scan_reads_posts_notes_and_reports_problems(self):
        with tempfile.TemporaryDirectory() as d:
            make_post(d, '01_2099-05-10_uno', note='Controlla i prezzi')
            make_post(d, '02_2099-05-11_due', caption=None)
            make_post(d, 'BONUS-A_eterno')
            make_post(d, '_t', slides=2)
            (Path(d) / 'CALENDARIO.md').write_text('indice', encoding='utf-8')
            entries = {e.key: e for e in scan_calendar(Path(d))}
            self.assertEqual(sorted(entries), ['01', '02', 'BONUS-A'])
            self.assertEqual(entries['01'].date, '2099-05-10')
            self.assertEqual(entries['01'].notes, 'Controlla i prezzi')
            self.assertIsNone(entries['BONUS-A'].date)
            self.assertEqual(entries['02'].problems, ['Manca caption.txt'])
            self.assertEqual(entries['01'].problems, [])

    def test_missing_calendar_folder(self):
        with self.assertRaisesRegex(ValueError, 'non trovata'):
            scan_calendar(Path('/non/esiste/mai'))


class TestImportAndPlan(unittest.TestCase):
    def setUp(self):
        self._data = tempfile.TemporaryDirectory()
        self._cal = tempfile.TemporaryDirectory()
        self.addCleanup(self._data.cleanup)
        self.addCleanup(self._cal.cleanup)
        self.cal = Path(self._cal.name)
        self.service, self.posted = ready_service(self._data.name)

    def test_import_requires_the_owners_time_and_converts_to_utc(self):
        make_post(self.cal, f'01_{FUTURE % 10}_uno')
        with self.assertRaisesRegex(ValueError, '--time'):
            self.service.import_calendar(self.cal)
        self.assertEqual(self.service.store.plan_list(), [])
        result = self.service.import_calendar(self.cal, '18:00')[0]
        self.assertEqual(result['status'], 'imported')
        self.assertEqual(result['planned_at'], '2099-05-10T16:00:00+00:00')   # 18:00 CEST
        entry = self.service.plan()[0]
        self.assertEqual(entry['planned_at'], '2099-05-10T18:00+02:00')
        self.assertEqual(entry['state'], 'to_approve')
        manifest = self.service.get_draft(entry['draft_id'])['manifest']
        self.assertTrue(manifest['imported'])
        self.assertEqual(len(manifest['images']), 3)
        self.assertTrue(Path(manifest['preview']).is_file())

    def test_rerun_is_idempotent_and_change_replaces_unpublished_draft(self):
        post = make_post(self.cal, f'01_{FUTURE % 10}_uno')
        first = self.service.import_calendar(self.cal, '18:00')[0]
        again = self.service.import_calendar(self.cal, '18:00')[0]
        self.assertEqual((again['status'], again['draft_id']), ('unchanged', first['draft_id']))
        self.assertEqual(len(self.service.list_drafts()), 1)
        self.service.plan_set('01', '2099-05-10T09:30')
        (post / 'caption.txt').write_text('Nuova caption\n\n#repertica', encoding='utf-8')
        changed = self.service.import_calendar(self.cal)[0]
        self.assertEqual(changed['status'], 'updated')
        self.assertNotEqual(changed['draft_id'], first['draft_id'])
        self.assertEqual(self.service.store.record(first['draft_id'])['publish_state'], 'superseded')
        self.assertEqual(self.service.plan()[0]['planned_at'], '2099-05-10T09:30+02:00')   # manual time kept
        self.assertEqual(self.service.plan()[0]['caption_preview'], 'Nuova caption  #repertica')

    def test_one_bad_post_does_not_stop_the_others(self):
        make_post(self.cal, f'01_{FUTURE % 10}_buono')
        make_post(self.cal, f'02_{FUTURE % 11}_stretto', size=(400, 800))         # too tall for Instagram
        make_post(self.cal, f'03_{FUTURE % 12}_lungo', caption='x' * 2300)         # caption too long
        make_post(self.cal, f'04_{FUTURE % 13}_altro')
        results = {r['key']: r for r in self.service.import_calendar(self.cal, '18:00')}
        self.assertEqual([results[k]['status'] for k in ('01', '02', '03', '04')], ['imported', 'invalid', 'invalid', 'imported'])
        self.assertIn('proporzioni', results['02']['issues'][0])
        self.assertIn('2200', results['03']['issues'][0])
        self.assertEqual(len(self.service.list_drafts()), 2)               # no half-written drafts left behind
        self.assertEqual([p.name for p in (Path(self._data.name) / 'drafts').iterdir()].__len__(), 2)

    def test_a_second_calendar_cannot_overwrite_a_post_with_the_same_number(self):
        make_post(self.cal, f'01_{FUTURE % 10}_primo-post')
        first = self.service.import_calendar(self.cal, '18:00')[0]
        with tempfile.TemporaryDirectory() as other:
            make_post(other, f'01_{FUTURE % 20}_tutt-altro-post', caption='Un post completamente diverso #repertica')
            clash = self.service.import_calendar(Path(other), '18:00')[0]
        self.assertEqual(clash['status'], 'invalid')
        self.assertIn('rinumera', clash['issues'][0])
        self.assertEqual(self.service.plan()[0]['draft_id'], first['draft_id'])
        self.assertEqual(self.service.store.record(first['draft_id'])['publish_state'], 'draft')

    def test_changing_only_the_date_in_the_folder_name_is_still_the_same_post(self):
        post = make_post(self.cal, f'01_{FUTURE % 10}_uno')
        first = self.service.import_calendar(self.cal, '18:00')[0]
        post.rename(self.cal / f'01_{FUTURE % 15}_uno')
        again = self.service.import_calendar(self.cal)[0]
        self.assertEqual((again['status'], again['draft_id']), ('unchanged', first['draft_id']))

    def test_changed_source_after_publication_is_not_reimported(self):
        post = make_post(self.cal, f'01_{FUTURE % 10}_uno')
        first = self.service.import_calendar(self.cal, '18:00')[0]
        self.service.approve(first['draft_id'])
        self.service.publish(first['draft_id'])
        (post / 'caption.txt').write_text('Modificata dopo', encoding='utf-8')
        result = self.service.import_calendar(self.cal)[0]
        self.assertEqual(result['status'], 'locked')
        self.assertEqual(self.service.plan()[0]['state'], 'published')

    def test_placeholders_block_approval_everywhere(self):
        make_post(self.cal, f'01_{FUTURE % 10}_uno', caption='Chiusa a €[FINAL] con [N] offerte')
        result = self.service.import_calendar(self.cal, '18:00')[0]
        self.assertIn('segnaposto', result['issues'][0])
        entry = self.service.plan()[0]
        self.assertEqual(entry['state'], 'blocked')
        with self.assertRaisesRegex(ValueError, 'bloccata'):
            self.service.approve(entry['draft_id'])
        out = self.service.schedule_plan()[0]
        self.assertEqual(out['result'], 'saltato')

    def test_evergreen_and_invalid_entries(self):
        make_post(self.cal, 'BONUS-A_eterno')
        make_post(self.cal, f'02_{FUTURE % 11}_rotto', caption=None)
        results = {r['key']: r for r in self.service.import_calendar(self.cal)}   # no --time needed: nothing dated is valid
        self.assertEqual(results['BONUS-A']['status'], 'imported')
        self.assertIsNone(results['BONUS-A']['planned_at'])
        self.assertEqual(results['02']['status'], 'invalid')
        self.assertIn('senza data', self.service.schedule_plan()[0]['reason'])

    def test_schedule_plan_only_queues_approved_posts_and_is_idempotent(self):
        make_post(self.cal, f'01_{FUTURE % 10}_uno', note='Leggimi')
        make_post(self.cal, f'02_{FUTURE % 11}_due')
        self.service.import_calendar(self.cal, '18:00')
        plan = {e['key']: e for e in self.service.plan()}
        self.assertEqual(plan['01']['notes'], 'Leggimi')
        # Nothing approved yet: nothing is queued, and the report says why.
        results = self.service.schedule_plan()
        self.assertTrue(all(r['result'] == 'saltato' and 'approvazione' in r['reason'] for r in results))
        self.assertEqual(self.service.list_scheduled(), [])
        self.service.approve(plan['01']['draft_id'])
        dry = {r['key']: r for r in self.service.schedule_plan(dry_run=True)}
        self.assertEqual(dry['01']['result'], 'verrebbe programmato')
        self.assertEqual(self.service.list_scheduled(), [])
        done = {r['key']: r for r in self.service.schedule_plan()}
        self.assertEqual((done['01']['result'], done['02']['result']), ('programmato', 'saltato'))
        jobs = self.service.list_scheduled()
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]['publish_at'], '2099-05-10T16:00:00+00:00')
        again = {r['key']: r for r in self.service.schedule_plan()}
        self.assertEqual(again['01']['result'], 'già programmato')
        self.assertEqual(len(self.service.list_scheduled()), 1)
        self.assertEqual({e['key']: e['state'] for e in self.service.plan()}, {'01': 'scheduled', '02': 'to_approve'})

    def test_changing_the_time_requeues_the_job(self):
        make_post(self.cal, f'01_{FUTURE % 10}_uno')
        draft = self.service.import_calendar(self.cal, '18:00')[0]['draft_id']
        self.service.approve(draft)
        self.service.schedule_plan()
        self.service.plan_set('01', '2099-05-10T09:00')
        self.assertEqual(self.service.plan()[0]['state'], 'reschedule_needed')
        self.assertEqual(self.service.schedule_plan()[0]['result'], 'programmato')
        statuses = sorted((j['status'], j['publish_at']) for j in self.service.list_scheduled())
        self.assertEqual(statuses, [('cancelled', '2099-05-10T16:00:00+00:00'), ('scheduled', '2099-05-10T07:00:00+00:00')])

    def test_past_times_are_never_scheduled(self):
        make_post(self.cal, '01_2020-01-01_vecchio')
        draft = self.service.import_calendar(self.cal, '18:00')[0]['draft_id']
        self.service.approve(draft)
        out = self.service.schedule_plan()[0]
        self.assertEqual((out['result'], 'passato' in out['reason']), ('saltato', True))
        with self.assertRaisesRegex(ValueError, 'futuro'):
            self.service.plan_set('01', '2020-01-02T10:00')

    def test_plan_shift_keeps_wall_clock_across_daylight_saving(self):
        march = calendar.monthcalendar(2099, 3)
        last_sunday = max(week[calendar.SUNDAY] for week in march)
        before = date(2099, 3, last_sunday) - timedelta(days=1)
        make_post(self.cal, f'01_{before.isoformat()}_uno')
        self.service.import_calendar(self.cal, '18:00')
        self.assertEqual(self.service.plan()[0]['planned_at'], f'{before.isoformat()}T18:00+01:00')
        moved = self.service.plan_shift(2)
        after = before + timedelta(days=2)
        self.assertEqual(moved[0]['planned_at'], f'{after.isoformat()}T18:00+02:00')
        self.assertEqual(self.service.plan()[0]['planned_at_utc'][11:16], '16:00')
        with self.assertRaises(ValueError):
            self.service.plan_shift(0)

    def test_readiness_lists_what_is_missing(self):
        bare = Service(settings_for(Path(self._data.name) / 'bare'))
        checks = {c['id']: c for c in bare.readiness()['checks']}
        self.assertEqual((checks['instagram']['status'], checks['hosting']['status']), ('fail', 'fail'))
        self.assertIn('connect', checks['instagram']['action'])
        self.assertFalse(bare.readiness()['ready_for_scheduled_posts'])
        ready = self.service.readiness()
        self.assertEqual({c['id']: c['status'] for c in ready['checks']}['instagram'], 'ok')


class TestReview(unittest.TestCase):
    def setUp(self):
        self._data = tempfile.TemporaryDirectory()
        self._cal = tempfile.TemporaryDirectory()
        self.addCleanup(self._data.cleanup)
        self.addCleanup(self._cal.cleanup)
        self.service, _ = ready_service(self._data.name)
        cal = Path(self._cal.name)
        make_post(cal, f'01_{FUTURE % 10}_uno', note='Verifica i prezzi prima')
        make_post(cal, f'02_{FUTURE % 11}_due')
        make_post(cal, f'03_{FUTURE % 12}_tre', caption='Risultato [FINAL]')
        self.service.import_calendar(cal, '18:00')

    def run_review(self, answers):
        said = []
        feed = iter(answers)
        result = review_plan(self.service, ask=lambda prompt: next(feed), say=said.append)
        return result, '\n'.join(said)

    def test_each_draft_needs_its_own_exact_phrase(self):
        ids = {e['key']: e['draft_id'] for e in self.service.plan()}
        result, text = self.run_review([f'APPROVO {ids["01"]}', f'approvo {ids["02"]}'])
        self.assertEqual(result['approved'], ['01'])
        self.assertEqual(result['skipped'], ['02'])
        self.assertEqual(result['blocked'], ['03'])
        self.assertIn('Verifica i prezzi prima', text)          # the note is shown before the prompt
        self.assertIn('NON APPROVABILE 03', text)
        states = {e['key']: e['state'] for e in self.service.plan()}
        # Approving is the last step: the approved post is queued for its time (the service here is connected).
        self.assertEqual(result['queued'], ['01'])
        self.assertEqual(states, {'01': 'scheduled', '02': 'to_approve', '03': 'blocked'})

    def test_phrase_for_another_draft_or_empty_answer_approves_nothing(self):
        ids = {e['key']: e['draft_id'] for e in self.service.plan()}
        result, _ = self.run_review([f'APPROVO {ids["02"]}', ''])     # 02's phrase given while 01 is shown
        self.assertEqual(result['approved'], [])
        self.assertEqual(set(result['skipped']), {'01', '02'})

    def test_quit_stops_and_leaves_the_rest_pending(self):
        result, _ = self.run_review(['q'])
        self.assertEqual(result['approved'], [])
        self.assertEqual(set(result['skipped']), {'01', '02'})
        self.assertEqual({e['state'] for e in self.service.plan()}, {'to_approve', 'blocked'})

    def test_plan_table_mentions_notes_and_blockers(self):
        table = format_plan(self.service.plan())
        self.assertIn('nota!', table)
        self.assertIn('BLOCCATA', table)


if __name__ == '__main__':
    unittest.main()
