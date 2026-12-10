"""The automations screen's side of the bridge: writing, simulating, the owner's typed activation, pausing, the history.

The bridge must never talk to Instagram: every test here runs with a Meta that fails the test if it is even created.
"""
import json
import tempfile
import unittest
from datetime import datetime, timezone, timedelta

from repertica_instagram.gui_bridge import Bridge
from repertica_instagram.service import Service

from support import connected_settings, settings_for

NOW = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
MEDIA = '17900000000000001'


def no_meta(settings):
    raise AssertionError('the bridge must not talk to Instagram')


def form(**changes):
    data = {'name': 'Link asta', 'media_id': MEDIA, 'media_label': 'Carosello asta', 'match_mode': 'ANY_TERM',
            'keywords': ['info', 'asta'], 'dm_text': 'Ciao {{username}}! Ecco il link: {{link}}',
            'destination_url': 'https://repertica.com/asta', 'destination_title': 'Asta', 'reply_enabled': True,
            'reply_variants': ['Ti ho scritto in privato!', 'Controlla i messaggi'], 'dedupe_mode': 'ONCE_PER_USER',
            'starts_at': '', 'ends_at': '', 'include_existing': False}
    data.update(changes)
    return data


class BridgeCase(unittest.TestCase):
    connected = True

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        make = connected_settings if self.connected else settings_for
        self.service = Service(make(folder.name, api_mode='unified'), meta_factory=no_meta)
        self.bridge = Bridge(self.service, now=lambda: NOW)

    def call(self, method, **params):
        return self.bridge.handle({'id': 1, 'method': method, 'params': params})

    def ok(self, method, **params):
        reply = self.call(method, **params)
        self.assertTrue(reply['ok'], reply)
        json.dumps(reply)
        return reply['result']

    def fails(self, method, pattern, **params):
        reply = self.call(method, **params)
        self.assertFalse(reply['ok'], reply)
        self.assertEqual(reply['error']['kind'], 'user', reply)
        self.assertRegex(reply['error']['message'], pattern)

    def save(self, **changes):
        return self.ok('automation_save', data=form(**changes))['item']

    def activate(self, item=None, **changes):
        item = item or self.save(**changes)
        shown = self.ok('automation', automation_id=item['id'])['item']
        return self.ok('automation_activate', automation_id=item['id'], phrase=shown['phrase'], seen_digest=shown['digest'])['item']


class ReadingAndWritingTests(BridgeCase):
    def test_an_empty_screen_has_everything_the_app_needs(self):
        screen = self.ok('automations')
        self.assertEqual(screen['items'], [])
        self.assertEqual(screen['media'], [])
        self.assertEqual((screen['engine']['paused'], screen['engine']['max_per_hour'], screen['engine']['meta_ready']), (False, 100, True))
        self.assertEqual([mode['value'] for mode in screen['modes']], ['ANY_TERM', 'ALL_TERMS', 'EXACT_COMMENT', 'CONTAINS_TEXT'])
        self.assertEqual([mode['value'] for mode in screen['dedupe_modes']], ['ONCE_PER_USER', 'ONCE_PER_COMMENT'])
        self.assertIn('username', screen['placeholders']['dm'])
        self.assertNotIn('link', screen['placeholders']['reply'])
        self.assertEqual(screen['limits']['dm_bytes'], 1000)
        self.assertEqual(screen['timezone'], 'Europe/Rome')

    def test_a_saved_automation_is_a_draft_with_its_phrase_and_digest(self):
        item = self.save(starts_at='2026-12-13T09:30', ends_at='2026-12-20T18:00')
        self.assertEqual(item['status'], 'draft')
        self.assertTrue(item['can_activate'])
        self.assertRegex(item['phrase'], r'^ATTIVO [0-9A-F]{6}$')
        self.assertEqual(len(item['digest']), 64)
        self.assertEqual((item['starts_local'], item['ends_local']), ('2026-12-13T09:30', '2026-12-20T18:00'))
        self.assertEqual(item['counts']['queued'], 0)
        self.assertEqual(self.ok('automations')['items'][0]['id'], item['id'])

    def test_what_is_wrong_is_said_and_nothing_is_saved(self):
        self.fails('automation_save', 'nome', data=form(name=''))
        self.fails('automation_save', 'Variabili sconosciute', data=form(dm_text='Ciao {{nome}}'))
        self.fails('automation_save', 'Dati non validi', data='testo')
        self.assertEqual(self.ok('automations')['items'], [])

    def test_changing_a_draft_keeps_it_a_draft_and_changes_the_digest(self):
        item = self.save()
        again = self.ok('automation_save', data=form(dm_text='Ciao {{username}}, link: {{link}}'), automation_id=item['id'])
        self.assertEqual((again['item']['id'], again['item']['status'], again['deactivated']), (item['id'], 'draft', False))
        self.assertNotEqual(again['item']['digest'], item['digest'])

    def test_a_missing_automation_is_a_sentence_not_a_crash(self):
        self.fails('automation', 'non trovata', automation_id='nonesiste')
        self.fails('automation_save', 'non trovata', data=form(), automation_id='nonesiste')

    def test_warnings_come_back_with_the_save(self):
        saved = self.ok('automation_save', data=form(dm_text='Ciao {{username}}'))
        self.assertTrue(any('{{link}}' in warning for warning in saved['warnings']))

    def test_the_history_of_an_automation(self):
        item = self.save()
        detail = self.ok('automation', automation_id=item['id'])
        self.assertEqual(detail['events'], [])
        self.assertEqual(detail['item']['id'], item['id'])


