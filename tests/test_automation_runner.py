"""The unattended runner of the comment automations, against a Meta stand-in.

What matters here: nobody is answered twice, an unknown outcome is never repeated, a refusal or a slow-down stops
the run without losing the queue, and nothing an automation does can get in the way of a publication.
"""
import random
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

from repertica_instagram import automation_runner
from repertica_instagram import automations as rules
from repertica_instagram.automation_runner import AutomationRunner
from repertica_instagram.meta import MetaError, MetaNetworkError
from repertica_instagram.service import Service

from support import connected_settings

ROME = ZoneInfo('Europe/Rome')
NOW = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)
ACTIVATED = NOW - timedelta(minutes=30)
MEDIA = '17900000000000001'


def iso(moment):
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def instagram_time(moment):
    return moment.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S+0000')


def definition(**changes):
    data = {'name': 'Link asta', 'media_id': MEDIA, 'media_label': 'Carosello asta', 'match_mode': 'ANY_TERM',
            'keywords': ['info'], 'dm_text': 'Ciao {{username}}! Ecco il link: {{link}}',
            'destination_url': 'https://repertica.com/asta', 'destination_title': 'Asta', 'reply_enabled': True,
            'reply_variants': ['Ti ho scritto in privato!', 'Controlla i messaggi', 'Fatto, guarda i DM'],
            'dedupe_mode': 'ONCE_PER_USER', 'starts_at': '', 'ends_at': '', 'include_existing': False}
    data.update(changes)
    return data


class World:
    """What Instagram "knows" and what was sent to it."""

    def __init__(self):
        self.comments = {}
        self.dms = []
        self.replies = []
        self.dm_script = []
        self.reply_script = []
        self.catalog = []
        self.catalog_error = None
        self.read_error = None
        self.calls = []
        self.on_dm = None


def fake_meta(world):
    class FakeMeta:
        def __init__(self, settings):
            self.settings = settings

        def list_comments(self, media_id, limit=50, after=None):
            world.calls.append(('list_comments', media_id, after))
            if world.read_error:
                raise world.read_error
            items = world.comments.get(media_id, [])
            start = int(after or 0)
            more = start + limit < len(items)
            return {'data': [dict(item) for item in items[start:start + limit]], 'next': str(start + limit) if more else None}

        def private_reply(self, comment_id, message):
            world.calls.append(('private_reply', comment_id))
            if world.on_dm:
                world.on_dm(comment_id)
            outcome = world.dm_script.pop(0) if world.dm_script else 'ok'
            if isinstance(outcome, BaseException):
                raise outcome
            world.dms.append((comment_id, message))
            return {'recipient_id': 'IGSID', 'message_id': f'mid.{len(world.dms)}'}

        def post_comment_reply(self, comment_id, message):
            world.calls.append(('post_comment_reply', comment_id))
            outcome = world.reply_script.pop(0) if world.reply_script else 'ok'
            if isinstance(outcome, BaseException):
                raise outcome
            world.replies.append((comment_id, message))
            return {'id': f'1790999{len(world.replies):05d}'}

        def media_catalog(self, limit=30):
            world.calls.append(('media_catalog',))
            if world.catalog_error:
                raise world.catalog_error
            return list(world.catalog)
    return FakeMeta


class RunnerCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name
        self.world = World()
        self.toasts = []
        self.service = Service(connected_settings(self.dir, api_mode='unified'), meta_factory=fake_meta(self.world),
                               notifier=lambda title, body: self.toasts.append((title, body)))
        self.store = self.service.automations
        self.runner = AutomationRunner(self.service, rng=random.Random(3), sleep=lambda seconds: None)
        self.counter = 0

    # --- helpers --------------------------------------------------------------------------------
    def automation(self, activate=True, **changes):
        clean, problems, _ = rules.validate_definition(definition(**changes), ROME)
        self.assertEqual(problems, [])
        item = self.store.create(clean, iso(ACTIVATED))
        if activate:
            item = self.store.activate(item['id'], rules.definition_digest(item), iso(ACTIVATED))
        return item

    def comment(self, text='info', minutes_ago=3, username='mario', user_id=None, media=MEDIA, cid=None, at=None):
        self.counter += 1
        cid = cid or f'179000000{self.counter:08d}'
        when = at or NOW - timedelta(minutes=minutes_ago)
        item = {'id': cid, 'text': text, 'timestamp': instagram_time(when), 'username': username,
                'user_id': user_id or f'IG{username}'}
        bucket = self.world.comments.setdefault(media, [])
        bucket.append(item)
        bucket.sort(key=lambda row: row['timestamp'], reverse=True)
        return cid

    def go(self, now=NOW, **kwargs):
        return self.runner.run(now, **kwargs)

    def events(self, automation, **filters):
        rows = self.store.events_for(automation['id'], 500)
        return [row for row in rows if all(row[key] == value for key, value in filters.items())]

    def only_event(self, automation):
        rows = self.events(automation)
        self.assertEqual(len(rows), 1, rows)
        return rows[0]


