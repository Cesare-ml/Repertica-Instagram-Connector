"""Performance monitoring: Meta insight parsing, snapshots, virality ranking, labels, MCP and CLI."""
import io
import json
import os
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from repertica_instagram import analytics
from repertica_instagram.__main__ import main
from repertica_instagram.mcp import HUMAN_ONLY, TOOLS, rpc_response
from repertica_instagram.meta import MetaAPI, MetaError, MetaNetworkError
from repertica_instagram.service import summarize_import, summarize_schedule as summarize
from support import make_post, ready_service, settings_for

NOW = datetime(2099, 5, 20, 12, 0, tzinfo=timezone.utc)
ROME = ZoneInfo('Europe/Rome')


class Reply:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def read(self, *args):
        return json.dumps(self.data).encode()


def metric(name, value):
    return {'name': name, 'period': 'lifetime', 'values': [{'value': value}]}


class TestMetaInsights(unittest.TestCase):
    def api(self, handler):
        settings = replace(settings_for('/tmp'), access_token='FAKE_TOKEN', ig_user_id='180000000001')
        return MetaAPI(settings, opener=handler, sleep=lambda _: None)

    def test_parse_reads_values_and_ignores_garbage(self):
        parsed = MetaAPI.parse_insights({'data': [
            metric('reach', 1200), metric('saved', 0),
            {'name': 'shares', 'total_value': {'value': 7}},
            {'name': 'views', 'values': []}, {'name': 'likes', 'values': [{'value': '9'}]},
            {'values': [{'value': 3}]}, 'junk']})
        self.assertEqual(parsed, {'reach': 1200, 'saved': 0, 'shares': 7})
        self.assertEqual(MetaAPI.parse_insights({'data': []}), {})          # Meta sends [] instead of zeros

    def test_one_request_when_all_metrics_are_supported(self):
        seen = []

        def handler(request, timeout):
            seen.append(request.full_url)
            return Reply({'data': [metric('reach', 500), metric('saved', 4)]})
        result = self.api(handler).media_insights('1800000001')
        self.assertEqual(len(seen), 1)
        self.assertNotIn('impressions', seen[0])                            # deprecated since July 2024
        self.assertEqual(result['values'], {'reach': 500, 'saved': 4})
        self.assertIn('shares', result['unavailable'])
        self.assertIsNone(result['error'])

    def test_an_unsupported_metric_falls_back_to_one_request_each(self):
        calls = []

        def handler(request, timeout):
            calls.append(request.full_url)
            if ',' in request.full_url.split('metric=')[1].split('&')[0].replace('%2C', ','):
                from urllib.error import HTTPError
                raise HTTPError(request.full_url, 400, 'Bad', {}, io.BytesIO(b'{"error":{"message":"metric not supported","code":100}}'))
            name = request.full_url.split('metric=')[1].split('&')[0]
            if name == 'follows':
                from urllib.error import HTTPError
                raise HTTPError(request.full_url, 400, 'Bad', {}, io.BytesIO(b'{"error":{"message":"not available","code":100}}'))
            return Reply({'data': [metric(name, 3)]})
        result = self.api(handler).media_insights('1800000001')
        self.assertEqual(result['values']['reach'], 3)
        self.assertNotIn('follows', result['values'])
        self.assertIn('follows', result['unavailable'])
        self.assertIsNone(result['error'])                                   # some data came back

    def test_everything_refused_reports_the_reason_and_stops_early(self):
        calls = []

        def handler(request, timeout):
            from urllib.error import HTTPError
            calls.append(request.full_url)
            raise HTTPError(request.full_url, 403, 'Forbidden', {}, io.BytesIO(b'{"error":{"message":"(#10) Application does not have permission","code":10}}'))
        result = self.api(handler).media_insights('1800000001')
        self.assertEqual(result['values'], {})
        self.assertIn('permission', result['error'])
        self.assertLessEqual(len(calls), 4)                                  # 1 batch + 3 singles, not 10

    def test_a_network_failure_is_raised_not_stored(self):
        def handler(request, timeout):
            raise TimeoutError()
        with self.assertRaises(MetaNetworkError):
            self.api(handler).media_insights('1800000001')

    def test_media_id_must_be_numeric(self):
        with self.assertRaises(ValueError):
            self.api(lambda r, t: Reply({})).media_insights('../me')


def snap(age, **metrics):
    return {'milestone': 168, 'age_hours': age, 'metrics': metrics, 'unavailable': [], 'fields': {}, 'error': None}


def post(key, published='2099-05-04T07:00:00+00:00', caption='Hook\n\nSave this for later #repertica'):
    return {'draft_id': 'd' + key, 'key': key, 'media_id': '18' + key.zfill(8), 'published_at': published,
            'caption': caption, 'slides': 6, 'title': 'Post ' + key}