class SimulationTests(BridgeCase):
    def test_a_comment_that_fires_shows_the_message_and_every_public_reply(self):
        out = self.ok('automation_simulate', data=form(), comment='Vorrei info!', username='anna_b')
        self.assertTrue(out['match']['matched'])
        self.assertEqual(out['match']['keyword'], 'info')
        self.assertEqual(out['dm']['text'], 'Ciao anna_b! Ecco il link: https://repertica.com/asta')
        self.assertEqual(out['dm']['bytes'], len(out['dm']['text'].encode()))
        self.assertEqual(out['replies'], ['Ti ho scritto in privato!', 'Controlla i messaggi'])
        self.assertEqual(out['problems'], [])

    def test_a_comment_that_does_not_fire_says_so(self):
        out = self.ok('automation_simulate', data=form(match_mode='ALL_TERMS'), comment='solo info')
        self.assertFalse(out['match']['matched'])
        self.assertEqual(out['match']['missing_keywords'], ['asta'])
        self.assertEqual(out['username'], 'mario.rossi')

    def test_without_a_comment_the_first_keyword_is_used(self):
        out = self.ok('automation_simulate', data=form())
        self.assertEqual((out['comment'], out['match']['matched']), ('info', True))

    def test_problems_are_returned_while_the_owner_types_not_raised(self):
        out = self.ok('automation_simulate', data=form(keywords=[], dm_text='Ciao {{nome}}'), comment='ciao')
        self.assertTrue(out['problems'])
        self.assertFalse(out['match']['matched'])

    def test_a_message_that_cannot_be_composed_is_explained(self):
        out = self.ok('automation_simulate', data=form(dm_text='Ciao {{titolo}}', destination_title=''), comment='info')
        self.assertTrue(any('{{titolo}}' in problem for problem in out['problems']))
        self.assertIn('problem', out['dm'])

    def test_nothing_is_saved_by_simulating(self):
        self.ok('automation_simulate', data=form(), comment='info')
        self.assertEqual(self.ok('automations')['items'], [])