class AnsweringTests(RunnerCase):
    def test_without_automations_the_runner_costs_nothing(self):
        self.assertIsNone(self.go())
        self.assertEqual(self.world.calls, [])

    def test_without_a_connected_account_it_does_nothing(self):
        self.automation()
        self.service.settings = connected_settings(self.dir, access_token='', ig_user_id='')
        self.assertIsNone(self.go())
        self.assertEqual(self.world.calls, [])

    def test_a_matching_comment_gets_the_message_then_the_public_reply_once(self):
        automation = self.automation()
        mine = self.comment('Vorrei info!', 3, 'mario')
        self.comment('Bellissimo!', 4, 'anna')                                  # does not match: leaves no trace
        self.comment('info', 2, 'repertica')                                   # the account's own comment
        self.comment('info', 60, 'luigi')                                      # written before activation
        summary = self.go()
        self.assertEqual((summary['sent'], summary['replied'], summary['new'], summary['skipped']), (1, 1, 1, 1))
        self.assertEqual(self.world.dms, [(mine, 'Ciao mario! Ecco il link: https://repertica.com/asta')])
        self.assertEqual([c for c, _ in self.world.replies], [mine])
        self.assertIn(self.world.replies[0][1], automation['reply_variants'])
        done = self.events(automation, state='done')[0]
        self.assertEqual((done['dm_state'], done['reply_state'], done['username']), ('sent', 'sent', 'mario'))
        self.assertEqual(done['matched_keyword'], 'info')
        self.assertEqual(done['dm_message_id'], 'mid.1')
        own = self.events(automation, state='skipped')[0]
        self.assertEqual((own['reason'], own['username']), ('SELF_COMMENT', 'repertica'))
        self.assertEqual(len(self.events(automation)), 2)
        # The next pass finds the same comments and does nothing more.
        again = self.go(NOW + timedelta(minutes=5))
        self.assertEqual((again['sent'], again['replied'], again['new']), (0, 0, 0))
        self.assertEqual(len(self.world.dms), 1)
        self.assertEqual(len(self.world.replies), 1)

    def test_a_message_is_recorded_as_sending_before_it_is_sent(self):
        automation = self.automation()
        self.comment()
        seen = []
        self.world.on_dm = lambda comment_id: seen.append(self.only_event(automation).copy())
        self.go()
        self.assertEqual((seen[0]['state'], seen[0]['dm_state']), ('sending', 'sending'))
        self.assertEqual(seen[0]['dm_text'], 'Ciao mario! Ecco il link: https://repertica.com/asta')

    def test_the_public_reply_is_optional(self):
        automation = self.automation(reply_enabled=False, reply_variants=[])
        self.comment()
        self.go()
        self.assertEqual(len(self.world.dms), 1)
        self.assertEqual(self.world.replies, [])
        event = self.only_event(automation)
        self.assertEqual((event['state'], event['reply_state']), ('done', 'none'))

    def test_once_per_person_or_once_per_comment(self):
        person = self.automation(name='per persona')
        self.comment('info', 5, 'mario')
        self.comment('info ancora', 3, 'mario')
        self.go()
        self.assertEqual(len(self.world.dms), 1)
        duplicate = self.events(person, state='skipped')[0]
        self.assertEqual(duplicate['reason'], 'DUPLICATE_USER')

        other = AutomationRunner(self.service, rng=random.Random(1), sleep=lambda s: None)
        self.world.dms.clear()
        self.world.comments.clear()
        self.store.set_status(person['id'], 'paused', iso(NOW))
        per_comment = self.automation(name='per commento', dedupe_mode='ONCE_PER_COMMENT', media_id='17900000000000002')
        self.comment('info', 5, 'mario', media='17900000000000002')
        self.comment('info', 3, 'mario', media='17900000000000002')
        other.run(NOW + timedelta(minutes=1))
        self.assertEqual(len(self.world.dms), 2)
        self.assertEqual(len(self.events(per_comment, state='done')), 2)

    def test_a_person_without_an_id_is_told_apart_by_name(self):
        automation = self.automation()
        for name in ('Mario', 'mario'):
            self.counter += 1
            self.world.comments.setdefault(MEDIA, []).append(
                {'id': f'1790000009{self.counter:06d}', 'text': 'info', 'timestamp': instagram_time(NOW - timedelta(minutes=2)),
                 'username': name, 'user_id': None})
        self.go()
        self.assertEqual(len(self.world.dms), 1)
        self.assertEqual(len(self.events(automation, reason='DUPLICATE_USER')), 1)

    def test_nobody_is_answered_without_knowing_who_they_are(self):
        automation = self.automation()
        self.world.comments[MEDIA] = [{'id': '17900000099999', 'text': 'info', 'timestamp': instagram_time(NOW - timedelta(minutes=2)),
                                       'username': None, 'user_id': None}]
        self.go()
        self.assertEqual(self.world.dms, [])
        self.assertEqual(self.only_event(automation)['reason'], 'MISSING_USER')

    def test_a_missing_name_for_a_variable_is_skipped_with_the_reason(self):
        automation = self.automation(dedupe_mode='ONCE_PER_COMMENT')
        self.world.comments[MEDIA] = [{'id': '17900000099998', 'text': 'info', 'timestamp': instagram_time(NOW - timedelta(minutes=2)),
                                       'username': None, 'user_id': '777'}]
        self.go()
        event = self.only_event(automation)
        self.assertEqual((event['state'], event['reason']), ('skipped', 'NOT_RENDERABLE'))
        self.assertIn('{{username}}', event['detail'])
        self.assertEqual(self.world.dms, [])

    def test_old_comments_only_when_asked_and_never_beyond_meta_window(self):
        automation = self.automation(include_existing=True)
        two_days = self.comment('info', username='anna', at=NOW - timedelta(days=2))
        expiring = self.comment('info', username='bea', at=NOW - timedelta(days=6, hours=23, minutes=30))
        self.comment('info', username='carla', at=NOW - timedelta(days=9))          # before even the 7 days: not looked at
        self.go()
        self.assertEqual([c for c, _ in self.world.dms], [two_days])
        expired = self.events(automation, reason='WINDOW_EXPIRED')
        self.assertEqual([row['comment_id'] for row in expired], [expiring])
        self.assertEqual(len(self.events(automation)), 2)

    def test_a_comment_waiting_too_long_is_not_sent_at_the_last_minute(self):
        automation = self.automation(include_existing=True)
        self.comment('info', username='anna', at=NOW - timedelta(days=6, hours=22))
        self.world.dm_script = [MetaNetworkError('rete assente', before_send=True)]
        self.go()
        self.assertEqual(self.only_event(automation)['state'], 'queued')
        later = NOW + timedelta(hours=3)                                        # now more than 6 days 23 hours old
        self.go(later)
        event = self.only_event(automation)
        self.assertEqual((event['state'], event['reason']), ('skipped', 'WINDOW_EXPIRED'))
        self.assertEqual(self.world.dms, [])

    def test_only_the_window_of_the_automation_counts(self):
        automation = self.automation(starts_at='2026-12-12T10:30', ends_at='2026-12-12T20:00')      # Rome: 09:30-19:00 UTC
        self.comment('info', username='anna', at=datetime(2026, 12, 12, 9, 40, tzinfo=timezone.utc))
        self.go(datetime(2026, 12, 12, 9, 45, tzinfo=timezone.utc))
        self.assertEqual(len(self.world.dms), 1)
        self.comment('info', username='bea', at=datetime(2026, 12, 12, 19, 30, tzinfo=timezone.utc))
        self.go(datetime(2026, 12, 12, 19, 45, tzinfo=timezone.utc))
        self.assertEqual(len(self.world.dms), 1)                                # the automation had ended
        self.assertEqual(len(self.events(automation)), 1)

    def test_an_automation_not_yet_started_reads_nothing(self):
        self.automation(starts_at='2026-12-13T10:00')
        self.comment('info')
        self.go()
        self.assertFalse([call for call in self.world.calls if call[0] == 'list_comments'])

    def test_a_comment_waiting_when_the_automation_ends_is_not_answered(self):
        automation = self.automation(ends_at='2026-12-12T11:05')          # Rome: 10:05 UTC
        self.comment('info', username='anna')
        self.world.dm_script = [MetaNetworkError('rete assente', before_send=True)]
        self.go()
        self.assertEqual(self.only_event(automation)['state'], 'queued')
        self.go(NOW + timedelta(minutes=10))
        event = self.only_event(automation)
        self.assertEqual((event['state'], event['reason']), ('skipped', 'AUTOMATION_ENDED'))
        self.assertEqual(self.world.dms, [])


