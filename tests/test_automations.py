"""Comment automations: the rules (matching, variables, rotation, validation), the Meta calls they use, and the
database they live in. No network and no real secrets: Meta is a stand-in. The runner has its own file."""
import io
import json
import random
import socket
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from zoneinfo import ZoneInfo

from repertica_instagram import automations as rules
from repertica_instagram.meta import MetaAPI, MetaError, MetaNetworkError, request_never_sent
from repertica_instagram.store import Store

from support import connected_settings

ROME = ZoneInfo('Europe/Rome')
NOW = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)


def good(**changes) -> dict:
    data = {'name': 'Link asta', 'media_id': '17900000000000001', 'media_label': 'Carosello asta',
            'match_mode': 'ANY_TERM', 'keywords': ['info', 'asta'],
            'dm_text': 'Ciao {{username}}! Ecco il link: {{link}}', 'destination_url': 'https://repertica.com/asta',
            'destination_title': 'Asta Repertica', 'reply_enabled': True,
            'reply_variants': ['Ti ho scritto in privato!', 'Controlla i messaggi {{username}}'],
            'dedupe_mode': 'ONCE_PER_USER', 'starts_at': '', 'ends_at': '', 'include_existing': False}
    data.update(changes)
    return data


class TextTests(unittest.TestCase):
    def test_normalization_ignores_accents_case_punctuation_and_emphasis(self):
        self.assertEqual(rules.normalize_text('Mangoooo!'), 'mango')
        self.assertEqual(rules.normalize_text('palla'), 'palla')           # a real double letter is not emphasis
        self.assertEqual(rules.normalize_text('Più INFO, è l\'ora?'), 'piu info e l ora')
        self.assertEqual(rules.normalize_text('Qualità—prezzo'), 'qualita prezzo')
        self.assertEqual(rules.normalize_text('🔥 info 🔥'), 'info')
        self.assertEqual(rules.normalize_text('ＩＮＦＯ'), 'info')              # full-width letters
        self.assertEqual(rules.normalize_text('1000'), '1000')             # digits are never collapsed
        self.assertEqual(rules.normalize_text('  a   b  '), 'a b')
        self.assertEqual(rules.normalize_text(None), '')
        self.assertEqual(rules.normalize_text('İstanbul'), 'istanbul')     # a capital that lowers into letter + mark

    def test_whole_terms_not_parts_of_words(self):
        self.assertTrue(rules.contains_whole_term('vorrei info per favore', 'info'))
        self.assertFalse(rules.contains_whole_term('informazioni', 'info'))
        self.assertFalse(rules.contains_whole_term('x', ''))


class MatchTests(unittest.TestCase):
    def test_any_term_matches_whole_words_only(self):
        self.assertTrue(rules.match_comment('Vorrei info per favore', ['info'], 'ANY_TERM')['matched'])
        self.assertFalse(rules.match_comment('Mi servono informazioni', ['info'], 'ANY_TERM')['matched'])
        self.assertTrue(rules.match_comment('Buon giorno a tutti', ['buon giorno'], 'ANY_TERM')['matched'])
        self.assertTrue(rules.match_comment('INFOOOO', ['info'], 'ANY_TERM')['matched'])

    def test_all_terms_needs_every_word_and_names_the_missing_ones(self):
        both = rules.match_comment('info e prezzo', ['prezzo', 'info'], 'ALL_TERMS')
        self.assertTrue(both['matched'])
        one = rules.match_comment('solo info', ['prezzo', 'info'], 'ALL_TERMS')
        self.assertFalse(one['matched'])
        self.assertEqual(one['missing_keywords'], ['prezzo'])

    def test_exact_comment_and_contains_text(self):
        self.assertTrue(rules.match_comment('Info!', ['info'], 'EXACT_COMMENT')['matched'])
        self.assertFalse(rules.match_comment('info please', ['info'], 'EXACT_COMMENT')['matched'])
        self.assertTrue(rules.match_comment('Informazioni?', ['inform'], 'CONTAINS_TEXT')['matched'])

    def test_the_longest_keyword_wins(self):
        verdict = rules.match_comment('info prezzo', ['info', 'info prezzo'], 'ANY_TERM')
        self.assertEqual(verdict['keyword'], 'info prezzo')
        self.assertEqual(verdict['matched_keywords'], ['info', 'info prezzo'])

    def test_nothing_to_match_is_no_match(self):
        self.assertFalse(rules.match_comment('info', [], 'ANY_TERM')['matched'])
        self.assertFalse(rules.match_comment('info', ['🔥'], 'ANY_TERM')['matched'])      # a word with no letters is ignored
        self.assertFalse(rules.match_comment('', ['info'], 'ANY_TERM')['matched'])
        self.assertFalse(rules.match_comment('info', [], 'ALL_TERMS')['matched'])