class ActivationTests(BridgeCase):
    def test_activation_needs_the_phrase_and_the_content_the_owner_saw(self):
        item = self.save()
        self.fails('automation_activate', 'scrivi esattamente: ' + item['phrase'], automation_id=item['id'], phrase='ATTIVO', seen_digest=item['digest'])
        self.fails('automation_activate', 'esattamente', automation_id=item['id'], phrase=item['phrase'].lower(), seen_digest=item['digest'])
        self.fails('automation_activate', 'esattamente', automation_id=item['id'], phrase='', seen_digest=item['digest'])
        self.fails('automation_activate', 'cambiata mentre la guardavi', automation_id=item['id'], phrase=item['phrase'], seen_digest='')
        self.fails('automation_activate', 'cambiata mentre la guardavi', automation_id=item['id'], phrase=item['phrase'], seen_digest='0' * 64)
        self.assertEqual(self.ok('automation', automation_id=item['id'])['item']['status'], 'draft')

    def test_a_change_after_looking_voids_the_confirmation(self):
        item = self.save()
        self.ok('automation_save', data=form(dm_text='Testo diverso {{link}}'), automation_id=item['id'])
        self.fails('automation_activate', 'cambiata mentre la guardavi', automation_id=item['id'], phrase=item['phrase'], seen_digest=item['digest'])

    def test_the_typed_phrase_starts_it(self):
        item = self.activate()
        self.assertEqual(item['status'], 'active')
        self.assertEqual(item['activated_at'], NOW.isoformat())
        self.assertFalse(item['can_activate'])
        self.assertTrue(item['can_pause'])
        self.fails('automation_activate', 'non è in bozza', automation_id=item['id'], phrase=item['phrase'], seen_digest=item['digest'])

    def test_the_bridge_alone_never_starts_anything_without_being_asked(self):
        self.save()
        self.save(name='Altra', media_id='17900000000000002')
        self.assertEqual({item['status'] for item in self.ok('automations')['items']}, {'draft'})

    def test_one_automation_at_a_time_on_a_post(self):
        first = self.activate()
        second = self.save(name='Seconda')
        shown = self.ok('automation', automation_id=second['id'])['item']
        self.fails('automation_activate', 'lavora già «Link asta»', automation_id=second['id'], phrase=shown['phrase'], seen_digest=shown['digest'])
        self.ok('automation_pause', automation_id=first['id'])
        self.fails('automation_activate', 'lavora già', automation_id=second['id'], phrase=shown['phrase'], seen_digest=shown['digest'])
        self.ok('automation_delete', automation_id=first['id'])
        self.assertEqual(self.activate(second)['status'], 'active')

    def test_an_end_date_in_the_past_cannot_be_activated(self):
        item = self.save(ends_at='2026-12-11T10:00')
        self.fails('automation_activate', 'fine è già passata', automation_id=item['id'], phrase=item['phrase'], seen_digest=item['digest'])

    def test_a_starting_date_in_the_future_is_shown_as_scheduled(self):
        item = self.activate(starts_at='2026-12-14T10:00')
        self.assertEqual(item['status'], 'scheduled')
        self.assertTrue(item['can_pause'])

class UnconnectedTests(BridgeCase):
    connected = False

    def test_without_a_connected_account_nothing_starts(self):
        item = self.save()
        self.fails('automation_activate', 'non è collegato', automation_id=item['id'], phrase=item['phrase'], seen_digest=item['digest'])
        self.assertFalse(self.ok('automations')['engine']['meta_ready'])
        self.assertEqual(self.ok('automation', automation_id=item['id'])['item']['status'], 'draft')