class RotationAndPagingTests(RunnerCase):
    def test_public_replies_rotate_and_the_state_is_kept(self):
        automation = self.automation()
        for name in ('anna', 'bea', 'carla'):
            self.comment('info', username=name)
        self.go()
        used = [text for _, text in self.world.replies]
        self.assertEqual(sorted(used), sorted(automation['reply_variants']))
        self.assertEqual(self.store.get(automation['id'])['reply_rotation']['bag'], [])
        self.comment('info', 1, 'dora')
        self.go(NOW + timedelta(minutes=2))
        self.assertEqual(len(self.world.replies), 4)
        self.assertNotEqual(self.world.replies[3][1], self.world.replies[2][1])

    def test_many_pages_are_read_until_the_start_of_the_window(self):
        automation = self.automation()
        for number in range(120):
            self.comment('bellissimo', username=f'u{number}', at=NOW - timedelta(minutes=1) - timedelta(seconds=number))
        self.comment('info', username='ultimo', at=NOW - timedelta(minutes=29))        # the oldest one in the window
        self.comment('info', username='troppo_vecchio', at=NOW - timedelta(minutes=45))
        self.go()
        pages = [call for call in self.world.calls if call[0] == 'list_comments']
        self.assertEqual(len(pages), 3)
        self.assertEqual([row['username'] for row in self.events(automation)], ['ultimo'])
        self.assertEqual(self.store.get(automation['id'])['scan_from'], iso(NOW - timedelta(minutes=15)))
        self.world.calls.clear()
        self.go(NOW + timedelta(minutes=5))
        self.assertEqual(len([call for call in self.world.calls if call[0] == 'list_comments']), 3)     # comments are still newer than the start

    def test_after_the_first_pass_only_the_recent_comments_are_read(self):
        self.automation()
        for number in range(120):
            self.comment('bellissimo', username=f'u{number}', at=NOW - timedelta(hours=2) - timedelta(seconds=number))
        self.go()
        self.world.calls.clear()
        self.go(NOW + timedelta(minutes=5))
        self.assertEqual(len([call for call in self.world.calls if call[0] == 'list_comments']), 1)

    def test_too_many_comments_are_reported_and_reading_is_not_marked_done(self):
        automation = self.automation()
        for number in range(400):
            self.comment('bellissimo', username=f'u{number}', at=NOW - timedelta(seconds=number))
        self.go()
        item = self.store.get(automation['id'])
        self.assertIsNone(item['scan_from'])
        self.assertIn('Più di 300', item['last_poll_error'])
        self.assertEqual(len([call for call in self.world.calls if call[0] == 'list_comments']), 6)