class RenderTests(unittest.TestCase):
    LOCAL = datetime(2026, 12, 12, 11, 5, tzinfo=ROME)

    def test_fills_variables_with_or_without_spaces(self):
        out = rules.render_template('Ciao {{ username }}, {{link}}', {'username': 'mario', 'link': 'https://x.it'})
        self.assertEqual(out['rendered'], 'Ciao mario, https://x.it')

    def test_unknown_missing_and_leftover_variables_mean_no_message(self):
        self.assertIsNone(rules.render_template('{{foo}}', {'foo': 'x'})['rendered'])
        self.assertEqual(rules.render_template('{{foo}}', {'foo': 'x'})['unsupported'], ['foo'])
        self.assertEqual(rules.render_template('Ciao {{username}}', {'username': ''})['missing'], ['username'])
        self.assertIsNone(rules.render_template('Ciao {{x y}}', {})['rendered'])
        self.assertEqual(rules.render_template('Ciao {{', {})['rendered'], 'Ciao {{')      # a lone brace is plain text

    def test_text_from_a_stranger_cannot_inject_variables(self):
        comment = {'id': '1', 'username': 'mal{{link}}lory', 'text': 'info {{link}} {{x}}'}
        out = rules.render_dm(good_def(dm_text='{{username}} ha scritto: {{commento}}'), comment, self.LOCAL)
        self.assertEqual(out['text'], 'mal link lory ha scritto: info link x')
        self.assertNotIn('{', out['text'])

    def test_date_and_time_are_local(self):
        out = rules.render_dm(good_def(dm_text='{{data}} {{ora}}'), {'id': '1', 'username': 'a', 'text': 'x'}, self.LOCAL)
        self.assertEqual(out['text'], '12/12/2026 11:05')

    def test_a_missing_name_is_not_papered_over(self):
        out = rules.render_dm(good_def(), {'id': '1', 'username': None, 'text': 'info'}, self.LOCAL)
        self.assertEqual(out['reason'], 'NOT_RENDERABLE')
        self.assertIn('{{username}}', out['detail'])

    def test_the_echo_of_the_comment_shrinks_to_fit_and_a_long_template_is_refused(self):
        definition = good_def(dm_text='a' * 900 + ' {{commento}}')
        out = rules.render_dm(definition, {'id': '1', 'username': 'a', 'text': 'x' * 400}, self.LOCAL)
        self.assertLessEqual(rules.dm_bytes(out['text']), rules.DM_MAX_BYTES)
        self.assertTrue(out['text'].startswith('a' * 900))
        refused = rules.render_dm(good_def(dm_text='a' * 1000 + '{{commento}}'), {'id': '1', 'username': 'a', 'text': 'x'}, self.LOCAL)
        self.assertEqual(refused['reason'], 'DM_TOO_LONG')

    def test_size_is_counted_in_bytes(self):
        self.assertEqual(rules.dm_bytes('è'), 2)
        self.assertEqual(rules.dm_bytes('😀'), 4)

    def test_public_reply_rendering(self):
        definition = good_def()
        text = rules.render_reply(definition, 'Grazie {{username}}', {'id': '1', 'username': 'mario'}, self.LOCAL)
        self.assertEqual(text, 'Grazie mario')
        self.assertIsNone(rules.render_reply(definition, 'Grazie {{link}}', {'id': '1', 'username': 'mario'}, self.LOCAL))