class TestAnalytics(unittest.TestCase):
    def test_viral_index_is_reach_and_action_rate_against_the_median(self):
        posts = [post('1'), post('2'), post('3')]
        snaps = {'d1': [snap(170, reach=1000, shares=10, saved=20, follows=2, comments=0)],
                 'd2': [snap(170, reach=3000, shares=15, saved=30, follows=3, comments=0)],
                 'd3': [snap(170, reach=2000, shares=4, saved=10, follows=0, comments=0)]}
        result = analytics.analyze(posts, snaps, {}, ROME, 168)
        by_key = {r['key']: r for r in result['rows']}
        self.assertEqual(by_key['1']['score'], 12.6)         # (5*10 + 3*20 + 8*2) / 1000 * 100
        self.assertEqual(by_key['1']['per_1000']['shares'], 10.0)
        self.assertEqual([r['key'] for r in result['rows']], ['2', '1', '3'])
        self.assertEqual(by_key['2']['viral_index'], 1.22)
        self.assertEqual(by_key['1']['viral_index'], 1.0)
        self.assertEqual(by_key['3']['viral_index'], 0.63)
        self.assertEqual(result['medians']['median_reach'], 2000)

    def test_likes_do_not_count(self):
        a = analytics.post_row(post('1'), snap(170, reach=1000, shares=5, likes=0), {}, ROME, 168)
        b = analytics.post_row(post('1'), snap(170, reach=1000, shares=5, likes=900), {}, ROME, 168)
        self.assertEqual(a['score'], b['score'])

    def test_a_post_is_compared_at_the_age_asked_not_the_latest_reading(self):
        posts = [post('1')]
        snaps = {'d1': [snap(25, reach=100, shares=1), snap(170, reach=900, shares=9)]}
        self.assertEqual(analytics.analyze(posts, snaps, {}, ROME, 168)['rows'][0]['base'], 900)
        self.assertEqual(analytics.analyze(posts, snaps, {}, ROME, 24)['rows'][0]['base'], 100)

    def test_posts_not_old_enough_wait_and_empty_readings_are_reported(self):
        posts = [post('1'), post('2'), post('3')]
        snaps = {'d1': [snap(30, reach=100, shares=1)], 'd2': [snap(170)], 'd3': []}
        result = analytics.analyze(posts, snaps, {}, ROME, 168)
        self.assertEqual(result['rows'], [])
        self.assertEqual([w['key'] for w in result['waiting']], ['1', '3'])
        self.assertEqual([w['key'] for w in result['no_data']], ['2'])
        self.assertIn('manage_insights', result['no_data'][0]['reason'])

    def test_auto_milestone_uses_seven_days_when_enough_posts_have_it(self):
        posts = [post(str(n)) for n in range(1, 5)]
        snaps = {f'd{n}': [snap(30, reach=100 * n, shares=n), snap(170, reach=1000 * n, shares=n)] for n in range(1, 5)}
        self.assertEqual(analytics.analyze(posts, snaps, {}, ROME)['milestone_hours'], 168)

    def test_auto_milestone_falls_back_while_the_first_posts_are_young(self):
        posts = [post(str(n)) for n in range(1, 5)]
        snaps = {f'd{n}': [snap(30, reach=100 * n, shares=n)] for n in range(1, 5)}
        result = analytics.analyze(posts, snaps, {}, ROME)
        self.assertEqual(result['milestone_hours'], 24)
        self.assertEqual(len(result['rows']), 4)

    def test_late_readings_are_flagged(self):
        row = analytics.post_row(post('1'), snap(400, reach=100, shares=1), {}, ROME, 168)
        self.assertTrue(row['late'])

    def test_missing_metrics_are_named_not_counted_as_zero(self):
        row = analytics.post_row(post('1'), snap(170, reach=1000, shares=10), {}, ROME, 168)
        self.assertEqual(sorted(row['missing']), ['comments', 'follows', 'saved'])
        self.assertEqual(row['score'], 5.0)

    def test_no_reach_means_no_rate(self):
        row = analytics.post_row(post('1'), snap(170, shares=3), {}, ROME, 168)
        self.assertIsNone(row['score'])
        self.assertEqual(row['per_1000'], {})

    def test_views_stand_in_when_reach_is_missing(self):
        row = analytics.post_row(post('1'), snap(170, views=2000, shares=10), {}, ROME, 168)
        self.assertEqual((row['basis'], row['base']), ('views', 2000))

    def test_features_use_the_owners_time_zone(self):
        row = analytics.post_row(post('1', published='2099-05-04T07:00:00+00:00'), snap(170, reach=10), {}, ROME, 168)
        self.assertEqual((row['features']['weekday'], row['features']['hour']), ('lun', '09'))
        self.assertEqual(row['features']['slides'], '6')
        self.assertEqual(row['features']['cta'], 'salva/manda')

    def test_confidence_levels(self):
        self.assertEqual([analytics.confidence(n) for n in (1, 2, 3, 4, 5, 9)],
                         ['aneddotica', 'aneddotica', 'indicativa', 'indicativa', 'solida', 'solida'])

    def rows_for_two_formats(self):
        posts, snaps, tags = [], {}, {}
        for n in range(1, 7):
            key = str(n)
            posts.append(post(key))
            strong = n <= 3
            snaps['d' + key] = [snap(170, reach=4000 if strong else 1000, shares=40 if strong else 2,
                                     saved=80 if strong else 5, follows=8 if strong else 0, comments=0)]
            tags['d' + key] = {'format': 'expanding-brain' if strong else 'starter-pack'}
        return analytics.analyze(posts, snaps, tags, ROME, 168)['rows']

    def test_groups_rank_formats_and_signals_name_them(self):
        rows = self.rows_for_two_formats()
        groups = analytics.group_rows(rows, 'format')
        self.assertEqual([g['value'] for g in groups], ['expanding-brain', 'starter-pack'])
        self.assertEqual(groups[0]['n'], 3)
        self.assertEqual(groups[0]['confidence'], 'indicativa')
        found = {(s['type'], s['value']) for s in analytics.signals({'format': groups})}
        self.assertIn(('double_down', 'expanding-brain'), found)
        self.assertIn(('retire_candidate', 'starter-pack'), found)

    def test_a_group_quotes_its_best_posts_instead_of_listing_all_of_them(self):
        posts, snaps, tags = [], {}, {}
        for n in range(1, 9):                         # one format, eight posts, rising reach
            key = str(n)
            posts.append(post(key))
            snaps['d' + key] = [snap(170, reach=1000 * n, shares=10 * n, saved=20 * n)]
            tags['d' + key] = {'format': 'tag'}
        rows = analytics.analyze(posts, snaps, tags, ROME, 168)['rows']
        group = analytics.group_rows(rows, 'format')[0]
        self.assertEqual([e['key'] for e in group['examples']], ['8', '7', '6'])        # best first
        self.assertEqual(group['examples'][0]['title'], 'Post 8')
        self.assertEqual(group['weakest']['key'], '1')
        self.assertEqual(group['n'], 8)
        self.assertNotIn('posts', group)
        small = analytics.group_rows(rows[:3], 'format')[0]
        self.assertEqual(len(small['examples']), 3)
        self.assertIsNone(small['weakest'])                                              # nothing to contrast with

    def test_the_text_report_names_the_best_posts_of_a_format_and_counts_the_waiting_ones(self):
        rows = self.rows_for_two_formats()
        groups = {'format': analytics.group_rows(rows, 'format')}
        report = {'milestone_hours': 168, 'provisional': False, 'posts_published': 40, 'posts_compared': 6,
                  'top_posts': [analytics.slim(r) for r in rows[:2]], 'bottom_posts': [], 'groups': groups,
                  'signals': [], 'caveats': analytics.CAVEATS,
                  'waiting': [{'key': '7', 'title': '', 'readings': 0, 'reason': 'non ancora una lettura a 168 ore'}],
                  'waiting_total': 34, 'no_data': [], 'no_data_total': 0}
        text = analytics.format_report(report)
        self.assertIn('migliori:', text)
        self.assertIn('«Post 1»', text)
        self.assertIn('in attesa: 7 -', text)
        self.assertIn('in attesa: e altri 33 post', text)

    def test_one_group_alone_gives_no_signal(self):
        rows = [r for r in self.rows_for_two_formats() if r['tags']['format'] == 'expanding-brain']
        self.assertEqual(analytics.signals({'format': analytics.group_rows(rows, 'format')}), [])

    def test_a_single_lucky_post_is_only_worth_testing_again(self):
        rows = self.rows_for_two_formats()
        rows[0]['tags']['format'] = 'one-off'
        rows[0]['viral_index'] = 2.5
        groups = {'format': analytics.group_rows(rows, 'format')}
        kinds = {s['value']: s['type'] for s in analytics.signals(groups)}
        self.assertEqual(kinds['one-off'], 'test_again')

    def test_text_report_mentions_the_rule_and_the_caveats(self):
        report = {'milestone_hours': 72, 'provisional': True, 'posts_published': 3, 'posts_compared': 0,
                  'top_posts': [], 'bottom_posts': [], 'groups': {}, 'signals': [], 'waiting': [], 'no_data': [],
                  'caveats': analytics.CAVEATS}
        text = analytics.format_report(report)
        self.assertIn('PROVVISORIO', text)
        self.assertIn('i like non pesano', text)
        self.assertIn('AVVERTENZE', text)