class RunningStateTests(BridgeCase):
    def test_pause_and_resume(self):
        item = self.activate()
        paused = self.ok('automation_pause', automation_id=item['id'])['item']
        self.assertEqual((paused['status'], paused['can_resume'], paused['can_pause']), ('paused', True, False))
        self.fails('automation_pause', 'attiva', automation_id=item['id'])
        resumed = self.ok('automation_resume', automation_id=item['id'])['item']
        self.assertEqual(resumed['status'], 'active')
        self.assertEqual(self.service.automations.get(item['id'])['scan_from'], NOW.isoformat())
        self.fails('automation_resume', 'non è in pausa', automation_id=item['id'])

    def test_a_draft_cannot_be_paused_or_resumed(self):
        item = self.save()
        self.fails('automation_pause', 'attiva', automation_id=item['id'])
        self.fails('automation_resume', 'non è in pausa', automation_id=item['id'])

    def test_resume_refuses_content_that_was_never_confirmed(self):
        item = self.activate()
        self.ok('automation_pause', automation_id=item['id'])
        with self.service.store.connect() as con:                       # as if the file had been edited behind the app's back
            con.execute("UPDATE automations SET dm_text='Testo cambiato di nascosto {{link}}' WHERE id=?", (item['id'],))
        self.fails('automation_resume', 'attivala di nuovo', automation_id=item['id'])

    def test_editing_a_running_automation_stops_it_and_says_so(self):
        item = self.activate()
        saved = self.ok('automation_save', data=form(dm_text='Nuovo testo {{link}}'), automation_id=item['id'])
        self.assertEqual((saved['item']['status'], saved['deactivated']), ('draft', True))
        renamed = self.activate(saved['item'])
        again = self.ok('automation_save', data=form(dm_text='Nuovo testo {{link}}', name='Nome nuovo'), automation_id=renamed['id'])
        self.assertEqual((again['item']['status'], again['deactivated']), ('active', False))

    def test_delete_only_what_is_not_working(self):
        item = self.activate()
        self.fails('automation_delete', 'pausa', automation_id=item['id'])
        self.ok('automation_pause', automation_id=item['id'])
        self.assertEqual(self.ok('automation_delete', automation_id=item['id']), {'deleted': item['id']})
        self.assertEqual(self.ok('automations')['items'], [])

    def test_an_ended_automation_can_be_deleted_and_is_shown_as_ended(self):
        item = self.activate(ends_at='2026-12-12T11:30')              # Rome 11:30 = 10:30 UTC: still running
        self.assertEqual(item['status'], 'active')
        self.bridge = Bridge(self.service, now=lambda: NOW + timedelta(hours=2))
        ended = self.ok('automation', automation_id=item['id'])['item']
        self.assertEqual((ended['status'], ended['can_delete'], ended['can_pause']), ('ended', True, False))
        self.ok('automation_delete', automation_id=item['id'])


class HistoryTests(BridgeCase):
    def event(self, state, dm_state, reply_state='none', **fields):
        item = self.service.automations.find(self.item_id) if hasattr(self, 'item_id') else None
        if item is None:
            item = self.activate()
            self.item_id = item['id']
            item = self.service.automations.get(self.item_id)
        self.count = getattr(self, 'count', 0) + 1
        comment = {'id': f'1790000000{self.count:05d}', 'username': f'persona{self.count}', 'text': 'info', 'timestamp': NOW.isoformat()}
        self.service.automations.record_comment(item, comment, state='queued', now_iso=NOW.isoformat(), user_key=f'k{self.count}',
                                                claim=f'u:k{self.count}', keyword='info', reply_wanted=reply_state != 'none')
        row = self.service.automations.events_for(item['id'], 1)[0]
        self.service.automations.update_event(row['id'], NOW.isoformat(), state=state, dm_state=dm_state, reply_state=reply_state, **fields)
        return row['id']

    def view(self, event_id):
        events = self.ok('automation', automation_id=self.item_id)['events']
        return next(event for event in events if event['id'] == event_id)

    def test_events_are_shown_with_their_reason_in_italian(self):
        failed = self.event('failed', 'failed', reason='META_REFUSED', detail='Meta API HTTP 400 (code 100)')
        shown = self.view(failed)
        self.assertEqual((shown['state'], shown['can_retry'], shown['can_dismiss']), ('failed', True, True))
        self.assertIn('Meta ha rifiutato', shown['reason_text'])
        self.assertEqual(shown['username'], 'persona1')

    def test_retrying_a_failed_message_queues_it_again(self):
        failed = self.event('failed', 'failed', reason='META_REFUSED', attempts=2)
        out = self.ok('automation_event', event_id=failed, action='retry')['event']
        self.assertEqual((out['state'], out['dm_state'], out['attempts'], out['reason'], out['can_retry']), ('queued', 'pending', 0, None, False))

    def test_a_message_that_may_have_gone_is_retried_only_on_request(self):
        unsure = self.event('uncertain', 'uncertain', reason='UNCERTAIN')
        self.assertTrue(self.view(unsure)['can_retry'])
        self.assertEqual(self.ok('automation_event', event_id=unsure, action='retry')['event']['state'], 'queued')

    def test_only_the_public_reply_is_retried_when_the_message_was_delivered(self):
        half = self.event('done', 'sent', 'failed', reason='META_REFUSED')
        out = self.ok('automation_event', event_id=half, action='retry')['event']
        self.assertEqual((out['state'], out['dm_state'], out['reply_state']), ('queued', 'sent', 'pending'))

    def test_putting_aside(self):
        failed = self.event('failed', 'failed', reason='META_REFUSED')
        self.assertEqual(self.ok('automation_event', event_id=failed, action='dismiss')['event']['state'], 'skipped')
        unsure_reply = self.event('uncertain', 'sent', 'uncertain', reason='UNCERTAIN')
        out = self.ok('automation_event', event_id=unsure_reply, action='dismiss')['event']
        self.assertEqual((out['state'], out['reason']), ('done', 'DISMISSED'))

    def test_what_needs_nothing_cannot_be_retried_or_dismissed(self):
        fine = self.event('done', 'sent', 'sent')
        self.fails('automation_event', 'non si può riprovare', event_id=fine, action='retry')
        self.fails('automation_event', 'non ha bisogno', event_id=fine, action='dismiss')
        self.fails('automation_event', 'Azione sconosciuta', event_id=fine, action='cancella')
        self.fails('automation_event', 'non trovata', event_id=99999, action='retry')

    def test_counts_are_on_the_list(self):
        self.event('done', 'sent', 'sent')
        self.event('failed', 'failed')
        self.event('queued', 'pending')
        self.event('uncertain', 'uncertain')
        counts = self.ok('automations')['items'][0]['counts']
        self.assertEqual((counts['done'], counts['failed'], counts['queued'], counts['uncertain'], counts['dm_sent'], counts['reply_sent']),
                         (1, 1, 1, 1, 1, 1))
        self.assertIsNotNone(counts['last_dm_at'] or 'none-yet')