class FailureTests(RunnerCase):
    def test_an_unknown_outcome_is_never_repeated(self):
        automation = self.automation()
        mine = self.comment()
        self.world.dm_script = [MetaNetworkError('timeout in lettura', before_send=False)]
        summary = self.go()
        self.assertEqual(summary['uncertain'], 1)
        event = self.only_event(automation)
        self.assertEqual((event['state'], event['dm_state'], event['reason']), ('uncertain', 'uncertain', 'UNCERTAIN'))
        self.assertEqual(len(self.toasts), 1)
        self.go(NOW + timedelta(minutes=5))
        self.go(NOW + timedelta(hours=2))
        self.assertEqual([call for call in self.world.calls if call[0] == 'private_reply'], [('private_reply', mine)])
        self.assertEqual(self.world.replies, [])                                 # no public reply after a message nobody confirmed

    def test_offline_before_anything_was_sent_changes_nothing_and_tries_again(self):
        automation = self.automation()
        self.comment()
        self.world.dm_script = [MetaNetworkError('rete assente', before_send=True)]
        summary = self.go()
        self.assertEqual(summary['stopped'], 'offline')
        event = self.only_event(automation)
        self.assertEqual((event['state'], event['dm_state'], event['attempts']), ('queued', 'pending', 0))
        self.assertEqual(self.toasts, [])
        again = self.go(NOW + timedelta(minutes=5))
        self.assertEqual(again['sent'], 1)
        self.assertEqual(self.only_event(automation)['state'], 'done')

    def test_no_connection_while_reading_stops_quietly(self):
        automation = self.automation()
        self.world.read_error = MetaNetworkError('rete assente', before_send=True)
        summary = self.go()
        self.assertEqual(summary['stopped'], 'offline')
        self.assertEqual(self.events(automation), [])
        self.assertEqual(self.toasts, [])

    def test_a_server_error_is_retried_twice_then_given_up(self):
        automation = self.automation()
        self.comment()
        self.world.dm_script = [MetaError('Meta API HTTP 500', status=500)] * 3
        self.go()
        event = self.only_event(automation)
        self.assertEqual((event['state'], event['attempts'], event['next_attempt_at']), ('queued', 1, iso(NOW + timedelta(minutes=5))))
        self.go(NOW + timedelta(minutes=2))
        self.assertEqual(self.only_event(automation)['attempts'], 1)               # not due yet: left alone
        self.go(NOW + timedelta(minutes=5))
        event = self.only_event(automation)
        self.assertEqual((event['attempts'], event['next_attempt_at']), (2, iso(NOW + timedelta(minutes=20))))
        self.go(NOW + timedelta(minutes=20))
        event = self.only_event(automation)
        self.assertEqual((event['state'], event['dm_state'], event['reason']), ('failed', 'failed', 'RETRY_EXHAUSTED'))
        self.assertEqual(self.world.dms, [])

    def test_a_refusal_is_final_and_three_alike_in_a_row_stop_the_run(self):
        automation = self.automation()
        for name in ('anna', 'bea', 'carla', 'dora'):
            self.comment('info', username=name)
        refusal = MetaError('Meta API HTTP 400: OAuthException: (#100) Cannot reply (code 100)', status=400, code=100, subcode=2534014)
        self.world.dm_script = [refusal] * 3
        summary = self.go()
        self.assertEqual((summary['failed'], summary['stopped']), (3, 'breaker'))
        self.assertEqual(len(self.events(automation, state='failed')), 3)
        self.assertEqual(len(self.events(automation, state='queued')), 1)             # the fourth was never tried
        self.assertEqual(len(self.toasts), 1)
        failed = self.events(automation, state='failed')[0]
        self.assertEqual(failed['reason'], 'META_REFUSED')
        self.assertIn('code 100', failed['detail'])
        again = self.go(NOW + timedelta(minutes=5))
        self.assertEqual(again['sent'], 1)
        self.assertEqual(len(self.events(automation, state='failed')), 3)             # failures are not tried again by themselves

    def test_refusals_that_differ_do_not_trip_the_breaker(self):
        automation = self.automation()
        for name in ('anna', 'bea', 'carla', 'dora'):
            self.comment('info', username=name)
        self.world.dm_script = [MetaError('x', status=400, code=100), MetaError('y', status=400, code=200),
                                MetaError('z', status=400, code=100), MetaError('w', status=400, code=100)]
        summary = self.go()
        self.assertEqual((summary['failed'], summary['stopped']), (4, None))
        self.assertEqual(len(self.events(automation, state='failed')), 4)

    def test_a_slow_down_request_keeps_the_queue_and_the_whole_account_waits(self):
        automation = self.automation()
        for name in ('anna', 'bea'):
            self.comment('info', username=name)
        self.world.dm_script = [MetaError('Meta API HTTP 429', status=429)]
        summary = self.go()
        self.assertEqual(summary['stopped'], 'rate_limited')
        self.assertEqual(len(self.events(automation, state='queued')), 2)
        self.assertTrue(all(row['attempts'] == 0 for row in self.events(automation)))
        self.assertEqual(self.world.dms, [])
        calls = len(self.world.calls)
        self.assertEqual(self.go(NOW + timedelta(minutes=5))['stopped'], 'rate_limited')
        self.assertEqual(len(self.world.calls), calls)                                   # nothing was asked of Meta
        later = self.go(NOW + timedelta(minutes=16))
        self.assertEqual(later['sent'], 2)

    def test_a_refused_token_stops_everything_without_losing_the_queue(self):
        automation = self.automation()
        self.comment()
        self.world.dm_script = [MetaError('Meta API HTTP 401', status=401)]
        summary = self.go()
        self.assertEqual(summary['stopped'], 'token')
        self.assertEqual(self.only_event(automation)['state'], 'queued')
        self.assertEqual(self.only_event(automation)['attempts'], 0)
        self.assertEqual(len(self.toasts), 1)
        self.assertIn('connect', self.toasts[0][1])
        calls = len(self.world.calls)
        self.assertEqual(self.go(NOW + timedelta(minutes=5))['stopped'], 'blocked')
        self.assertEqual(len(self.world.calls), calls)
        self.assertEqual(self.go(NOW + timedelta(minutes=11))['sent'], 1)
        self.assertEqual(len(self.toasts), 2)                                       # the alert was not repeated;
        self.assertIn('prima risposta', self.toasts[1][1])                          # this one is the first answer going out

    def test_each_kind_of_alert_is_shown_at_most_every_six_hours(self):
        automation = self.automation()
        self.comment('info', username='anna')
        self.world.dm_script = [MetaError('x', status=401)] * 2
        self.go()
        self.store.state_set('blocked', None)
        self.go(NOW + timedelta(minutes=30))
        self.assertEqual(len(self.toasts), 1)
        self.store.state_set('blocked', None)
        self.world.dm_script = [MetaError('x', status=401)]
        self.go(NOW + timedelta(hours=7))
        self.assertEqual(len(self.toasts), 2)
        self.assertEqual(automation['id'], self.only_event(automation)['automation_id'])

    def test_a_post_meta_cannot_read_is_reported_for_that_automation_only(self):
        first = self.automation(name='uno')
        second = self.automation(name='due', media_id='17900000000000002')
        self.comment('info', media='17900000000000002', username='anna')

        class Picky(fake_meta(self.world)):
            def list_comments(inner, media_id, limit=50, after=None):
                if media_id == MEDIA:
                    raise MetaError('Meta API HTTP 400: (#100) Unsupported get request (code 100)', status=400, code=100)
                return super().list_comments(media_id, limit, after)
        self.service.meta_factory = Picky
        self.go()
        self.assertIn('Unsupported', self.store.get(first['id'])['last_poll_error'])
        self.assertEqual(len(self.events(second, state='done')), 1)
        self.assertEqual(len(self.toasts), 2)                                        # that problem + the first answer of "due"

    def test_the_hourly_limit_is_kept(self):
        automation = self.automation(reply_enabled=False, reply_variants=[])
        self.store.state_set('max_per_hour', 2)
        for name in ('anna', 'bea', 'carla'):
            self.comment('info', username=name)
        summary = self.go()
        self.assertEqual((summary['sent'], summary['stopped']), (2, 'hourly_cap'))
        self.assertEqual(len(self.events(automation, state='queued')), 1)
        self.assertEqual(self.go(NOW + timedelta(minutes=30))['sent'], 0)
        self.assertEqual(self.go(NOW + timedelta(minutes=61))['sent'], 1)

    def test_one_run_sends_at_most_a_few_dozen(self):
        automation = self.automation(reply_enabled=False, reply_variants=[])
        self.store.state_set('max_per_hour', 750)
        for number in range(45):
            self.comment('info', username=f'p{number}', minutes_ago=2)
        with mock.patch.object(automation_runner, 'MAX_SENDS_PER_RUN', 10):
            summary = self.go()
        self.assertEqual((summary['sent'], summary['stopped']), (10, 'run_cap'))
        self.assertEqual(len(self.events(automation, state='queued')), 35)

    def test_the_time_budget_is_kept(self):
        automation = self.automation(reply_enabled=False, reply_variants=[])
        for number in range(5):
            self.comment('info', username=f'p{number}', minutes_ago=2)
        ticks = iter(range(0, 1000, 60))
        runner = AutomationRunner(self.service, rng=random.Random(3), sleep=lambda s: None, monotonic=lambda: next(ticks))
        summary = runner.run(NOW, budget_seconds=100)
        self.assertEqual(summary['stopped'], 'budget')
        self.assertLess(summary['sent'], 5)
        self.assertEqual(len(self.events(automation)), 5)                            # everything found was kept for later

    def test_the_public_reply_failing_never_sends_the_message_again(self):
        automation = self.automation()
        mine = self.comment()
        self.world.reply_script = [MetaError('Meta API HTTP 400 (code 100)', status=400, code=100)]
        summary = self.go()
        self.assertEqual((summary['sent'], summary['replied'], summary['failed']), (1, 0, 1))
        event = self.only_event(automation)
        self.assertEqual((event['state'], event['dm_state'], event['reply_state']), ('done', 'sent', 'failed'))
        self.go(NOW + timedelta(minutes=5))
        self.assertEqual([c for c, _ in self.world.dms], [mine])

    def test_a_public_reply_that_must_wait_waits_and_the_message_is_not_resent(self):
        automation = self.automation()
        mine = self.comment()
        self.world.reply_script = [MetaError('slow', status=429)]
        summary = self.go()
        self.assertEqual(summary['stopped'], 'rate_limited')
        event = self.only_event(automation)
        self.assertEqual((event['state'], event['dm_state'], event['reply_state']), ('queued', 'sent', 'pending'))
        later = self.go(NOW + timedelta(minutes=16))
        self.assertEqual(later['replied'], 1)
        self.assertEqual([c for c, _ in self.world.dms], [mine])
        self.assertEqual(self.only_event(automation)['state'], 'done')

    def test_an_unknown_public_reply_is_marked_and_not_repeated(self):
        automation = self.automation()
        self.comment()
        self.world.reply_script = [MetaNetworkError('timeout', before_send=False)]
        self.go()
        event = self.only_event(automation)
        self.assertEqual((event['state'], event['dm_state'], event['reply_state']), ('uncertain', 'sent', 'uncertain'))
        self.go(NOW + timedelta(minutes=30))
        self.assertEqual(self.world.replies, [])

    def test_a_send_interrupted_in_the_middle_becomes_uncertain_and_is_not_repeated(self):
        automation = self.automation()
        mine = self.comment()
        self.world.dm_script = [MetaNetworkError('offline', before_send=True)]
        self.go()                                                                    # leaves the event queued
        event = self.only_event(automation)
        self.store.update_event(event['id'], iso(NOW), state='sending', dm_state='sending')       # as if the program had died
        self.go(NOW + timedelta(minutes=5))                                         # too soon to say it is lost
        self.assertEqual(self.only_event(automation)['state'], 'sending')
        self.go(NOW + timedelta(minutes=20))
        event = self.only_event(automation)
        self.assertEqual((event['state'], event['dm_state'], event['reason']), ('uncertain', 'uncertain', 'INTERRUPTED'))
        self.assertEqual(len([call for call in self.world.calls if call == ('private_reply', mine)]), 1)