def good_def(**changes) -> dict:
    clean, problems, _ = rules.validate_definition(good(**changes), ROME)
    assert not problems or 'dm_text' in changes, problems
    clean.update({k: v for k, v in changes.items() if k in ('dm_text',)})
    return clean


class RotationTests(unittest.TestCase):
    def test_every_variant_once_per_round_and_no_repeat_at_the_seam(self):
        rng = random.Random(7)
        state, drawn = None, []
        for _ in range(30):
            index, state = rules.next_variant(['a', 'b', 'c'], state, rng)
            drawn.append(index)
        for start in range(0, 30, 3):
            self.assertEqual(sorted(drawn[start:start + 3]), [0, 1, 2])
        for before, after in zip(drawn, drawn[1:]):
            self.assertNotEqual(before, after)

    def test_one_variant_is_always_chosen_and_none_is_an_error(self):
        state = None
        for _ in range(3):
            index, state = rules.next_variant(['solo'], state, random.Random(1))
            self.assertEqual(index, 0)
        with self.assertRaises(ValueError):
            rules.next_variant([], None)

    def test_stale_state_is_cleaned(self):
        index, state = rules.next_variant(['a', 'b'], {'bag': [7, 1, 'x', 0], 'last': 9}, random.Random(1))
        self.assertIn(index, (0, 1))
        self.assertTrue(all(0 <= i < 2 for i in state['bag']))