CALENDAR_INDEX = """# Calendario
| # | Giorno | Gancio | Pilastro | Slide | Cartella |
|---|---|---|---|---|---|
| 01 | gio 10 dic | Waiting for varnish | Meme | 4 | `01_2099-05-01_uno` |
| 02 | ven 11 dic | Pricing levels | Utilità | 4 | `02_2099-05-02_due` |
| BONUS-A | | Evergreen idea | Evergreen | 3 | `BONUS-A_tre` |
"""


def build_calendar(root):
    make_post(root, '01_2099-05-01_uno', caption='Uno\n\nSave this #a')
    make_post(root, '02_2099-05-02_due', caption='Due\n\nSend to a friend #b')
    make_post(root, 'BONUS-A_tre', caption='Tre\n\n#c')
    (Path(root) / 'CALENDARIO.md').write_text(CALENDAR_INDEX, encoding='utf-8')


def publish_post(service, draft, media_id, hours_ago, now=NOW):
    """Mark a draft as published `hours_ago` before `now` (what run_due would have recorded)."""
    service.store.approve(draft)
    service.store.claim_publish(draft)
    service.store.finish_publish(draft, media_id)
    with service.store.connect() as con:
        con.execute('UPDATE drafts SET published_at=? WHERE id=?', ((now - timedelta(hours=hours_ago)).isoformat(), draft))


class ServiceCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._cal = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.addCleanup(self._cal.cleanup)
        self.world = {}
        self.service, _ = ready_service(self._dir.name, world=self.world)
        build_calendar(self._cal.name)
        self.results = self.service.import_calendar(Path(self._cal.name), '18:00')
        self.drafts = {r['key']: r['draft_id'] for r in self.results}


class TestLabels(ServiceCase):
    def test_import_reads_title_and_pillar_from_the_calendar_index(self):
        tags = self.service.store.tags_get(self.drafts['01'])
        self.assertEqual(tags, {'title': 'Waiting for varnish', 'pillar': 'Meme'})
        self.assertEqual(self.service.store.tags_get(self.drafts['BONUS-A'])['pillar'], 'Evergreen')

    def test_import_accepts_extra_labels_by_key_and_keeps_manual_ones(self):
        self.service.tag_post('01', {'format': 'waiting-skeleton'})
        self.service.import_calendar(Path(self._cal.name), '18:00', {'01': {'format': 'from-file', 'hook': 'nobody'},
                                                                       '02': {'format': 'expanding-brain'}})
        self.assertEqual(self.service.store.tags_get(self.drafts['01'])['format'], 'waiting-skeleton')
        self.assertEqual(self.service.store.tags_get(self.drafts['01'])['hook'], 'nobody')
        self.assertEqual(self.service.store.tags_get(self.drafts['02'])['format'], 'expanding-brain')

    def test_changing_a_post_keeps_its_labels_on_the_new_draft(self):
        self.service.tag_post('02', {'format': 'expanding-brain', 'hypothesis': 'Il livello 4 fa condividere'})
        (Path(self._cal.name) / '02_2099-05-02_due' / 'caption.txt').write_text('Due bis\n\n#b', encoding='utf-8')
        again = {r['key']: r for r in self.service.import_calendar(Path(self._cal.name), '18:00')}
        new_draft = again['02']['draft_id']
        self.assertEqual(again['02']['status'], 'updated')
        self.assertNotEqual(new_draft, self.drafts['02'])
        self.assertEqual(self.service.store.tags_get(new_draft)['format'], 'expanding-brain')
        self.assertIn('livello 4', self.service.store.tags_get(new_draft)['hypothesis'])

    def test_tagging_never_revokes_an_approval(self):
        self.service.store.approve(self.drafts['01'])
        self.service.tag_post('01', {'format': 'x'})
        self.service.store.ensure_approved(self.drafts['01'])          # still approved

    def test_tag_validation(self):
        for bad in ({}, {'Bad Name': 'x'}, {'format': 5}, {'format': 'x' * 121}, {'1abc': 'x'}):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.service.tag_post('01', bad)
        with self.assertRaises(ValueError):
            self.service.tag_post('99', {'format': 'x'})
        with self.assertRaises(ValueError):
            self.service.tag_post('01', {f'k{n}': 'v' for n in range(30)})
        self.service.tag_post('01', {'hypothesis': 'y' * 500})          # free text may be longer

    def test_an_empty_value_removes_a_label(self):
        self.service.tag_post('01', {'format': 'x'})
        self.service.tag_post('01', {'format': ''})
        self.assertNotIn('format', self.service.store.tags_get(self.drafts['01']))


