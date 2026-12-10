"""The desktop app's bridge: reading, editing, reordering, approval and the protocol itself."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from PIL import Image

from repertica_instagram.gui_bridge import Bridge, serve
from repertica_instagram.thumbs import GRID_WIDTH, THUMB_WIDTH, ensure_thumb, thumb_path
from repertica_instagram.validate import caption_stats
from support import make_post, ready_service

SRC = Path(__file__).resolve().parents[1] / 'src'


def day(offset):
    return (datetime.now() + timedelta(days=offset)).strftime('%Y-%m-%d')


class BridgeCase(unittest.TestCase):
    def setUp(self):
        self._data = tempfile.TemporaryDirectory()
        self._cal = tempfile.TemporaryDirectory()
        self.addCleanup(self._data.cleanup)
        self.addCleanup(self._cal.cleanup)
        self.cal = Path(self._cal.name)
        self.service, self.posted = ready_service(self._data.name)
        self.bridge = Bridge(self.service)

    # --- helpers ---
    def seed(self, count=3, **post):
        """``count`` posts on consecutive future days at 18:00, keys 01, 02..."""
        for number in range(1, count + 1):
            options = {'caption': f'Descrizione {number} #repertica', **post}
            make_post(self.cal, f'{number:02d}_{day(number + 3)}_post{number}', **options)
        results = self.service.import_calendar(self.cal, '18:00')
        self.assertTrue(all(r['status'] == 'imported' for r in results), results)

    def call(self, method, **params):
        return self.bridge.handle({'id': 1, 'method': method, 'params': params})

    def ok(self, method, **params):
        reply = self.call(method, **params)
        self.assertTrue(reply['ok'], reply)
        json.dumps(reply)                      # whatever the app receives must be plain JSON
        return reply['result']

    def fails(self, method, pattern, **params):
        reply = self.call(method, **params)
        self.assertFalse(reply['ok'], reply)
        self.assertEqual(reply['error']['kind'], 'user', reply)
        self.assertRegex(reply['error']['message'], pattern)

    def approve(self, key, queue=True):
        detail = self.ok('post', ref=key)
        return self.ok('approve', draft_id=detail['draft_id'],
                       seen_digest=detail['digest'], queue=queue)

    def states(self):
        return {e['key']: e['state'] for e in self.ok('plan')['entries']}

    def times(self):
        return {e['key']: e['planned_at'] for e in self.ok('plan')['entries']}


class TestReading(BridgeCase):
    def test_plan_lists_every_post_with_a_cover_and_its_real_state(self):
        self.seed(3)
        plan = self.ok('plan')
        self.assertEqual([e['key'] for e in plan['entries']], ['01', '02', '03'])
        self.assertEqual(plan['counts'], {'to_approve': 3})
        first = plan['entries'][0]
        self.assertEqual(first['title'], 'Descrizione 1 #repertica')
        self.assertEqual(first['when']['time'], '18:00')
        self.assertEqual(first['slides'], 3)
        self.assertFalse(first['edited'])
        with Image.open(first['thumb']) as cover:
            self.assertLessEqual(cover.width, THUMB_WIDTH)

    def test_post_detail_has_what_the_review_screen_needs(self):
        self.seed(2, note='Controlla il prezzo')
        detail = self.ok('post', ref='01')
        self.assertEqual((detail['key'], detail['state']), ('01', 'to_approve'))
        self.assertEqual(len(detail['slides']), 3)
        self.assertTrue(all(Path(p).is_file() for p in detail['slides']))
        self.assertTrue(Path(detail['preview']).is_file())
        self.assertEqual(detail['notes'], 'Controlla il prezzo')
        self.assertEqual(detail['stats']['hashtags'], 1)
        self.assertTrue(detail['can_edit'] and detail['can_move'] and detail['can_approve'])
        self.assertRegex(detail['digest'], r'^[0-9a-f]{64}$')
        same = self.ok('post', ref=detail['draft_id'])                    # by draft id as well
        self.assertEqual(same['key'], '01')

    def test_snapshot_reads_the_calendar_once_for_everything(self):
        self.seed(3)
        self.approve('02')
        from repertica_instagram.service import Service
        with mock.patch.object(Service, 'plan', autospec=True, side_effect=Service.plan) as reading:
            snapshot = self.ok('snapshot')
        self.assertEqual(reading.call_count, 1)                    # reading checks every draft's files: do it once
        self.assertEqual([e['key'] for e in snapshot['plan']['entries']], ['01', '02', '03'])
        self.assertEqual(snapshot['overview']['in_calendar'], 3)
        self.assertEqual(snapshot['queue']['counts'], {'scheduled': 1})
        self.assertEqual(snapshot['plan'], self.ok('plan'))        # the same answer as the separate calls

    def test_unknown_post_is_a_sentence_not_a_crash(self):
        self.seed(1)
        self.fails('post', 'non trovata', ref='99')

    def test_overview_and_hello_work_without_the_network(self):
        self.seed(1)
        hello = self.ok('hello')
        self.assertEqual((hello['protocol'], hello['account']), (1, 'repertica'))
        self.assertTrue(hello['instagram_ready'] and hello['hosting_ready'])
        board = self.ok('overview')
        self.assertEqual(board['in_calendar'], 1)
        self.assertIn('checks', board)

    def test_loose_drafts_are_listed_apart_from_the_calendar(self):
        self.seed(1)
        spare = Path(self._cal.name) / 'extra'
        make_post(spare, 'fuori', caption='Solo bozza')
        self.service.import_folder(spare / 'fuori')
        plan = self.ok('plan')
        self.assertEqual(len(plan['entries']), 1)
        self.assertEqual([x['title'] for x in plan['loose']], ['Solo bozza'])
        detail = self.ok('post', ref=plan['loose'][0]['draft_id'])
        self.assertIsNone(detail['key'])
        self.assertFalse(detail['can_move'])
        self.assertFalse(detail['fixed_date'])


class TestCaptionEditing(BridgeCase):
    def test_editing_withdraws_the_approval_and_keeps_the_original(self):
        self.seed(1)
        self.approve('01', queue=False)
        self.assertEqual(self.states()['01'], 'approved')
        draft = self.ok('post', ref='01')['draft_id']
        result = self.ok('set_caption', draft_id=draft, caption='Una versione migliore #repertica')
        self.assertEqual((result['changed'], result['approval_withdrawn']), (True, True))
        detail = self.ok('post', ref='01')
        self.assertEqual(detail['state'], 'to_approve')
        self.assertTrue(detail['edited'])
        self.assertEqual(detail['caption_original'], 'Descrizione 1 #repertica')
        self.assertEqual(detail['caption'], 'Una versione migliore #repertica')
        restored = self.ok('restore_caption', draft_id=draft)
        self.assertTrue(restored['changed'])
        detail = self.ok('post', ref='01')
        self.assertEqual(detail['caption'], 'Descrizione 1 #repertica')
        self.assertFalse(detail['edited'])
        self.assertIsNone(detail['caption_original'])

    def test_saving_the_same_text_changes_nothing_and_keeps_the_approval(self):
        self.seed(1)
        self.approve('01', queue=False)
        draft = self.ok('post', ref='01')['draft_id']
        result = self.ok('set_caption', draft_id=draft, caption='Descrizione 1 #repertica  ')
        self.assertFalse(result['changed'])
        self.assertEqual(self.states()['01'], 'approved')
        self.fails('restore_caption', 'originale', draft_id=draft)

    def test_a_queued_post_is_only_edited_when_the_owner_accepts_to_cancel_it(self):
        self.seed(1)
        self.approve('01')
        self.assertEqual(self.states()['01'], 'scheduled')
        draft = self.ok('post', ref='01')['draft_id']
        self.fails('set_caption', 'in coda', draft_id=draft, caption='Altro testo #repertica')
        self.assertEqual(self.states()['01'], 'scheduled')                 # untouched
        result = self.ok('set_caption', draft_id=draft, caption='Altro testo #repertica', cancel_queue=True)
        self.assertIsNotNone(result['cancelled_job'])
        self.assertEqual(self.states()['01'], 'to_approve')
        self.assertEqual(self.ok('queue')['counts'].get('scheduled', 0), 0)

    def test_limits_are_enforced_and_placeholders_block_the_approval(self):
        self.seed(1)
        draft = self.ok('post', ref='01')['draft_id']
        self.fails('set_caption', '30 hashtag', draft_id=draft, caption=' '.join(f'#t{i}' for i in range(31)))
        self.fails('set_caption', 'non vuota', draft_id=draft, caption='   ')
        self.ok('set_caption', draft_id=draft, caption='Chiusa a €[FINAL] #repertica')
        detail = self.ok('post', ref='01')
        self.assertEqual(detail['state'], 'blocked')
        self.assertFalse(detail['can_approve'])
        self.assertEqual(detail['stats']['placeholders'], ['[FINAL]'])
        self.ok('set_caption', draft_id=draft, caption='Chiusa a 1200 € #repertica')
        self.assertEqual(self.ok('post', ref='01')['state'], 'to_approve')

    def test_a_published_post_cannot_be_edited(self):
        self.seed(1)
        self.approve('01', queue=False)
        draft = self.ok('post', ref='01')['draft_id']
        self.service.publish(draft)
        self.fails('set_caption', 'non modificabile', draft_id=draft, caption='Troppo tardi #repertica')
        self.assertFalse(self.ok('post', ref='01')['can_edit'])

    def test_reimport_never_throws_away_a_hand_edit(self):
        self.seed(1)
        folder = next(self.cal.iterdir())
        draft = self.ok('post', ref='01')['draft_id']
        self.ok('set_caption', draft_id=draft, caption='La mia versione #repertica')
        (folder / 'caption.txt').write_text('Nuova versione dello studio #repertica', encoding='utf-8')
        result = self.service.import_calendar(self.cal, '18:00')[0]
        self.assertEqual(result['status'], 'locked')
        self.assertIn('a mano', result['issues'][0])
        self.assertEqual(self.ok('post', ref='01')['caption'], 'La mia versione #repertica')
        self.ok('restore_caption', draft_id=draft)
        result = self.service.import_calendar(self.cal, '18:00')[0]
        self.assertEqual(result['status'], 'updated')
        self.assertEqual(self.ok('post', ref='01')['caption'], 'Nuova versione dello studio #repertica')

    def test_caption_stats_match_the_rules_the_engine_enforces(self):
        stats = caption_stats('Ciao @repertica #arte #design\n[N]')
        self.assertEqual((stats['hashtags'], stats['mentions'], stats['placeholders']), (2, 1, ['[N]']))
        self.assertEqual(stats['limits'], {'length': 2200, 'hashtags': 30, 'mentions': 20})
        self.assertEqual(caption_stats(None)['length'], 0)


class TestOrderAndDates(BridgeCase):
    def test_moving_a_post_up_keeps_the_slots_and_shifts_the_others(self):
        self.seed(4)
        before = self.times()
        slots = [before[k] for k in ('01', '02', '03', '04')]
        result = self.ok('plan_move', key='04', target_key='02')
        self.assertEqual(sorted(m['key'] for m in result['moved']), ['02', '03', '04'])
        after = self.times()
        self.assertEqual(after['01'], slots[0])
        self.assertEqual((after['04'], after['02'], after['03']), (slots[1], slots[2], slots[3]))
        self.assertEqual([e['key'] for e in self.ok('plan')['entries']], ['01', '04', '02', '03'])

    def test_moving_a_post_down_takes_the_place_of_the_target(self):
        self.seed(4)
        slots = [self.times()[k] for k in ('01', '02', '03', '04')]
        self.ok('plan_move', key='01', target_key='03')
        after = self.times()
        self.assertEqual((after['02'], after['03'], after['01'], after['04']), (slots[0], slots[1], slots[2], slots[3]))

    def test_posts_already_published_keep_their_slot_and_cannot_move(self):
        self.seed(3)
        self.approve('01', queue=False)
        self.service.publish(self.ok('post', ref='01')['draft_id'])
        slot_one = self.times()['01']
        self.ok('plan_move', key='03', target_key='02')
        self.assertEqual(self.times()['01'], slot_one)
        self.fails('plan_move', 'non si può spostare', key='01', target_key='02')
        self.fails('plan_move', 'altro post', key='02', target_key='02')
        self.fails('plan_move', 'non si può spostare', key='02', target_key='99')

    def test_a_queued_post_follows_its_new_slot(self):
        self.seed(3)
        self.approve('02')
        self.approve('03')
        self.assertEqual(self.states(), {'01': 'to_approve', '02': 'scheduled', '03': 'scheduled'})
        result = self.ok('plan_move', key='03', target_key='02')
        self.assertEqual(sorted(result['queue']['requeued']), ['02', '03'])
        self.assertEqual(self.states()['02'], 'scheduled')                 # not "reschedule_needed": the queue followed
        self.assertEqual(self.states()['03'], 'scheduled')
        jobs = {j['key']: j['publish_at'] for j in self.ok('queue')['jobs'] if j['status'] == 'scheduled'}
        planned = {e['key']: e['planned_at_utc'] for e in self.service.plan()}
        self.assertEqual(jobs, {'02': planned['02'], '03': planned['03']})

    def test_changing_one_date_moves_its_queue_entry_and_refuses_the_past(self):
        self.seed(2)
        self.approve('01')
        target = f'{day(30)}T09:30'
        result = self.ok('plan_set', key='01', when=target)
        self.assertEqual(result['planned_at'][:16], target)
        self.assertEqual(result['queue']['requeued'], ['01'])
        self.assertEqual(self.states()['01'], 'scheduled')
        self.fails('plan_set', '60 secondi', key='02', when=f'{day(-1)}T09:00')
        self.fails('plan_set', 'non trovata', key='99', when=target)

    def test_moving_one_post_leaves_alone_another_that_is_waiting_for_the_owner(self):
        self.seed(3)
        self.approve('02')
        planned = datetime.fromisoformat(self.service.store.plan_get('02')['planned_at'])
        self.service.store.plan_set_time('02', (planned + timedelta(hours=2)).isoformat())       # changed behind the queue's back
        self.assertEqual(self.states()['02'], 'reschedule_needed')
        result = self.ok('plan_set', key='03', when=f'{day(30)}T09:30')
        self.assertEqual(result['queue']['requeued'], [])
        self.assertEqual(self.states()['02'], 'reschedule_needed')                  # still the owner's call
        self.assertEqual(self.ok('plan_set', key='02', when=f'{day(31)}T09:30')['queue']['requeued'], ['02'])
        self.assertEqual(self.states()['02'], 'scheduled')

    def test_without_connections_a_date_change_is_reported_not_hidden(self):
        self.seed(1)
        self.approve('01')
        self.service.settings = replace(self.service.settings, r2_bucket='')       # the hosting is no longer connected
        result = self.ok('plan_set', key='01', when=f'{day(40)}T10:00')
        self.assertEqual(result['queue']['requeued'], [])
        self.assertEqual(result['queue']['problems'][0]['key'], '01')
        self.assertEqual(self.ok('queue')['misaligned'], ['01'])

    def test_swap_two_posts(self):
        self.seed(3)
        before = self.times()
        self.ok('plan_swap', key_a='01', key_b='03')
        after = self.times()
        self.assertEqual((after['01'], after['03']), (before['03'], before['01']))
        self.assertEqual(after['02'], before['02'])
        self.fails('plan_swap', 'diversi', key_a='01', key_b='01')

    def test_a_shift_can_be_previewed_first(self):
        self.seed(2)
        before = self.times()
        preview = self.ok('plan_shift', days=7, dry_run=True)
        self.assertTrue(preview['dry_run'])
        self.assertEqual(len(preview['moved']), 2)
        self.assertEqual(self.times(), before)
        self.ok('plan_shift', days=7)
        self.assertNotEqual(self.times(), before)
        first = datetime.fromisoformat(before['01']) + timedelta(days=7)
        self.assertEqual(datetime.fromisoformat(self.times()['01']), first)


class TestApprovalAndQueue(BridgeCase):
    def test_the_owner_can_approve_with_one_action(self):
        self.seed(1)
        detail = self.ok('post', ref='01')
        result = self.ok('approve', draft_id=detail['draft_id'], seen_digest=detail['digest'])
        self.assertTrue(result['approved'])
        self.assertEqual(result['queued'], ['01'])
        self.assertEqual(self.states()['01'], 'scheduled')

    def test_previous_app_can_still_approve_untagged_posts(self):
        self.seed(1)
        detail = self.ok('post', ref='01')
        self.assertEqual(detail['phrase'], 'APPROVO 01')
        self.fails('approve', 'scrivi esattamente', draft_id=detail['draft_id'],
                   phrase='sbagliata', seen_digest=detail['digest'])
        result = self.ok('approve', draft_id=detail['draft_id'], phrase='APPROVO 01', seen_digest=detail['digest'])
        self.assertEqual(result['queued'], ['01'])

    def test_previous_app_cannot_approve_hidden_artist_tags(self):
        spare = self.cal / 'extra'
        make_post(spare, 'fuori', caption='Artista @artista_vero')
        folder = spare / 'fuori'
        (folder / 'tag-instagram.json').write_text(json.dumps([
            {'slide': 2, 'username': 'artista_vero', 'x': 0.5, 'y': 0.65}]), encoding='utf-8')
        draft = self.service.import_folder(folder)['id']
        detail = self.ok('post', ref=draft)
        self.fails('approve', 'Aggiorna l.app', draft_id=draft,
                   phrase='APPROVO ' + draft, seen_digest=detail['digest'])

    def test_ordinary_posts_fill_the_queue_but_christmas_keeps_its_date(self):
        self.seed(4)
        christmas = self.ok('post', ref='04')
        self.service.store.tags_set(christmas['draft_id'], {'title': 'Merry Christmas'})
        christmas = self.ok('post', ref='04')
        self.assertTrue(christmas['fixed_date'])
        original_christmas = christmas['planned_at']
        self.ok('approve', draft_id=christmas['draft_id'], seen_digest=christmas['digest'], fixed_date=True)
        ordinary = self.ok('post', ref='03')
        self.ok('approve', draft_id=ordinary['draft_id'], seen_digest=ordinary['digest'], fixed_date=False)
        another = self.ok('post', ref='02')
        self.ok('approve', draft_id=another['draft_id'], seen_digest=another['digest'], fixed_date=False)
        times = self.times()
        self.assertEqual(times['04'], original_christmas)
        self.assertTrue(times['03'] < times['02'] < times['04'])
        jobs = [job for job in self.ok('queue')['jobs'] if job['status'] == 'scheduled']
        self.assertEqual(len({job['publish_at'] for job in jobs}), 3)

    def test_manually_changing_a_date_marks_it_fixed(self):
        self.seed(1)
        self.assertFalse(self.ok('post', ref='01')['fixed_date'])
        self.ok('plan_set', key='01', when=f'{day(30)}T09:30')
        self.assertTrue(self.ok('post', ref='01')['fixed_date'])

    def test_loose_draft_is_added_to_the_calendar_and_queued(self):
        self.seed(1)
        spare = self.cal / 'extra'
        make_post(spare, 'fuori', caption='Solo bozza')
        self.service.import_folder(spare / 'fuori')
        detail = self.ok('post', ref=self.ok('plan')['loose'][0]['draft_id'])
        result = self.ok('approve', draft_id=detail['draft_id'], seen_digest=detail['digest'], fixed_date=False)
        self.assertEqual(result['queued'], [result['key']])
        self.assertEqual(self.ok('post', ref=result['key'])['state'], 'scheduled')

    def test_loose_draft_can_be_given_a_fixed_date_before_approval(self):
        self.seed(1)
        spare = self.cal / 'extra'
        make_post(spare, 'fuori', caption='Solo bozza')
        draft = self.service.import_folder(spare / 'fuori')['id']
        self.assertTrue(self.ok('post', ref=draft)['can_set_date'])
        result = self.ok('plan_add', draft_id=draft, when=f'{day(30)}T09:30')
        detail = self.ok('post', ref=draft)
        self.assertEqual(detail['key'], result['key'])
        self.assertTrue(detail['fixed_date'])
        self.assertEqual(detail['planned_at'][:16], f'{day(30)}T09:30')

    def test_fixed_post_does_not_collide_with_an_existing_job(self):
        self.seed(2)
        self.approve('01')
        time = self.service.store.plan_get('01')['planned_at']
        self.service.store.plan_set_time('02', time)
        result = self.approve('02')
        self.assertEqual(result['queued'], [])
        self.assertIn('già occupato', result['messages'][0])
        self.assertEqual(self.states()['02'], 'approved')

    def test_explicit_artist_tags_are_shown_and_bound_to_approval(self):
        spare = self.cal / 'extra'
        make_post(spare, 'fuori', caption='Artista @artista_vero')
        folder = spare / 'fuori'
        tags = [{'slide': 2, 'username': 'artista_vero', 'x': 0.5, 'y': 0.65}]
        (folder / 'tag-instagram.json').write_text(json.dumps(tags), encoding='utf-8')
        draft = self.service.import_folder(folder)['id']
        detail = self.ok('post', ref=draft)
        self.assertEqual(detail['user_tags'], tags)
        self.ok('approve', draft_id=draft, seen_digest=detail['digest'], queue=False)
        manifest_path = Path(self.service.store.record(draft)['manifest_path'])
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        manifest['user_tags'][0]['username'] = 'un_altro'
        manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'non approvata'):
            self.service.store.ensure_approved(draft)

    def test_publication_passes_only_the_reviewed_artist_tags_to_meta(self):
        spare = self.cal / 'extra'
        make_post(spare, 'fuori', caption='Artista @artista_vero')
        folder = spare / 'fuori'
        tags = [{'slide': 2, 'username': 'artista_vero', 'x': 0.5, 'y': 0.65}]
        (folder / 'tag-instagram.json').write_text(json.dumps(tags), encoding='utf-8')
        draft = self.service.import_folder(folder)['id']
        seen = self.ok('post', ref=draft)
        self.ok('approve', draft_id=draft, seen_digest=seen['digest'], queue=False)
        sent = []
        class FakeMeta:
            def check_identity(self): return {'username': 'repertica_demo'}
            def publish_carousel(self, urls, caption, user_tags=None):
                sent.append(user_tags)
                return '1234567890'
        self.service.meta_factory = lambda _: FakeMeta()
        self.service.publish(draft)
        self.assertEqual(sent, [tags])

    def test_what_was_approved_is_what_the_owner_saw(self):
        self.seed(1)
        seen = self.ok('post', ref='01')
        self.ok('set_caption', draft_id=seen['draft_id'], caption='Cambiata dopo che l\'hai guardata #repertica')
        self.fails('approve', 'è cambiato mentre lo guardavi', draft_id=seen['draft_id'],
                   seen_digest=seen['digest'])
        self.fails('approve', 'è cambiato', draft_id=seen['draft_id'], seen_digest='')
        self.assertEqual(self.states()['01'], 'to_approve')

    def test_a_blocked_post_cannot_be_approved(self):
        self.seed(1, caption='Da chiudere [FINAL] #repertica')
        detail = self.ok('post', ref='01')
        self.assertEqual(detail['state'], 'blocked')
        self.fails('approve', 'bloccata', draft_id=detail['draft_id'],
                   seen_digest=detail['digest'])

    def test_approving_without_queue_leaves_the_post_approved_only(self):
        self.seed(1)
        self.assertEqual(self.approve('01', queue=False)['queued'], [])
        self.assertEqual(self.states()['01'], 'approved')
        queue = self.ok('queue')
        self.assertEqual(queue['approved_not_queued'], ['01'])
        result = self.ok('queue_post', key='01')
        self.assertEqual(result['queued'], ['01'])
        self.assertEqual(self.states()['01'], 'scheduled')

    def test_cancelling_the_queue_entry_stops_the_post_without_losing_the_approval(self):
        self.seed(1)
        self.approve('01')
        job = next(j for j in self.ok('queue')['jobs'] if j['status'] == 'scheduled')
        self.assertEqual((job['key'], job['title']), ('01', 'Descrizione 1 #repertica'))
        self.ok('cancel_job', job_id=job['id'])
        self.assertEqual(self.states()['01'], 'approved')
        self.assertEqual(self.ok('queue')['approved_not_queued'], ['01'])
        self.assertEqual(self.posted, [])                                       # nothing went to Instagram

    def test_a_post_whose_time_has_passed_can_still_get_a_new_date(self):
        self.seed(2)
        past = (datetime.now().astimezone() - timedelta(hours=3)).isoformat()
        self.service.store.plan_set_time('01', past)
        detail = self.ok('post', ref='01')
        self.assertTrue(detail['past'])
        self.assertFalse(detail['can_move'])                                  # no dragging into a slot that is gone
        self.assertTrue(detail['can_set_date'])                               # but a new time can be chosen
        self.ok('plan_set', key='01', when=f'{day(20)}T10:00')
        detail = self.ok('post', ref='01')
        self.assertFalse(detail['past'])
        self.assertTrue(detail['can_move'])

    def test_a_published_post_keeps_its_date(self):
        self.seed(1)
        self.approve('01', queue=False)
        self.service.publish(self.ok('post', ref='01')['draft_id'])
        self.assertFalse(self.ok('post', ref='01')['can_set_date'])
        self.fails('plan_set', 'già pubblicato', key='01', when=f'{day(20)}T10:00')

    def test_refusals_to_queue_speak_in_the_apps_words_not_the_terminals(self):
        self.seed(2)
        self.service.store.plan_set_time('01', (datetime.now().astimezone() - timedelta(hours=1)).isoformat())
        result = self.approve('01')
        self.assertEqual(result['queued'], [])
        self.assertEqual(result['messages'], ['L\'orario previsto è già passato: scegli una nuova data e ora, poi mettilo in coda.'])
        self.assertEqual(self.states()['01'], 'approved')
        self.ok('plan_set', key='01', when=f'{day(20)}T10:00')
        self.assertEqual(self.ok('queue_post', key='01')['queued'], ['01'])
        self.service.settings = replace(self.service.settings, r2_bucket='')
        self.approve('02', queue=False)
        message = self.ok('queue_post', key='02')['messages'][0]
        self.assertIn('Impostazioni', message)
        self.assertNotIn('Collega-', message)                                 # no script names, no command lines

    def test_nothing_in_the_bridge_ever_publishes(self):
        self.seed(2)
        self.approve('01')
        self.approve('02')
        self.ok('plan_move', key='02', target_key='01')
        self.assertEqual(self.posted, [])

    def test_importing_the_calendar_from_the_app(self):
        self.seed(1)
        make_post(self.cal, f'02_{day(9)}_nuovo', caption='Nuovo dal calendario #repertica')
        self.fails('import_calendar', r'orario fisso \(HH:MM\)', root=str(self.cal))      # no hours in the calendar file
        result = self.ok('import_calendar', root=str(self.cal), post_time='18:00')
        self.assertEqual(result['summary']['counts'], {'unchanged': 1, 'imported': 1})
        self.assertEqual(sorted(self.states()), ['01', '02'])
        self.fails('import_calendar', 'non esiste', root=str(self.cal / 'manca'))


class TestProtocol(BridgeCase):
    def test_unknown_methods_and_bad_parameters_are_sentences_for_the_owner(self):
        self.fails('nope', 'sconosciuto')
        self.fails('post', 'Parametri non validi')                          # ref missing
        self.fails('hello', 'Parametri non validi', extra=1)
        reply = self.bridge.handle({'id': 5, 'method': '__class__'})
        self.assertFalse(reply['ok'])
        self.assertEqual(self.bridge.handle([1, 2])['error']['kind'], 'user')

    def test_a_bug_is_reported_as_internal_with_the_request_id(self):
        with mock.patch.object(Bridge, 'do_hello', side_effect=RuntimeError('boom')), \
                contextlib.redirect_stderr(io.StringIO()) as log:
            reply = self.bridge.handle({'id': 9, 'method': 'hello'})
        self.assertEqual((reply['id'], reply['ok'], reply['error']['kind']), (9, False, 'internal'))
        self.assertIn('boom', reply['error']['message'])
        self.assertIn('Traceback', log.getvalue())

    def test_serve_answers_line_by_line_and_survives_garbage(self):
        self.seed(1)
        self.ok('set_caption', draft_id=self.ok('post', ref='01')['draft_id'], caption='Caffè e arte 🎨 #repertica')
        lines = [{'id': 1, 'method': 'hello'}, '', 'not json', {'id': 2, 'method': 'nope'},
                 {'id': 3, 'method': 'post', 'params': {'ref': '01'}}]
        raw = '\n'.join(x if isinstance(x, str) else json.dumps(x) for x in lines) + '\n'
        out = io.BytesIO()
        serve(self.service, io.BytesIO(raw.encode('utf-8')), out)
        replies = [json.loads(x) for x in out.getvalue().decode('utf-8').splitlines()]
        self.assertEqual([r['id'] for r in replies], [1, None, 2, 3])
        self.assertEqual(replies[0]['result']['protocol'], 1)
        self.assertEqual(replies[1]['error']['kind'], 'user')
        self.assertEqual(replies[2]['error']['kind'], 'user')
        self.assertEqual(replies[3]['result']['caption'], 'Caffè e arte 🎨 #repertica')

    def test_a_stray_print_never_corrupts_the_answers(self):
        out = io.BytesIO()
        noisy = lambda self_: print('rumore di una libreria') or {'ok': True}
        with mock.patch.object(Bridge, 'do_hello', noisy), contextlib.redirect_stderr(io.StringIO()) as log:
            serve(self.service, io.BytesIO(b'{"id": 1, "method": "hello"}\n'), out)
        self.assertEqual(json.loads(out.getvalue()), {'id': 1, 'ok': True, 'result': {'ok': True}})
        self.assertIn('rumore', log.getvalue())

    def test_the_real_process_speaks_utf8_whatever_the_console_encoding(self):
        self.seed(1)
        self.ok('set_caption', draft_id=self.ok('post', ref='01')['draft_id'], caption='Perché l\'arte è così 🎨 #repertica')
        env = {**os.environ, 'REPERTICA_DATA_DIR': self._data.name, 'PYTHONPATH': str(SRC),
               'PYTHONIOENCODING': 'cp1252', 'PYTHONUTF8': '0'}
        for name in ('IG_ACCESS_TOKEN', 'IG_USER_ID', 'IG_EXPECTED_USERNAME', 'R2_ACCOUNT_ID', 'R2_ACCESS_KEY_ID',
                     'R2_SECRET_ACCESS_KEY', 'R2_BUCKET', 'R2_PUBLIC_BASE_URL'):
            env[name] = ''
        requests = [{'id': 1, 'method': 'hello'}, {'id': 2, 'method': 'post', 'params': {'ref': '01'}}]
        started = time.monotonic()
        done = subprocess.run([sys.executable, '-m', 'repertica_instagram', 'gui-bridge'], env=env, timeout=90,
                              input=''.join(json.dumps(r) + '\n' for r in requests).encode('utf-8'),
                              capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr.decode('utf-8', 'replace'))
        replies = [json.loads(x) for x in done.stdout.decode('utf-8').splitlines()]
        self.assertEqual([r['id'] for r in replies], [1, 2])
        self.assertFalse(replies[0]['result']['instagram_ready'])
        self.assertEqual(replies[1]['result']['caption'], 'Perché l\'arte è così 🎨 #repertica')
        self.assertLess(time.monotonic() - started, 60)


class TestThumbnails(unittest.TestCase):
    def test_a_thumbnail_is_small_reused_and_never_touches_the_original(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'slide-01.jpg'
            Image.new('RGB', (1080, 1350), '#A85E49').save(source, 'JPEG')
            original = source.read_bytes()
            target = thumb_path(Path(folder), 'abc123')
            made = ensure_thumb(source, target)
            self.assertEqual(made, target)
            with Image.open(made) as thumb:
                self.assertEqual(thumb.width, THUMB_WIDTH)
                self.assertEqual(thumb.height, round(THUMB_WIDTH * 1350 / 1080))
            stamp = made.stat().st_mtime_ns
            ensure_thumb(source, target)
            self.assertEqual(made.stat().st_mtime_ns, stamp)                # reused, not made again
            self.assertEqual(source.read_bytes(), original)
            self.assertEqual(list(target.parent.glob('*.tmp')), [])

    def test_a_damaged_slide_means_no_cover_not_a_failed_screen(self):
        with tempfile.TemporaryDirectory() as folder:
            service, _ = ready_service(folder)
            broken = Path(folder) / 'rotta.jpg'
            broken.write_bytes(b'not an image')
            bridge = Bridge(service)
            self.assertIsNone(bridge._thumb('d1', str(broken)))
            self.assertIsNone(bridge._thumb('d1', str(Path(folder) / 'manca.jpg')))
            self.assertIsNone(bridge._thumb('d1', None))


class TestGridCovers(BridgeCase):
    """The profile preview asks for bigger covers, a batch at a time."""

    def ids(self):
        return [e['draft_id'] for e in self.ok('plan')['entries']]

    def test_grid_covers_are_sharper_than_list_covers_and_made_only_once(self):
        self.seed(3, size=(1080, 1350))
        ids = self.ids()
        first = self.ok('grid_thumbs', draft_ids=ids)['thumbs']
        self.assertEqual(list(first), ids)
        for path in first.values():
            with Image.open(path) as cover:
                self.assertEqual((cover.width, cover.height), (GRID_WIDTH, round(GRID_WIDTH * 1350 / 1080)))
            self.assertTrue(path.endswith(f'-{GRID_WIDTH}.jpg'))
        stamps = {path: Path(path).stat().st_mtime_ns for path in first.values()}
        again = self.ok('grid_thumbs', draft_ids=ids)['thumbs']
        self.assertEqual(again, first)
        self.assertEqual({path: Path(path).stat().st_mtime_ns for path in again.values()}, stamps)    # reused
        for entry in self.ok('plan')['entries']:                        # the list covers stay separate and small
            self.assertNotEqual(entry['thumb'], first[entry['draft_id']])
            with Image.open(entry['thumb']) as cover:
                self.assertEqual(cover.width, THUMB_WIDTH)

    def test_unknown_drafts_and_broken_slides_have_no_cover_and_repeats_collapse(self):
        self.seed(2, size=(1080, 1350))
        ids = self.ids()
        Path(self.service.store.get(ids[1])['manifest']['images'][0]).write_bytes(b'not an image')
        result = self.ok('grid_thumbs', draft_ids=[ids[0], 'non-esiste', ids[1], ids[0]])['thumbs']
        self.assertEqual(list(result), [ids[0], 'non-esiste', ids[1]])
        self.assertTrue(Path(result[ids[0]]).is_file())
        self.assertIsNone(result['non-esiste'])
        self.assertIsNone(result[ids[1]])

    def test_a_bad_request_is_a_sentence_not_a_crash(self):
        self.fails('grid_thumbs', 'non valido', draft_ids='abc')
        self.fails('grid_thumbs', 'non valido', draft_ids=[1, 2])
        self.fails('grid_thumbs', 'Al massimo', draft_ids=[f'd{n}' for n in range(121)])


if __name__ == '__main__':
    unittest.main()