class ValidationTests(unittest.TestCase):
    def check(self, **changes):
        return rules.validate_definition(good(**changes), ROME)

    def test_a_complete_definition_has_no_problems(self):
        clean, problems, warnings = self.check()
        self.assertEqual((problems, warnings), ([], []))
        self.assertEqual(clean['keywords'], ['info', 'asta'])
        self.assertEqual(clean['dedupe_mode'], 'ONCE_PER_USER')

    def test_what_is_missing_is_named(self):
        _, problems, _ = rules.validate_definition({}, ROME)
        text = ' '.join(problems)
        for part in ('nome', 'post o il reel', 'parola o frase', 'messaggio privato'):
            self.assertIn(part, text)

    def test_each_rule(self):
        cases = [
            ({'name': 'x' * 81}, 'Il nome supera'),
            ({'media_id': 'abc'}, 'Scegli il post'),
            ({'keywords': ['🔥']}, 'né numeri'),
            ({'match_mode': 'CONTAINS_TEXT', 'keywords': ['ab']}, 'troppo corta'),
            ({'keywords': [f'parola{i}' for i in range(31)]}, 'Al massimo 30'),
            ({'dm_text': 'Ciao {{nome}}'}, 'Variabili sconosciute'),
            ({'dm_text': 'Ecco {{link}}', 'destination_url': ''}, 'usa {{link}}'),
            ({'dm_text': 'Leggi {{titolo}}', 'destination_title': ''}, 'usa {{titolo}}'),
            ({'dm_text': 'Ciao {{x y}}'}, 'parentesi graffe'),
            ({'dm_text': 'a' * 1001}, '1000 byte'),
            ({'destination_url': 'http://repertica.com'}, 'https pubblico'),
            ({'destination_url': 'https://localhost/x'}, 'https pubblico'),
            ({'destination_url': 'https://x.it/a b'}, 'https pubblico'),
            ({'reply_variants': []}, 'nessun testo'),
            ({'reply_variants': ['Vai {{link}}']}, 'solo'),
            ({'reply_variants': ['x' * 301]}, 'supera 300'),
            ({'reply_variants': [f'r{i}' for i in range(11)]}, 'Al massimo 10'),
            ({'starts_at': 'ieri'}, 'Data non valida'),
            ({'starts_at': '2026-12-12T10:00', 'ends_at': '2026-12-12T09:00'}, 'dopo l\'inizio'),
        ]
        for changes, fragment in cases:
            with self.subTest(changes=changes):
                _, problems, _ = self.check(**changes)
                self.assertTrue(any(fragment in p for p in problems), (fragment, problems))

    def test_two_byte_messages_are_checked_in_bytes(self):
        _, problems, _ = self.check(dm_text='è' * 600)
        self.assertTrue(any('1000 byte' in p for p in problems))

    def test_warnings_do_not_block(self):
        clean, problems, warnings = self.check(dm_text='Ciao {{username}}')
        self.assertEqual(problems, [])
        self.assertTrue(any('{{link}}' in w for w in warnings))
        _, _, warnings = self.check(keywords=['Info', 'info!'])
        self.assertTrue(any('stessa parola' in w for w in warnings))

    def test_without_the_reply_the_variants_are_kept_but_not_needed(self):
        clean, problems, _ = self.check(reply_enabled=False, reply_variants=[])
        self.assertEqual(problems, [])
        self.assertFalse(clean['reply_enabled'])

    def test_local_dates_become_utc(self):
        clean, problems, _ = self.check(starts_at='2026-12-12T10:00', ends_at='2026-12-13T10:00+00:00')
        self.assertEqual(problems, [])
        self.assertEqual(clean['starts_at'], '2026-12-12T09:00:00+00:00')
        self.assertEqual(clean['ends_at'], '2026-12-13T10:00:00+00:00')

    def test_keywords_may_come_as_text_one_per_line(self):
        clean, _, _ = self.check(keywords='info\n\n  asta  \ninfo')
        self.assertEqual(clean['keywords'], ['info', 'asta'])

    def test_the_digest_covers_what_the_owner_confirms_and_nothing_else(self):
        base, _, _ = self.check()
        renamed, _, _ = self.check(name='Altro nome', media_label='Altra etichetta')
        self.assertEqual(rules.definition_digest(base), rules.definition_digest(renamed))
        for changes in ({'dm_text': 'Ciao {{username}}, link: {{link}}'}, {'keywords': ['info']}, {'media_id': '17900000000000002'},
                        {'reply_variants': ['uno']}, {'dedupe_mode': 'ONCE_PER_COMMENT'}, {'include_existing': True},
                        {'match_mode': 'ALL_TERMS'}, {'ends_at': '2027-01-01T00:00'}, {'reply_enabled': False}):
            changed, _, _ = self.check(**changes)
            self.assertNotEqual(rules.definition_digest(base), rules.definition_digest(changed), changes)

    def test_the_activation_phrase_names_the_automation(self):
        self.assertEqual(rules.activation_phrase('3f9a1c77aabb'), 'ATTIVO 3F9A1C')


class TimeAndKeyTests(unittest.TestCase):
    def test_instagram_timestamps(self):
        self.assertEqual(rules.parse_instagram_time('2026-12-09T10:15:30+0000'), datetime(2026, 12, 9, 10, 15, 30, tzinfo=timezone.utc))
        self.assertEqual(rules.parse_instagram_time('2026-12-09T11:15:30+0100'), datetime(2026, 12, 9, 10, 15, 30, tzinfo=timezone.utc))
        self.assertEqual(rules.parse_instagram_time('2026-12-09T10:15:30Z').hour, 10)
        self.assertEqual(rules.parse_instagram_time('2026-12-09T10:15:30').tzinfo, timezone.utc)
        self.assertIsNone(rules.parse_instagram_time('ieri'))
        self.assertIsNone(rules.parse_instagram_time(None))

    def test_the_person_key_holds_no_name(self):
        by_id = rules.user_key({'user_id': '555', 'username': 'Mario'})
        by_name = rules.user_key({'username': 'Mario'})
        self.assertEqual(rules.user_key({'username': 'MARIO'}), by_name)
        self.assertNotEqual(by_id, by_name)
        self.assertNotIn('mario', by_name.lower())
        self.assertIsNone(rules.user_key({}))

    def test_the_window_starts_at_activation_or_a_week_before(self):
        base = {'activated_at': '2026-12-12T08:00:00+00:00', 'include_existing': False, 'starts_at': None, 'ends_at': None}
        floor, ceiling = rules.window_of(base, NOW)
        self.assertEqual(floor, datetime(2026, 12, 12, 8, 0, tzinfo=timezone.utc))
        self.assertIsNone(ceiling)
        floor, _ = rules.window_of({**base, 'include_existing': True}, NOW)
        self.assertEqual(floor, datetime(2026, 12, 5, 8, 0, tzinfo=timezone.utc))
        floor, ceiling = rules.window_of({**base, 'starts_at': '2026-12-12T09:00:00+00:00', 'ends_at': '2026-12-13T00:00:00+00:00'}, NOW)
        self.assertEqual(floor, datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc))
        self.assertEqual(ceiling, datetime(2026, 12, 13, 0, 0, tzinfo=timezone.utc))

    def test_what_the_owner_sees(self):
        def status(**fields):
            return rules.display_status(fields, NOW)
        self.assertEqual(status(status='draft'), 'draft')
        self.assertEqual(status(status='active'), 'active')
        self.assertEqual(status(status='paused'), 'paused')
        self.assertEqual(status(status='active', starts_at='2026-12-13T00:00:00+00:00'), 'scheduled')
        self.assertEqual(status(status='active', ends_at='2026-12-12T09:00:00+00:00'), 'ended')
        self.assertEqual(status(status='paused', ends_at='2026-12-12T09:00:00+00:00'), 'ended')