class TestSyncInsights(ServiceCase):
    def publish_all(self, hours=(200, 100, 30)):
        for key, h, media in zip(('01', '02', 'BONUS-A'), hours, ('180000000001', '180000000002', '180000000003')):
            publish_post(self.service, self.drafts[key], media, h)
            self.world['insights'][media] = {'reach': 1000 + h, 'shares': 5, 'saved': 9, 'follows': 1, 'comments': 2}
            self.world['fields'][media] = {'like_count': 50, 'comments_count': 2}

    def test_each_post_gets_one_reading_per_milestone(self):
        self.publish_all()
        first = {r['key']: r for r in self.service.sync_insights(NOW)}
        self.assertEqual((first['01']['milestone'], first['02']['milestone'], first['BONUS-A']['milestone']), (168, 72, 24))
        readings = self.service.store.snapshots(self.drafts['01'])
        self.assertEqual(len(readings), 1)
        self.assertEqual(readings[0]['metrics']['reach'], 1200)
        self.assertEqual(readings[0]['fields'], {'like_count': 50, 'comments_count': 2})
        again = {r['key']: r['status'] for r in self.service.sync_insights(NOW + timedelta(hours=1))}
        self.assertEqual(set(again.values()), {'already_done'})
        self.assertEqual(len(self.service.store.snapshots(self.drafts['01'])), 1)
        later = {r['key']: r for r in self.service.sync_insights(NOW + timedelta(hours=60))}   # BONUS-A is now 90 h old
        self.assertEqual(later['BONUS-A']['milestone'], 72)

    def test_force_takes_a_new_reading(self):
        self.publish_all()
        self.service.sync_insights(NOW)
        self.service.sync_insights(NOW, force=True)
        self.assertEqual(len(self.service.store.snapshots(self.drafts['01'])), 2)

    def test_a_post_younger_than_a_day_waits(self):
        publish_post(self.service, self.drafts['01'], '180000000001', 5)
        result = self.service.sync_insights(NOW)
        self.assertEqual(result[0]['status'], 'waiting')
        self.assertEqual(self.service.store.snapshots(self.drafts['01']), [])
        self.assertEqual([c for c in self.world['calls'] if c[0] == 'insights'], [])

    def test_offline_stores_nothing_and_tries_again_later(self):
        self.publish_all()
        self.world['offline'] = True
        result = self.service.sync_insights(NOW)
        self.assertEqual(result[-1]['status'], 'retry_later')
        self.assertEqual(self.service.store.snapshots(), [])
        self.world['offline'] = False
        self.assertTrue(any(r['status'] == 'stored' for r in self.service.sync_insights(NOW)))

    def test_a_refusal_is_stored_as_an_empty_reading_and_explained(self):
        publish_post(self.service, self.drafts['01'], '180000000001', 200)           # no insights known for it
        result = self.service.sync_insights(NOW)
        self.assertIn('permission', result[0]['error'])
        self.assertEqual(self.service.store.snapshots(self.drafts['01'])[0]['metrics'], {})
        report = self.service.report(milestone=168)
        self.assertEqual(report['no_data'][0]['key'], '01')
        checks = {c['id']: c for c in self.service.readiness(NOW)['checks']}
        self.assertEqual(checks['insights']['status'], 'warn')
        self.assertIn('instagram_business_manage_insights', checks['insights']['action'])

    def test_followers_are_recorded_once_a_day(self):
        self.publish_all()
        self.world['followers'] = 1500
        self.service.sync_insights(NOW)
        self.service.sync_insights(NOW + timedelta(hours=2))
        self.world['followers'] = 1560
        self.service.sync_insights(NOW + timedelta(hours=26))
        self.assertEqual([s['followers'] for s in self.service.store.account_snapshots()], [1500, 1560])

    def test_unconnected_account_is_refused(self):
        service, _ = ready_service(self._dir.name, access_token='', ig_user_id='')
        with self.assertRaises(ValueError):
            service.sync_insights(NOW)

    def test_only_numeric_media_ids_are_read(self):
        publish_post(self.service, self.drafts['01'], '180000000001', 200)
        with self.service.store.connect() as con:
            con.execute("UPDATE drafts SET media_id='verificato-manualmente' WHERE id=?", (self.drafts['01'],))
        self.assertEqual(self.service.store.published_posts(), [])

    def test_the_runner_reads_insights_without_getting_in_the_way(self):
        self.publish_all()
        self.service.run_due(NOW)
        self.assertTrue(self.service.store.snapshots(self.drafts['01']))
        calls = len(self.world['calls'])
        self.service.run_due(NOW + timedelta(minutes=10))            # throttled: once an hour
        self.assertEqual(len(self.world['calls']), calls)
        self.assertEqual(json.loads((Path(self._dir.name) / 'insights-status.json').read_text(encoding='utf-8'))['ok'], True)

    def test_the_runner_leaves_insights_alone_right_before_a_publication(self):
        self.publish_all()
        # a scheduled job due in 5 minutes (a separate approved draft)
        draft = self.service.create_carousel([{'layout': 'cover', 'title': 'Uno'}, {'layout': 'content', 'title': 'Due', 'body': 'x'}], 'Caption')['id']
        self.service.store.approve(draft)
        self.service.store.schedule(draft, (NOW + timedelta(minutes=5)).isoformat())
        before = len(self.world['calls'])
        self.service.run_due(NOW)
        self.assertEqual(len(self.world['calls']), before)

    def test_insight_trouble_never_stops_a_publication(self):
        self.publish_all()
        draft = self.service.create_carousel([{'layout': 'cover', 'title': 'Uno'}, {'layout': 'content', 'title': 'Due', 'body': 'x'}], 'Caption')['id']
        self.service.store.approve(draft)
        self.service.store.schedule(draft, (NOW - timedelta(minutes=1)).isoformat())
        self.world['offline'] = True
        results = self.service.run_due(NOW)
        self.assertEqual([r['status'] for r in results], ['published'])