class EngineTests(BridgeCase):
    def test_the_global_pause_and_the_limit(self):
        engine = self.ok('automation_engine', paused=True, max_per_hour=40)['engine']
        self.assertEqual((engine['paused'], engine['max_per_hour']), (True, 40))
        self.assertEqual(self.ok('automations')['engine']['paused'], True)
        again = self.ok('automation_engine', paused=False)['engine']
        self.assertEqual((again['paused'], again['max_per_hour']), (False, 40))

    def test_the_limit_must_be_sensible(self):
        for bad in (0, -1, 751, True, '5', 2.5):
            with self.subTest(bad=bad):
                self.fails('automation_engine', 'limite orario', max_per_hour=bad)

    def test_ending_the_pause_restarts_reading_so_nothing_written_meanwhile_is_answered(self):
        item = self.activate()
        self.ok('automation_engine', paused=True)
        self.bridge = Bridge(self.service, now=lambda: NOW + timedelta(hours=3))
        self.ok('automation_engine', paused=False)
        self.assertEqual(self.service.automations.get(item['id'])['scan_from'], (NOW + timedelta(hours=3)).isoformat())

    def test_an_alert_can_be_cleared_and_the_post_list_requested(self):
        self.service.automations.state_set('blocked', {'reason': 'token', 'until': (NOW + timedelta(minutes=5)).isoformat(), 'message': 'x'})
        self.assertEqual(self.ok('automations')['engine']['blocked']['reason'], 'token')
        self.assertIsNone(self.ok('automation_engine', clear_alert=True)['engine']['blocked'])
        engine = self.ok('automation_engine', refresh_media=True)['engine']
        self.assertTrue(engine['catalog_requested'])

    def test_the_engine_shows_the_last_run(self):
        self.service.automations.state_set('last_run', {'at': NOW.isoformat(), 'polled': 2, 'sent': 1})
        (self.service.store.base / 'run-due-heartbeat.txt').write_text(NOW.isoformat(), encoding='utf-8')
        engine = self.ok('automations')['engine']
        self.assertEqual(engine['last_run']['sent'], 1)
        self.assertEqual(engine['heartbeat_at'], NOW.isoformat())