class ClassifyTests(unittest.TestCase):
    def kind(self, exc):
        return rules.classify_failure(exc)['kind']

    def test_what_a_failure_means(self):
        self.assertEqual(self.kind(MetaNetworkError('x', before_send=True)), 'offline')
        self.assertEqual(self.kind(MetaNetworkError('x', before_send=False)), 'uncertain')
        self.assertEqual(self.kind(MetaError('x', status=429)), 'rate')
        self.assertEqual(self.kind(MetaError('x', status=400, code=613)), 'rate')
        self.assertEqual(self.kind(MetaError('x', status=200, code=4)), 'rate')
        self.assertEqual(self.kind(MetaError('x', status=401)), 'token')
        self.assertEqual(self.kind(MetaError('x', status=400, code=190)), 'token')
        self.assertEqual(self.kind(MetaError('x', status=503)), 'server')
        self.assertEqual(self.kind(MetaError('x', status=400, code=100)), 'refused')
        self.assertEqual(self.kind(MetaError('x', status=403, code=10)), 'refused')
        self.assertEqual(self.kind(MetaError('Risposta Meta non valida')), 'uncertain')
        self.assertEqual(self.kind(ValueError('mio errore')), 'refused')

    def test_a_refusal_has_a_signature_for_the_circuit_breaker(self):
        self.assertEqual(rules.classify_failure(MetaError('x', status=400, code=100, subcode=33))['signature'], (400, 100, 33))


class Response:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def read(self, *args):
        return json.dumps(self.data).encode()


def http_error(status, body):
    return HTTPError('https://graph.facebook.com/x', status, 'err', {}, io.BytesIO(json.dumps(body).encode()))