class ControlTests(RunnerCase):
    def test_the_global_pause_stops_everything_and_keeps_what_waits(self):
        automation = self.automation()
        self.comment('info', username='anna')
        self.world.dm_script = [MetaNetworkError('offline', before_send=True)]
        self.go()
        self.store.state_set('paused', True)
        self.world.calls.clear()
        self.assertEqual(self.go(NOW + timedelta(minutes=5))['stopped'], 'paused')
        self.assertEqual(self.world.calls, [])
        self.assertEqual(self.only_event(automation)['state'], 'queued')
        self.store.state_set('paused', False)
        self.assertEqual(self.go(NOW + timedelta(minutes=10))['sent'], 1)

    def test_a_paused_automation_is_not_read_and_comments_of_the_pause_are_not_answered(self):
        automation = self.automation()
        self.store.set_status(automation['id'], 'paused', iso(NOW))
        self.comment('info', username='anna', minutes_ago=3)
        self.go()
        self.assertFalse([call for call in self.world.calls if call[0] == 'list_comments'])
        resumed = NOW + timedelta(minutes=10)
        self.store.resume(automation['id'], iso(resumed))
        self.comment('info', username='bea', at=resumed + timedelta(minutes=1))
        self.go(resumed + timedelta(minutes=2))
        self.assertEqual([row['username'] for row in self.events(automation)], ['bea'])

    def test_comments_of_a_global_pause_are_not_answered_either(self):
        automation = self.automation()
        self.go()                                                                    # reads once: scan_from is set
        self.store.state_set('paused', True)
        self.comment('info', username='anna', minutes_ago=3)
        self.go(NOW + timedelta(minutes=5))
        resumed = NOW + timedelta(minutes=10)
        self.store.state_set('paused', False)
        self.store.restart_reading(iso(resumed))
        self.go(resumed + timedelta(minutes=1))
        self.assertEqual(self.events(automation), [])
        self.assertEqual(self.world.dms, [])

    def test_a_draft_is_never_read(self):
        self.automation(activate=False)
        self.comment('info')
        summary = self.go()
        self.assertEqual(summary['polled'], 0)
        self.assertFalse([call for call in self.world.calls if call[0] == 'list_comments'])

    def test_editing_an_activated_automation_drops_the_comments_still_waiting(self):
        automation = self.automation()
        self.comment('info', username='anna')
        self.world.dm_script = [MetaNetworkError('offline', before_send=True)]
        self.go()
        edited, problems, _ = rules.validate_definition(definition(dm_text='Ciao {{username}}, nuovo testo {{link}}'), ROME)
        self.assertEqual(problems, [])
        saved = self.store.update(automation['id'], edited, iso(NOW))
        self.assertEqual((saved['status'], saved['activated_digest']), ('draft', None))
        event = self.only_event(automation)
        self.assertEqual((event['state'], event['reason'], event['dedupe_key']), ('skipped', 'AUTOMATION_EDITED', None))
        self.go(NOW + timedelta(minutes=5))
        self.assertEqual(self.world.dms, [])

    def test_a_new_name_alone_does_not_stop_a_running_automation(self):
        automation = self.automation()
        renamed, _, _ = rules.validate_definition(definition(name='Un altro nome'), ROME)
        saved = self.store.update(automation['id'], renamed, iso(NOW))
        self.assertEqual((saved['status'], saved['name']), ('active', 'Un altro nome'))

    def test_what_was_confirmed_survives_an_unchanged_save_and_the_rotation_resets_only_with_new_variants(self):
        automation = self.automation()
        self.store.set_rotation(automation['id'], {'bag': [1], 'last': 0})
        same, _, _ = rules.validate_definition(definition(), ROME)
        self.assertEqual(self.store.update(automation['id'], same, iso(NOW))['reply_rotation'], {'bag': [1], 'last': 0})
        other, _, _ = rules.validate_definition(definition(reply_variants=['solo una']), ROME)
        self.assertIsNone(self.store.update(automation['id'], other, iso(NOW))['reply_rotation'])

    def test_the_first_answer_of_an_automation_is_announced_once(self):
        self.automation()
        self.comment('info', username='anna')
        self.comment('info', username='bea')
        self.go()
        firsts = [body for _, body in self.toasts if 'prima risposta' in body]
        self.assertEqual(len(firsts), 1)
        self.assertIn('Link asta', firsts[0])

    def test_the_picker_list_is_read_on_request_and_by_the_hour(self):
        self.world.catalog = [{'id': MEDIA, 'caption': 'Asta', 'media_type': 'CAROUSEL_ALBUM', 'product_type': 'FEED',
                               'timestamp': instagram_time(NOW - timedelta(days=1)), 'permalink': 'https://www.instagram.com/p/x/',
                               'comments_count': 3}]
        self.assertIsNone(self.go())                                                 # nothing asked, nothing made
        self.store.state_set('catalog_requested', True)
        summary = self.go()
        self.assertIsNone(summary['stopped'])
        self.assertEqual([row['media_id'] for row in self.store.media_list()], [MEDIA])
        self.assertIsNone(self.store.state_get('catalog_requested'))
        self.assertEqual(self.store.state_get('catalog_at'), iso(NOW))
        self.automation()
        self.world.calls.clear()
        self.go(NOW + timedelta(minutes=30))
        self.assertNotIn(('media_catalog',), self.world.calls)
        self.go(NOW + timedelta(minutes=61))
        self.assertIn(('media_catalog',), self.world.calls)

    def test_a_failing_picker_list_is_reported_and_not_asked_again_at_once(self):
        self.world.catalog_error = MetaError('Meta API HTTP 400: (#10) permission (code 10)', status=403, code=10)
        self.store.state_set('catalog_requested', True)
        self.go()
        self.assertIn('permission', self.store.state_get('catalog_error'))
        self.assertIsNone(self.store.state_get('catalog_requested'))

    def test_names_and_texts_are_blanked_after_ninety_days_but_nobody_is_answered_twice(self):
        automation = self.automation()
        self.comment('info', username='anna')
        self.go()
        event = self.only_event(automation)
        with self.service.store.connect() as con:
            con.execute('UPDATE automation_events SET created_at=? WHERE id=?', (iso(NOW - timedelta(days=100)), event['id']))
        self.go(NOW + timedelta(days=1))
        old = self.only_event(automation)
        self.assertEqual((old['username'], old['comment_text'], old['dm_text'], old['reply_text']), (None, None, None, None))
        self.assertEqual(old['state'], 'done')
        self.comment('info again', username='anna', at=NOW + timedelta(days=1))
        self.go(NOW + timedelta(days=1, minutes=5))
        self.assertEqual(len(self.world.dms), 1)
        self.assertEqual(len(self.events(automation, reason='DUPLICATE_USER')), 1)


class ServiceHookTests(RunnerCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(automation_runner, 'SEND_GAP_SECONDS', 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_run_due_runs_the_automations_after_the_posts(self):
        automation = self.automation()
        mine = self.comment()
        self.service.run_due(NOW)
        self.assertEqual([c for c, _ in self.world.dms], [mine])
        self.assertEqual(self.only_event(automation)['state'], 'done')
        log = (self.service.store.base / 'logs' / 'run-due.log').read_text(encoding='utf-8')
        self.assertIn('"automations"', log)

    def test_a_crashing_automation_step_never_breaks_the_run(self):
        self.automation()
        with mock.patch.object(AutomationRunner, 'run', side_effect=RuntimeError('boom')):
            results = self.service.run_due(NOW)
        self.assertEqual(results, [])
        self.assertIn('boom', self.store.state_get('last_run')['error'])
        log = (self.service.store.base / 'logs' / 'run-due.log').read_text(encoding='utf-8')
        self.assertIn('automations_failed', log)

    def test_a_quiet_run_leaves_the_log_alone(self):
        self.automation()
        self.service.run_due(NOW)
        self.assertFalse((self.service.store.base / 'logs' / 'run-due.log').exists())


if __name__ == '__main__':
    unittest.main()