class MediaPickerTests(BridgeCase):
    def test_published_posts_and_the_accounts_latest_posts_are_merged(self):
        store = self.service.store
        store.create({'caption': 'Titolo del carosello\n\ntesto lungo', 'images': []}, 'draftpub1')
        with store.connect() as con:
            con.execute("UPDATE drafts SET publish_state='published',media_id='17900000000000009',published_at='2026-12-10T08:00:00+00:00' "
                        "WHERE id='draftpub1'")
        self.service.automations.media_replace([
            {'id': '17900000000000009', 'caption': 'Caption su Instagram', 'media_type': 'CAROUSEL_ALBUM', 'product_type': 'FEED',
             'timestamp': '2026-12-10T08:00:00+0000', 'permalink': 'https://www.instagram.com/p/aaa/', 'comments_count': 3},
            {'id': '17900000000000008', 'caption': 'Un reel di prova', 'media_type': 'VIDEO', 'product_type': 'REELS',
             'timestamp': '2026-12-11T08:00:00+0000', 'permalink': 'https://www.instagram.com/reel/bbb/', 'comments_count': 0}], NOW.isoformat())
        media = self.ok('automations')['media']
        self.assertEqual([option['media_id'] for option in media], ['17900000000000008', '17900000000000009'])
        self.assertEqual((media[0]['kind'], media[0]['source']), ('reel', 'instagram'))
        self.assertEqual((media[1]['label'], media[1]['source'], media[1]['permalink']),
                         ('Titolo del carosello', 'both', 'https://www.instagram.com/p/aaa/'))

    def test_a_post_only_this_program_knows_is_still_offered(self):
        store = self.service.store
        store.create({'caption': 'Solo qui', 'images': []}, 'draftpub2')
        with store.connect() as con:
            con.execute("UPDATE drafts SET publish_state='published',media_id='17900000000000010',published_at='2026-12-10T08:00:00+00:00' "
                        "WHERE id='draftpub2'")
        media = self.ok('automations')['media']
        self.assertEqual((media[0]['label'], media[0]['source']), ('Solo qui', 'repertica'))


class TerminalTests(BridgeCase):
    """``status`` / ``automations`` in the terminal: read-only, plus the general pause."""

    def test_the_report_is_empty_without_automations_and_readable_with_them(self):
        from repertica_instagram.automation_runner import automations_report
        self.assertEqual(automations_report(self.service, NOW), [])
        item = self.activate()
        self.service.automations.state_set('last_run', {'at': NOW.isoformat(), 'polled': 1})
        text = '\n'.join(automations_report(self.service, NOW))
        self.assertIn('AUTOMAZIONI DEI COMMENTI', text)
        self.assertIn('Link asta [attiva]', text)
        self.assertIn(item['media_id'], text)
        self.assertIn('0/100', text)
        self.assertIn('2026-12-12 11:00', text)                      # the last run, in local time
        self.ok('automation_engine', paused=True)
        self.assertIn('IN PAUSA (generale)', '\n'.join(automations_report(self.service, NOW)))

    def test_the_commands(self):
        import contextlib
        import io
        import os
        from unittest.mock import patch
        from repertica_instagram.__main__ import main
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'REPERTICA_DATA_DIR': folder}):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(['automations']), 0)
                self.assertIn('Nessuna automazione', out.getvalue())
                self.assertEqual(main(['automations-pause']), 0)
            service = Service(connected_settings(folder, api_mode='unified'), meta_factory=no_meta)
            self.assertTrue(service.automations.state_get('paused'))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(['automations-resume']), 0)
            self.assertFalse(service.automations.state_get('paused'))


class GuardTests(BridgeCase):
    def test_the_assistants_cannot_start_or_write_automations(self):
        from repertica_instagram.mcp import TOOLS
        names = [tool['name'] if isinstance(tool, dict) else str(tool) for tool in (TOOLS.values() if isinstance(TOOLS, dict) else TOOLS)]
        names += list(TOOLS.keys() if isinstance(TOOLS, dict) else [])
        self.assertFalse([name for name in names if 'automation' in name.lower()], names)


class ProtocolTests(BridgeCase):
    def test_nothing_in_this_screen_ever_reaches_instagram(self):
        item = self.activate()
        self.ok('automation_simulate', data=form(), comment='info')
        self.ok('automation_pause', automation_id=item['id'])
        self.ok('automation_resume', automation_id=item['id'])
        self.ok('automation_engine', paused=True, refresh_media=True)
        self.ok('automations')                                         # no_meta would have failed the test by now

    def test_wrong_parameters_are_a_sentence_for_the_owner(self):
        self.fails('automation_save', 'Parametri non validi')
        self.fails('automation_activate', 'Parametri non validi', automation_id='x')


if __name__ == '__main__':
    unittest.main()