class MetaCallTests(unittest.TestCase):
    def api(self, handler, **changes):
        settings = replace(connected_settings('/tmp'), api_mode='unified', **changes)
        return MetaAPI(settings, opener=handler, sleep=lambda _: None)

    def test_a_private_reply_is_a_json_post_to_the_messages_edge(self):
        seen = []

        def opener(request, timeout):
            seen.append(request)
            return Response({'recipient_id': '555', 'message_id': 'mid.1'})
        out = self.api(opener).private_reply('17900000000000099', '  Ciao è!  ')
        request = seen[0]
        self.assertEqual(out, {'recipient_id': '555', 'message_id': 'mid.1'})
        self.assertEqual(request.get_method(), 'POST')
        self.assertEqual(request.full_url, 'https://graph.facebook.com/v27.0/180000000001/messages')
        self.assertEqual(request.get_header('Content-type'), 'application/json')
        self.assertEqual(json.loads(request.data.decode('utf-8')),
                         {'recipient': {'comment_id': '17900000000000099'}, 'message': {'text': 'Ciao è!'}})
        self.assertEqual(request.get_header('Authorization'), 'Bearer FAKE_TOKEN')

    def test_a_private_reply_refuses_nonsense_before_calling_meta(self):
        def opener(request, timeout):
            raise AssertionError('no call expected')
        api = self.api(opener)
        for comment, text in (('abc', 'x'), ('17900000000000099', ''), ('17900000000000099', '  '),
                              ('17900000000000099', 'a' * 1001), ('17900000000000099', 'è' * 501)):
            with self.assertRaises(ValueError):
                api.private_reply(comment, text)

    def test_public_reply_is_a_form_post_to_the_comment(self):
        seen = []

        def opener(request, timeout):
            seen.append(request)
            return Response({'id': '17900000000000777'})
        api = self.api(opener)
        self.assertEqual(api.post_comment_reply('17900000000000099', 'Grazie!')['id'], '17900000000000777')
        self.assertEqual(seen[0].full_url, 'https://graph.facebook.com/v27.0/17900000000000099/replies')
        self.assertEqual(seen[0].data.decode(), 'message=Grazie%21')

    def test_the_assistants_reply_tool_still_needs_the_switch(self):
        api = self.api(lambda request, timeout: Response({'id': '1'}))
        with self.assertRaises(ValueError):
            api.reply_comment('17900000000000099', 'Grazie!')
        enabled = replace(connected_settings('/tmp'), api_mode='unified', allow_replies=True)
        self.assertEqual(MetaAPI(enabled, opener=lambda request, timeout: Response({'id': '9'})).reply_comment('17900000000000099', 'ok'), {'id': '9'})

    def test_comments_come_back_in_one_shape(self):
        urls = []

        def opener(request, timeout):
            urls.append(request.full_url)
            return Response({'data': [
                {'id': '1790000000001', 'text': 'info', 'timestamp': '2026-12-12T09:55:00+0000', 'username': 'mario',
                 'from': {'id': '555', 'username': 'mario'}},
                {'id': '1790000000002', 'text': 'ciao', 'timestamp': '2026-12-12T09:50:00+0000', 'username': 'anna'},
                {'text': 'senza id'}, 'rumore'],
                'paging': {'cursors': {'after': 'CURSOR2'}, 'next': 'https://graph.facebook.com/next'}})
        page = self.api(opener).list_comments('17900000000000001', limit=500, after='CURSOR1')
        self.assertEqual([c['id'] for c in page['data']], ['1790000000001', '1790000000002'])
        self.assertEqual(page['data'][0]['user_id'], '555')
        self.assertIsNone(page['data'][1]['user_id'])
        self.assertEqual(page['next'], 'CURSOR2')
        self.assertIn('limit=50', urls[0])
        self.assertIn('after=CURSOR1', urls[0])
        self.assertIn('from%7Bid%2Cusername%7D', urls[0])

    def test_the_last_page_has_no_cursor(self):
        page = self.api(lambda request, timeout: Response({'data': [], 'paging': {'cursors': {'after': 'X'}}})).list_comments('17900000000000001')
        self.assertEqual(page, {'data': [], 'next': None})

    def test_if_meta_refuses_the_commenter_field_the_plain_request_is_tried(self):
        urls = []

        def opener(request, timeout):
            urls.append(request.full_url)
            if 'from' in request.full_url:
                raise http_error(400, {'error': {'type': 'OAuthException', 'code': 100, 'message': 'Tried accessing nonexisting field (from)'}})
            return Response({'data': [{'id': '1790000000001', 'text': 'info', 'timestamp': '2026-12-12T09:55:00+0000', 'username': 'mario'}]})
        page = self.api(opener).list_comments('17900000000000001')
        self.assertEqual(len(urls), 2)
        self.assertEqual(page['data'][0]['username'], 'mario')

    def test_other_refusals_are_not_retried_with_another_field_list(self):
        urls = []

        def opener(request, timeout):
            urls.append(request.full_url)
            raise http_error(403, {'error': {'type': 'OAuthException', 'code': 10, 'message': '(#10) Application does not have permission'}})
        with self.assertRaises(MetaError) as caught:
            self.api(opener).list_comments('17900000000000001')
        self.assertEqual(len(urls), 1)
        self.assertEqual((caught.exception.status, caught.exception.code), (403, 10))

    def test_errors_carry_what_meta_answered_and_never_the_token(self):
        def opener(request, timeout):
            raise http_error(400, {'error': {'type': 'OAuthException', 'code': 100, 'error_subcode': 2534014,
                                              'message': 'Bad FAKE_TOKEN here'}})
        with self.assertRaises(MetaError) as caught:
            self.api(opener).private_reply('17900000000000099', 'ciao')
        error = caught.exception
        self.assertEqual((error.status, error.code, error.subcode, error.kind), (400, 100, 2534014, 'OAuthException'))
        self.assertNotIn('FAKE_TOKEN', str(error))

    def test_an_error_inside_a_200_answer_keeps_its_code(self):
        api = self.api(lambda request, timeout: Response({'error': {'message': 'slow down', 'code': 613}}))
        with self.assertRaises(MetaError) as caught:
            api.private_reply('17900000000000099', 'ciao')
        self.assertEqual(caught.exception.code, 613)
        self.assertIsNone(caught.exception.status)

    def test_transport_errors_say_whether_the_request_could_have_left(self):
        def refused(request, timeout):
            raise URLError(ConnectionRefusedError())

        def no_name(request, timeout):
            raise URLError(socket.gaierror(11001, 'getaddrinfo failed'))

        def reset(request, timeout):
            raise ConnectionResetError()

        def slow(request, timeout):
            raise TimeoutError()
        for handler, before in ((refused, True), (no_name, True), (reset, False), (slow, False)):
            with self.subTest(handler=handler.__name__):
                with self.assertRaises(MetaNetworkError) as caught:
                    self.api(handler).private_reply('17900000000000099', 'ciao')
                self.assertEqual(caught.exception.before_send, before)

    def test_request_never_sent_rules(self):
        self.assertTrue(request_never_sent(URLError(socket.gaierror())))
        self.assertTrue(request_never_sent(URLError(ConnectionRefusedError())))
        self.assertFalse(request_never_sent(TimeoutError()))
        self.assertFalse(request_never_sent(ConnectionResetError()))
        self.assertFalse(request_never_sent(URLError('boh')))

    def test_the_post_catalog(self):
        def opener(request, timeout):
            return Response({'data': [{'id': '17900000000000001', 'caption': 'Asta', 'media_type': 'CAROUSEL_ALBUM',
                                       'media_product_type': 'FEED', 'timestamp': '2026-12-10T08:00:00+0000',
                                       'permalink': 'https://www.instagram.com/p/abc/', 'comments_count': 4}, {'caption': 'senza id'}]})
        items = self.api(opener).media_catalog(30)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['permalink'], 'https://www.instagram.com/p/abc/')


class SchemaTests(unittest.TestCase):
    def test_an_older_database_gets_the_new_tables_and_keeps_its_posts(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            con = sqlite3.connect(base / 'repertica.db')
            con.executescript('''CREATE TABLE drafts (id TEXT PRIMARY KEY, manifest_path TEXT NOT NULL, created_at TEXT NOT NULL,
                approved_digest TEXT, approved_at TEXT, publish_state TEXT NOT NULL DEFAULT 'draft', media_id TEXT,
                published_at TEXT, last_error TEXT);
                INSERT INTO drafts(id,manifest_path,created_at) VALUES('d1','x','2026-01-01T00:00:00+00:00');''')
            con.commit()
            con.close()
            store = Store(base)
            with store.connect() as con:
                names = {row['name'] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for table in ('automations', 'automation_events', 'automation_media', 'automation_state'):
                self.assertIn(table, names)
            self.assertEqual(store.record('d1')['id'], 'd1')
            Store(base)             # opening again changes nothing and does not fail


if __name__ == '__main__':
    unittest.main()