class TestReport(ServiceCase):
    def seed(self):
        formats = {'01': 'waiting-skeleton', '02': 'expanding-brain', 'BONUS-A': 'expanding-brain'}
        reach = {'01': 800, '02': 5200, 'BONUS-A': 4400}
        for index, (key, fmt) in enumerate(formats.items(), 1):
            media = f'18000000000{index}'
            publish_post(self.service, self.drafts[key], media, 200 + index)
            self.service.tag_post(key, {'format': fmt})
            self.world['insights'][media] = {'reach': reach[key], 'shares': reach[key] // 50, 'saved': reach[key] // 25,
                                             'follows': reach[key] // 400, 'comments': 3}
        self.service.sync_insights(NOW)

    def test_the_report_ranks_formats_and_explains_its_limits(self):
        self.seed()
        report = self.service.report(['format'])
        self.assertEqual(report['milestone_hours'], 168)
        self.assertFalse(report['provisional'])
        self.assertEqual([g['value'] for g in report['groups']['format']], ['expanding-brain', 'waiting-skeleton'])
        self.assertEqual(report['groups']['format'][0]['n'], 2)
        self.assertEqual(report['groups']['format'][0]['confidence'], 'aneddotica')
        self.assertTrue(report['caveats'])
        self.assertEqual(report['top_posts'][0]['key'] in ('02', 'BONUS-A'), True)

    def test_default_report_covers_every_label_and_the_automatic_dimensions(self):
        self.seed()
        groups = self.service.report()['groups']
        self.assertIn('format', groups)
        self.assertIn('pillar', groups)
        self.assertIn('weekday', groups)
        self.assertNotIn('title', groups)

    def test_post_performance_shows_readings_and_rank(self):
        self.seed()
        detail = self.service.post_performance('02')
        self.assertEqual(detail['comparison']['rank'], 1)
        self.assertEqual(detail['comparison']['of'], 3)
        self.assertEqual(len(detail['readings']), 1)
        self.assertEqual(detail['tags']['format'], 'expanding-brain')

    def test_post_performance_of_an_unpublished_post(self):
        detail = self.service.post_performance('01')
        self.assertEqual(detail['state'], 'draft')
        self.assertEqual(detail['readings'], [])
        with self.assertRaises(ValueError):
            self.service.post_performance('nope')

    def test_brief_lists_planned_formats_that_have_no_data_yet(self):
        self.seed()
        self.service.tag_post('BONUS-A', {'format': 'iceberg'})            # published, but changed after the fact
        make_post(self._cal.name, '03_2099-05-03_tre', caption='Nove\n\n#d')
        self.service.import_calendar(Path(self._cal.name), '18:00')
        self.service.tag_post('03', {'format': 'two-buttons'})
        brief = self.service.brief()
        self.assertEqual(brief['schema'], 'repertica.performance_brief.v1')
        self.assertEqual(brief['formats_planned_not_yet_measured'], {'two-buttons': 1})
        self.assertTrue(brief['how_to_use'])
        self.assertEqual(brief['score_weights']['shares'], 5.0)
        json.dumps(brief)                                                  # serialisable for MCP

    def test_nothing_published_is_a_clean_empty_report(self):
        report = self.service.report()
        self.assertEqual((report['posts_published'], report['posts_compared']), (0, 0))
        self.assertEqual(report['groups'], {})


class TestMcpAndCli(ServiceCase):
    def call(self, name, **arguments):
        reply = rpc_response({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                              'params': {'name': name, 'arguments': arguments}}, self.service)['result']
        text = reply['content'][0]['text']
        return reply['isError'], (text if reply['isError'] else json.loads(text))

    def test_every_tool_declares_whether_it_writes(self):
        for tool in TOOLS:
            self.assertIn('title', tool)
            self.assertEqual(set(tool['annotations']), {'readOnlyHint', 'destructiveHint', 'idempotentHint', 'openWorldHint'})
        by_name = {t['name']: t['annotations'] for t in TOOLS}
        for name in ('repertica_performance_report', 'repertica_post_performance', 'repertica_performance_brief',
                     'repertica_calendar_plan', 'repertica_list_drafts'):
            self.assertTrue(by_name[name]['readOnlyHint'], name)
        for name in ('repertica_sync_insights', 'repertica_tag_post', 'repertica_import_calendar', 'repertica_plan_set',
                     'repertica_schedule_plan', 'repertica_create_carousel'):
            self.assertFalse(by_name[name]['readOnlyHint'], name)
        self.assertTrue(by_name['repertica_publish_carousel']['destructiveHint'])
        self.assertEqual(len({t['name'] for t in TOOLS}), len(TOOLS))

    def test_what_proves_a_human_is_present_is_not_a_tool(self):
        names = ' '.join(t['name'] for t in TOOLS)
        for word in ('approve', 'resolve', 'refresh', 'connect', 'review'):
            self.assertNotIn(word, names)
        self.assertEqual(set(HUMAN_ONLY), {'connect', 'connect-r2', 'refresh-token', 'review', 'approve', 'resolve', 'cloud-setup', 'cloud-off', 'add-account'})

    def test_agent_can_import_label_measure_and_read_back(self):
        with tempfile.TemporaryDirectory() as cal:
            build_calendar(cal)
            failed, results = self.call('repertica_import_calendar', path=cal, time='18:00',
                                        tags={'01': {'format': 'waiting-skeleton'}})
            self.assertFalse(failed)
            self.assertEqual(results['counts'], {'unchanged': 3})                    # a summary, not one row per post
            self.assertEqual((results['total'], results['notable']), (3, []))
            self.assertIn('review', results['next_step'])
        failed, tagged = self.call('repertica_tag_post', ref='02', tags={'format': 'expanding-brain', 'hypothesis': 'prova'})
        self.assertFalse(failed)
        self.assertEqual(tagged['tags']['format'], 'expanding-brain')
        publish_post(self.service, self.drafts['02'], '180000000002', 200, now=datetime.now(timezone.utc))
        self.world['insights']['180000000002'] = {'reach': 2000, 'shares': 40, 'saved': 80, 'follows': 4}
        failed, synced = self.call('repertica_sync_insights')
        self.assertFalse(failed)
        self.assertEqual(synced[0]['status'], 'stored')
        failed, report = self.call('repertica_performance_report', by=['format'], milestone='168')
        self.assertFalse(failed)
        self.assertEqual(report['groups']['format'][0]['value'], 'expanding-brain')
        failed, brief = self.call('repertica_performance_brief')
        self.assertFalse(failed)
        self.assertEqual(brief['posts_compared'], 1)
        failed, one = self.call('repertica_post_performance', ref='02')
        self.assertFalse(failed)
        self.assertEqual(one['comparison']['rank'], 1)

    def test_agent_can_move_and_queue_but_not_approve(self):
        failed, moved = self.call('repertica_plan_set', key='01', when='2099-06-01T10:00')
        self.assertFalse(failed)
        self.assertTrue(moved['planned_at'].startswith('2099-06-01T10:00'))
        failed, queued = self.call('repertica_schedule_plan', dry_run=True)
        self.assertFalse(failed)
        self.assertEqual(queued['queued'], [])                                       # nothing approved, nothing queued
        self.assertEqual(queued['counts'], {'saltato': 3})
        self.assertIn('approvazione', ' '.join(queued['skipped_by_reason']))
        failed, shifted = self.call('repertica_plan_shift', days=1)
        self.assertFalse(failed)
        self.assertTrue(shifted)

    def test_paths_must_be_absolute_existing_folders(self):
        for bad in ('relative/folder', '', str(Path(self._dir.name) / 'missing')):
            failed, message = self.call('repertica_import_calendar', path=bad)
            self.assertTrue(failed, bad)
        failed, message = self.call('repertica_import_folder', path=str(Path(self._cal.name) / '01_2099-05-01_uno'))
        self.assertFalse(failed)

    def test_bad_arguments_are_errors_not_crashes(self):
        self.assertTrue(self.call('repertica_performance_report', milestone='5')[0])
        self.assertTrue(self.call('repertica_tag_post', ref='01', tags={'Bad Key': 'x'})[0])
        self.assertTrue(self.call('repertica_post_performance', ref='nope')[0])

    def test_cli_tag_and_report(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {'REPERTICA_DATA_DIR': d}):
            with tempfile.TemporaryDirectory() as cal:
                build_calendar(cal)
                self.assertEqual(main(['import-calendar', cal, '--time', '18:00', '--tags',
                                       self.write_tags(cal)]), 0)
            out = io.StringIO()
            with patch('sys.stdout', new=out):
                self.assertEqual(main(['tag', '01', 'format=iceberg', 'hook=']), 0)
            self.assertIn('iceberg', out.getvalue())
            out = io.StringIO()
            with patch('sys.stdout', new=out):
                self.assertEqual(main(['report']), 0)
            self.assertIn('PRESTAZIONI DEI CAROSELLI', out.getvalue())
            self.assertEqual(main(['tag', '01', 'senza-uguale']), 2)

    def write_tags(self, folder):
        path = Path(folder).parent / 'tags-test.json'
        path.write_text(json.dumps({'01': {'format': 'waiting-skeleton', 'hook': 'nobody'}}), encoding='utf-8')
        self.addCleanup(lambda: path.unlink(missing_ok=True))
        return str(path)

    def test_mcp_config_prints_commands_and_changes_nothing(self):
        out = io.StringIO()
        with patch('sys.stdout', new=out):
            self.assertEqual(main(['mcp-config']), 0)
        text = out.getvalue()
        self.assertIn('codex mcp add repertica-instagram', text)
        self.assertIn('claude mcp add --scope user', text)
        self.assertIn('repertica_performance_report', text)
        self.assertIn('approve', text)


if __name__ == '__main__':
    unittest.main()


def build_nested_calendar(root):
    """The Studio's 90-day layout: one folder per day, up to three posts, plus a CSV index."""
    rows = [('1', '2099-05-01', '09:00', 'ask', 'Which colour?', 'G01_2099-05-01/1_mattina_which-colour'),
            ('1', '2099-05-01', '13:00', 'lst', 'Signs you are an artist', 'G01_2099-05-01/2_pranzo_signs'),
            ('2', '2099-05-02', '19:00', 'originale', 'Long story', 'G02_2099-05-02/3_sera_long-story')]
    for _, _, _, _, _, folder in rows:
        day, slot = folder.split('/')
        make_post(Path(root) / day, slot, caption=f'Caption {slot}\n\n#repertica', slides=2)
    (Path(root) / 'CALENDARIO.csv').write_text(
        'giorno;data;ora;formato;titolo;slide;cartella\n' +
        '\n'.join(f'{d};{date};{hour};{fmt};"{title}";2;{folder}' for d, date, hour, fmt, title, folder in rows) + '\n',
        encoding='utf-8')
    make_post(root, 'BONUS-A_evergreen', caption='Bonus\n\n#repertica', slides=2)


class TestNestedCalendar(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._cal = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.addCleanup(self._cal.cleanup)
        self.service, _ = ready_service(self._dir.name)
        build_nested_calendar(self._cal.name)

    def test_day_and_slot_folders_become_keyed_posts_with_the_csv_format(self):
        results = {r['key']: r for r in self.service.import_calendar(Path(self._cal.name), 'calendario')}
        self.assertEqual(sorted(results), ['BONUS-A', 'G01-1', 'G01-2', 'G02-3'])
        self.assertEqual({r['status'] for r in results.values()}, {'imported'})
        plan = {e['key']: e for e in self.service.plan()}
        self.assertTrue(plan['G01-1']['planned_at'].startswith('2099-05-01T09:00'))
        self.assertTrue(plan['G01-2']['planned_at'].startswith('2099-05-01T13:00'))
        self.assertTrue(plan['G02-3']['planned_at'].startswith('2099-05-02T19:00'))
        self.assertIsNone(plan['BONUS-A']['planned_at'])
        tags = self.service.store.tags_get(plan['G01-2']['draft_id'])
        self.assertEqual(tags, {'format': 'lst', 'slot': 'pranzo', 'title': 'Signs you are an artist'})

    def test_one_time_for_every_post_is_still_possible(self):
        self.service.import_calendar(Path(self._cal.name), '20:30')
        plan = {e['key']: e for e in self.service.plan()}
        self.assertTrue(plan['G01-1']['planned_at'].startswith('2099-05-01T20:30'))
        self.assertTrue(plan['G01-2']['planned_at'].startswith('2099-05-01T20:30'))

    def test_the_hour_is_never_chosen_for_the_owner(self):
        with self.assertRaises(ValueError) as caught:
            self.service.import_calendar(Path(self._cal.name))
        self.assertIn('--time calendario', str(caught.exception))

    def test_calendar_hours_need_the_csv(self):
        (Path(self._cal.name) / 'CALENDARIO.csv').unlink()
        with self.assertRaises(ValueError) as caught:
            self.service.import_calendar(Path(self._cal.name), 'calendario')
        self.assertIn('orario', str(caught.exception))

    def test_reimport_changes_nothing_and_a_replaced_slot_is_a_new_draft(self):
        first = {r['key']: r for r in self.service.import_calendar(Path(self._cal.name), 'calendario')}
        again = {r['key']: r for r in self.service.import_calendar(Path(self._cal.name), 'calendario')}
        self.assertEqual({r['status'] for r in again.values()}, {'unchanged'})
        old = Path(self._cal.name) / 'G01_2099-05-01' / '2_pranzo_signs'
        old.rename(old.with_name('2_pranzo_new-title'))                 # the producer renamed the post
        (old.with_name('2_pranzo_new-title') / 'caption.txt').write_text('Nuova\n\n#repertica', encoding='utf-8')
        third = {r['key']: r for r in self.service.import_calendar(Path(self._cal.name), 'calendario')}
        self.assertEqual(third['G01-2']['status'], 'updated')
        self.assertNotEqual(third['G01-2']['draft_id'], first['G01-2']['draft_id'])
        self.assertEqual(third['G01-2']['planned_at'], first['G01-2']['planned_at'])

    def test_a_folder_without_a_caption_is_reported_not_fatal(self):
        (Path(self._cal.name) / 'G01_2099-05-01' / '1_mattina_which-colour' / 'caption.txt').unlink()
        results = {r['key']: r for r in self.service.import_calendar(Path(self._cal.name), 'calendario')}
        self.assertEqual(results['G01-1']['status'], 'invalid')
        self.assertEqual(results['G01-2']['status'], 'imported')

    def test_the_plan_can_be_filtered_by_date(self):
        from repertica_instagram.review import select_entries
        self.service.import_calendar(Path(self._cal.name), 'calendario')
        entries = self.service.plan()
        self.assertEqual([e['key'] for e in select_entries(entries, '2099-05-01', '2099-05-01')], ['G01-1', 'G01-2'])
        self.assertEqual([e['key'] for e in select_entries(entries, '2099-05-02')], ['G02-3'])
        self.assertEqual(len(select_entries(entries)), 4)
        with self.assertRaises(ValueError):
            select_entries(entries, 'ieri')

    def test_review_only_walks_the_selected_days(self):
        from repertica_instagram.review import review_plan
        self.service.import_calendar(Path(self._cal.name), 'calendario')
        asked = []
        result = review_plan(self.service, ask=lambda prompt: asked.append(prompt) or '', say=lambda text: None,
                             since='2099-05-02', until='2099-05-02')
        self.assertEqual(result['skipped'], ['G02-3'])
        self.assertEqual(len(asked), 1)


def insert_drafts(service, count, state='draft', start=0):
    """Fast fake rows (no images) to test queries at the size of a 90-day calendar."""
    with service.store.connect() as con:
        for number in range(start, start + count):
            con.execute('INSERT INTO drafts(id,manifest_path,created_at,publish_state) VALUES(?,?,?,?)',
                        (f'd{number:05d}', 'missing.json', f'2026-12-01T00:{number // 60:02d}:{number % 60:02d}+00:00', state))


class TestBigCalendar(unittest.TestCase):
    """Hundreds of posts: nothing may be cut off by a default list size or flood an agent."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.service, _ = ready_service(self._dir.name)

    def test_an_uncertain_draft_is_found_whatever_the_archive_size(self):
        insert_drafts(self.service, 1, state='needs_review')              # the oldest draft is the uncertain one
        insert_drafts(self.service, 260, start=1)
        checks = {c['id']: c for c in self.service.readiness(NOW)['checks']}
        self.assertEqual(checks['review']['status'], 'fail')
        self.assertIn('1 bozza', checks['review']['detail'])

    def test_the_next_jobs_are_never_cut_off(self):
        insert_drafts(self.service, 150)
        with self.service.store.connect() as con:
            for number in range(150):
                con.execute('INSERT INTO jobs(id,draft_id,publish_at,created_at) VALUES(?,?,?,?)',
                            (f'j{number:03d}', f'd{number:05d}', (NOW + timedelta(hours=number + 1)).isoformat(), NOW.isoformat()))
        store = self.service.store
        self.assertTrue(store.scheduled_before((NOW + timedelta(hours=1, minutes=1)).isoformat()))   # job 0, far from the newest 100
        self.assertFalse(store.scheduled_before(NOW.isoformat()))
        listed = self.service.list_scheduled(limit=3)
        self.assertEqual([job['id'] for job in listed], ['j000', 'j001', 'j002'])            # soonest first
        view = self.service.jobs_view('scheduled', 10)
        self.assertEqual((view['total'], view['returned'], view['truncated']), (150, 10, True))
        self.assertNotIn('public_urls', view['jobs'][0])

    def test_finished_jobs_follow_the_ones_still_to_run(self):
        insert_drafts(self.service, 3)
        with self.service.store.connect() as con:
            rows = [('a', 'd00000', 'published', -48), ('b', 'd00001', 'scheduled', 5), ('c', 'd00002', 'missed', -24)]
            for job_id, draft, status, hours in rows:
                con.execute('INSERT INTO jobs(id,draft_id,publish_at,status,created_at) VALUES(?,?,?,?,?)',
                            (job_id, draft, (NOW + timedelta(hours=hours)).isoformat(), status, NOW.isoformat()))
        self.assertEqual([j['id'] for j in self.service.list_scheduled()], ['b', 'c', 'a'])   # to run, then newest history

    def test_drafts_view_counts_and_filters(self):
        insert_drafts(self.service, 40)
        insert_drafts(self.service, 5, state='needs_review', start=40)
        view = self.service.drafts_view(limit=10)
        self.assertEqual((view['total'], view['returned'], view['truncated']), (45, 10, True))
        self.assertEqual(view['by_state'], {'draft': 40, 'needs_review': 5})
        only = self.service.drafts_view('needs_review')
        self.assertEqual((only['total'], only['returned'], only['truncated']), (5, 5, False))

    def calendar(self, days=6, per_day=3):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        rows = []
        for day in range(1, days + 1):
            for slot, (hour, part) in enumerate((('09:00', 'mattina'), ('13:00', 'pranzo'), ('19:00', 'sera'))[:per_day], 1):
                date = f'2099-06-{day:02d}'
                folder = f'G{day:02d}_{date}/{slot}_{part}_post-{day}-{slot}'
                make_post(Path(root.name) / f'G{day:02d}_{date}', f'{slot}_{part}_post-{day}-{slot}', caption=f'Post {day}.{slot}\n\n#repertica', slides=2)
                rows.append(f'{day};{date};{hour};ask;"Post {day}.{slot}";2;{folder}')
        (Path(root.name) / 'CALENDARIO.csv').write_text('giorno;data;ora;formato;titolo;slide;cartella\n' + '\n'.join(rows) + '\n', encoding='utf-8')
        return Path(root.name)

    def test_the_calendar_view_is_bounded_and_filterable(self):
        self.service.import_calendar(self.calendar(), 'calendario')
        view = self.service.plan_view(limit=5)
        self.assertEqual((view['in_calendar'], view['matching'], view['returned'], view['truncated']), (18, 18, 5, True))
        self.assertEqual(view['by_state_all'], {'to_approve': 18})
        self.assertEqual(set(view['entries'][0]), {'key', 'planned_at', 'state', 'slides', 'title', 'format', 'has_note', 'blocker', 'draft_id'})
        day = self.service.plan_view('2099-06-02', '2099-06-02')
        self.assertEqual([e['key'] for e in day['entries']], ['G02-1', 'G02-2', 'G02-3'])
        self.assertEqual(day['entries'][0]['format'], 'ask')
        self.assertEqual(self.service.plan_view(states=['approved'])['matching'], 0)
        rich = self.service.plan_view('2099-06-01', '2099-06-01', detail=True, limit=1)['entries'][0]
        self.assertIn('tags', rich)
        self.assertNotIn('public_urls', json.dumps(rich))
        with self.assertRaises(ValueError):
            self.service.plan_view(since='domani')

    def test_the_whole_plan_stays_small_without_image_addresses(self):
        self.service.import_calendar(self.calendar(days=2), 'calendario')
        first = self.service.plan()[0]
        self.service.approve(first['draft_id'])
        self.assertEqual(self.service.schedule_plan()[0]['result'], 'programmato')
        job = self.service.plan()[0]['job']
        self.assertEqual(set(job), {'id', 'status', 'publish_at', 'attempts', 'media_id', 'last_error'})

    def test_schedule_plan_is_local_and_summarised(self):
        service = self.service
        service.import_calendar(self.calendar(days=2), 'calendario')
        for entry in service.plan()[:4]:
            service.approve(entry['draft_id'])
        before = summarize(service.schedule_plan(dry_run=True))
        self.assertEqual(before['counts'], {'verrebbe programmato': 4, 'saltato': 2})
        self.assertEqual(service.jobs_view()['total'], 0)
        done = summarize(service.schedule_plan())
        self.assertEqual(done['counts'], {'programmato': 4, 'saltato': 2})
        self.assertEqual(done['queued'], ['G01-1', 'G01-2', 'G01-3', 'G02-1'])
        self.assertEqual(list(done['skipped_by_reason']), ['in attesa della tua approvazione (comando review)'])
        again = summarize(service.schedule_plan())
        self.assertEqual(again['counts'], {'già programmato': 4, 'saltato': 2})
        self.assertEqual(service.jobs_view()['by_status'], {'scheduled': 4})

    def test_mcp_answers_stay_compact_at_270_posts(self):
        self.service.import_calendar(self.calendar(days=30), 'calendario')               # 90 posts
        reply = rpc_response({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                              'params': {'name': 'repertica_calendar_plan', 'arguments': {}}}, self.service)['result']
        self.assertFalse(reply['isError'])
        view = json.loads(reply['content'][0]['text'])
        self.assertEqual((view['returned'], view['matching'], view['truncated']), (40, 90, True))
        self.assertLess(len(reply['content'][0]['text']), 14000)                          # the full plan would be ~48 KB

    def test_a_report_names_the_first_waiting_posts_and_counts_the_rest(self):
        service = self.service
        service.import_calendar(self.calendar(days=5), 'calendario')                       # 15 posts
        for number, entry in enumerate(service.plan(), 1):
            publish_post(service, entry['draft_id'], f'18{number:08d}', hours_ago=30)      # none is 7 days old yet
        report = service.report()
        self.assertEqual((report['posts_published'], report['posts_compared']), (15, 0))
        self.assertEqual((len(report['waiting']), report['waiting_total']), (10, 15))
        self.assertEqual((len(report['no_data']), report['no_data_total']), (0, 0))
        self.assertIn('e altri 5 post', analytics.format_report(report))

    def test_the_import_summary_flags_only_what_needs_a_look(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(root, ignore_errors=True))
        make_post(root / 'G01_2099-06-01', '1_mattina_ok', caption='Tutto a posto\n\n#a')
        make_post(root / 'G01_2099-06-01', '2_pranzo_bloccato', caption='Offerte da [FINAL] euro\n\n#b')
        make_post(root / 'G01_2099-06-01', '3_sera_rotto', slides=1, caption='Una sola slide\n\n#c')
        (root / 'CALENDARIO.csv').write_text(
            'giorno;data;ora;formato;titolo;slide;cartella\n'
            '1;2099-06-01;09:00;ask;"Ok";3;G01_2099-06-01/1_mattina_ok\n'
            '1;2099-06-01;13:00;tag;"Bloccato";3;G01_2099-06-01/2_pranzo_bloccato\n'
            '1;2099-06-01;19:00;pov;"Rotto";1;G01_2099-06-01/3_sera_rotto\n', encoding='utf-8')
        summary = summarize_import(self.service.import_calendar(root, 'calendario'))
        self.assertEqual((summary['total'], summary['counts']), (3, {'imported': 2, 'invalid': 1}))
        flagged = {item['key']: item for item in summary['notable']}
        self.assertEqual(set(flagged), {'G01-2', 'G01-3'})                                # the clean post is not listed
        self.assertIn('FINAL', ' '.join(flagged['G01-2']['issues']))
        self.assertEqual(flagged['G01-3']['status'], 'invalid')
        self.assertTrue(summary['first_planned_at'].startswith('2099-06-01T0'))


def fake_row(key, fmt, slot, viral):
    return {'key': key, 'title': 'Post ' + key, 'tags': {'format': fmt, 'slot': slot}, 'features': {},
            'viral_index': viral, 'base': 1000, 'per_1000': {}}


class TestLikeForLike(unittest.TestCase):
    """Formats and time slots are planned together: a slot that carries the strong format must not look strong by itself."""

    def confounded(self):
        rows = []
        for n, v in enumerate([2.0, 2.1, 1.9, 2.0, 2.05, 1.95]):
            rows.append(fake_row(f'a{n}', 'A', 'mattina', v))          # strong format, mostly in the morning
        for n, v in enumerate([2.4, 2.5]):
            rows.append(fake_row(f's{n}', 'A', 'sera', v))             # ...but better in the evening
        for n, v in enumerate([0.5, 0.5]):
            rows.append(fake_row(f'b{n}', 'B', 'mattina', v))          # weak format, mostly in the evening
        for n, v in enumerate([0.6, 0.6, 0.55, 0.65, 0.6, 0.62]):
            rows.append(fake_row(f'c{n}', 'B', 'sera', v))
        return rows

    def test_the_raw_slot_ranking_is_misleading_and_the_like_for_like_one_is_not(self):
        rows = self.confounded()
        baseline = analytics.format_baseline(rows)
        self.assertEqual(set(baseline), {'A', 'B'})
        groups = {g['value']: g for g in analytics.group_rows(rows, 'slot', baseline)}
        self.assertGreater(groups['mattina']['median_viral_index'], groups['sera']['median_viral_index'] * 2)   # raw: morning "wins"
        self.assertGreater(groups['sera']['median_vs_format'], groups['mattina']['median_vs_format'])           # like for like: evening
        ranked = [g['value'] for g in analytics.group_rows(rows, 'slot', baseline)]
        self.assertEqual(ranked, ['sera', 'mattina'])                                                           # ranked like for like
        self.assertEqual(analytics.signals({'slot': analytics.group_rows(rows, 'slot', baseline)}), [])        # no false "double down"
        raw = analytics.signals({'slot': analytics.group_rows(rows, 'slot')})
        self.assertIn(('double_down', 'mattina'), {(s['type'], s['value']) for s in raw})                       # what the raw numbers would claim

    def test_the_format_ranking_itself_is_never_adjusted(self):
        groups = analytics.group_rows(self.confounded(), 'format', analytics.format_baseline(self.confounded()))
        self.assertNotIn('median_vs_format', groups[0])
        self.assertEqual([g['value'] for g in groups], ['A', 'B'])

    def test_a_group_without_a_comparable_format_has_no_like_for_like_value(self):
        rows = self.confounded()[:3] + [fake_row('x1', 'Z', 'extra', 1.0), fake_row('x2', 'Z', 'extra', 1.1)]     # Z has only 2 posts
        group = {g['value']: g for g in analytics.group_rows(rows, 'slot', analytics.format_baseline(rows))}['extra']
        self.assertIsNone(group['median_vs_format'])

    def test_a_format_that_always_shares_one_slot_is_flagged(self):
        pairs = [('originale', 'sera')] * 6 + [('tag', 'mattina')] * 5 + [('tag', 'sera')] * 3 + [('poll', 'sera')] * 3
        pairs += [('two', 'sera')] * 4 + [('two', 'pranzo')] * 2 + [('two', 'mattina')] * 2             # 50%: well spread
        warnings = analytics.concentration(pairs)
        self.assertEqual([(w['format'], w['slot'], w['share'], w['n']) for w in warnings], [('originale', 'sera', 1.0, 6)])
        self.assertIn('non si separano', warnings[0]['why'])                                                    # tag 62%, poll too few
        self.assertEqual([w['format'] for w in analytics.concentration([('tag', 'mattina')] * 2 + [('tag', 'sera')] * 4, 0.65, 5)], ['tag'])  # 67%
        self.assertEqual(analytics.format_balance([]), '')
        self.assertIn('plan-set', analytics.format_balance(warnings))


class TestCalendarMix(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self._cal = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.addCleanup(self._cal.cleanup)
        self.service, _ = ready_service(self._dir.name)
        root = Path(self._cal.name)
        rows = []
        for day in range(1, 7):
            date = f'2099-06-{day:02d}'
            for slot, part, fmt, hour in ((1, 'mattina', 'ask', '09:00'), (2, 'pranzo', 'ask', '13:00'), (3, 'sera', 'pov', '19:00')):
                make_post(root / f'G{day:02d}_{date}', f'{slot}_{part}_p{day}{slot}', caption=f'Post {day}.{slot}\n\n#a', slides=2)       # "pov" only in the evening
                rows.append(f'{day};{date};{hour};{fmt};"Post {day}.{slot}";2;G{day:02d}_{date}/{slot}_{part}_p{day}{slot}')
        (root / 'CALENDARIO.csv').write_text('giorno;data;ora;formato;titolo;slide;cartella\n' + '\n'.join(rows) + '\n', encoding='utf-8')
        self.service.import_calendar(root, 'calendario')

    def test_the_plan_and_the_brief_warn_before_anything_is_approved(self):
        mix = self.service.calendar_mix()
        self.assertEqual(mix['by_format'], {'ask': {'09:00': 6, '13:00': 6}, 'pov': {'19:00': 6}})
        self.assertEqual([(w['format'], w['slot']) for w in mix['warnings']], [('pov', '19:00')])
        view = self.service.plan_view(limit=1)
        self.assertEqual([w['format'] for w in view['balance_warnings']], ['pov'])
        brief = self.service.brief()
        self.assertEqual(brief['calendar_mix']['by_format']['pov'], {'19:00': 6})
        self.assertEqual(brief['formats_planned_not_yet_measured'], {'ask': 12, 'pov': 6})
        self.assertIn('ruota', ' '.join(brief['how_to_use']))

    def test_moving_posts_with_plan_set_updates_the_warning(self):
        for day in (1, 2, 3):                                                  # three of the six "pov" posts at lunch time
            self.service.plan_set(f'G0{day}-3', f'2099-06-0{day}T13:00')
        mix = self.service.calendar_mix()
        self.assertEqual(mix['by_format']['pov'], {'13:00': 3, '19:00': 3})
        self.assertEqual(mix['warnings'], [])                                  # 50%: spread well enough
