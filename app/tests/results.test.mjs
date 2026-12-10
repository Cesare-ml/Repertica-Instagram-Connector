import test from 'node:test';
import assert from 'node:assert/strict';
import {
  MIN_COMPARE, ageText, barScale, comparableDimensions, countText, expectedText, followerCaption, followerSummary,
  groupScore, hintFor, indexLevel, indexText, nextToArrive, sortPosts, validMilestone, validSort, valueName, waitingText,
} from '../src/app/results.ts';

function post(key, published, viral, reach, metrics = {}) {
  return { key, draft_id: `d-${key}`, title: `Post ${key}`, published_at: published, viral_index: viral, reach, metrics };
}

const posts = [
  post('01', '2026-12-01T19:00+01:00', 0.6, 300, { shares: 1, saved: 9 }),
  post('02', '2026-12-03T19:00+01:00', 2.1, 900, { shares: 30, saved: 4 }),
  post('03', '2026-12-05T19:00+01:00', null, null, {}),
  post('04', '2026-12-07T19:00+01:00', 1.0, 500, { shares: 8, saved: 8 }),
];
const keys = list => list.map(p => p.key);

test('the best posts come first and a post without that number goes last', () => {
  assert.deepEqual(keys(sortPosts(posts, 'index')), ['02', '04', '01', '03']);
  assert.deepEqual(keys(sortPosts(posts, 'reach')), ['02', '04', '01', '03']);
  assert.deepEqual(keys(sortPosts(posts, 'shares')), ['02', '04', '01', '03']);
  assert.deepEqual(keys(sortPosts(posts, 'saved')), ['01', '04', '02', '03']);
  assert.deepEqual(keys(sortPosts(posts, 'date')), ['04', '03', '02', '01']);
  assert.deepEqual(keys(posts), ['01', '02', '03', '04'], 'the list it was given is not reordered');
});

test('a remembered choice that no longer exists falls back to the default', () => {
  assert.equal(validMilestone('168'), 168);
  assert.equal(validMilestone(24), 24);
  assert.equal(validMilestone('auto'), 'auto');
  assert.equal(validMilestone('99'), 'auto');
  assert.equal(validMilestone(null), 'auto');
  assert.equal(validSort('saved'), 'saved');
  assert.equal(validSort('boh'), 'index');
});

test('numbers are written the Italian way, and a missing one is a dash, never a zero', () => {
  assert.equal(countText(12345), '12.345');
  assert.equal(countText(0), '0');
  assert.equal(countText(undefined), '—');
  assert.equal(countText(null), '—');
  assert.equal(indexText(1.84), '1,8×');
  assert.equal(indexText(1), '1,0×');
  assert.equal(indexText(null), '—');
  assert.equal(ageText(24), '1 giorno');
  assert.equal(ageText(168), '7 giorni');
});

test('the index is put in words with the same borders as the engine', () => {
  assert.equal(indexLevel(2).label, 'Molto sopra la media');
  assert.equal(indexLevel(1.25).label, 'Sopra la media');
  assert.equal(indexLevel(1.24).label, 'Nella media');
  assert.equal(indexLevel(0.75).label, 'Sotto la media');
  assert.equal(indexLevel(0.75).tone, 'warn');
  assert.equal(indexLevel(null), null);
  assert.equal(MIN_COMPARE, 3);
});

const group = (dimension, value, median, extra = {}) => ({
  dimension, value, n: 4, confidence: 'indicativa', median_viral_index: median, median_reach: 100, ...extra,
});

test('only ways of grouping with something to compare are offered, the useful ones first', () => {
  const groups = {
    hour: [group('hour', '09', 1), group('hour', '18', 1.2)],
    pillar: [group('pillar', 'aste', 1)],
    zeta: [group('zeta', 'a', 1), group('zeta', 'b', 1)],
    format: [group('format', 'meme', 1.5), group('format', 'tip', 0.8)],
  };
  assert.deepEqual(comparableDimensions(groups), ['format', 'hour', 'zeta']);
});

test('a group is ranked like for like when the engine could, and the bars always show the typical post', () => {
  assert.equal(groupScore(group('slot', 'sera', 1.6, { median_vs_format: 1.1 })), 1.1);
  assert.equal(groupScore(group('slot', 'sera', 1.6, { median_vs_format: null })), 1.6);
  assert.equal(barScale([group('format', 'tip', 0.8)]), 2);
  assert.equal(barScale([group('format', 'meme', 3.4)]), 3.4);
  assert.equal(barScale([]), 2);
});

test('values are named for a person, not for the program', () => {
  assert.equal(valueName('weekday', 'ven'), 'Venerdì');
  assert.equal(valueName('hour', '09'), 'Alle 9');
  assert.equal(valueName('slides', '5'), '5 slide');
  assert.equal(valueName('cta', 'nessuna'), 'Senza invito');
  assert.equal(valueName('question', 'sì'), 'Con una domanda');
  assert.equal(valueName('caption_length', '<300'), 'Corto (sotto 300 caratteri)');
  assert.equal(valueName('format', 'meme-carosello'), 'meme-carosello');
});

test('a hint says what to do and on how many posts it rests', () => {
  const more = hintFor({ type: 'double_down', dimension: 'format', value: 'meme-carosello', n: 5, median_viral_index: 1.62, like_for_like: false });
  assert.equal(more.verb, 'Fanne ancora');
  assert.equal(more.text, 'Formato: «meme-carosello» — 5 post, 1,6 volte un post tipico');
  const again = hintFor({ type: 'test_again', dimension: 'slot', value: 'sera', n: 1, median_viral_index: 2, like_for_like: true });
  assert.equal(again.verb, 'Riprovalo');
  assert.equal(again.text, 'Fascia oraria: «sera» — 1 post, 2,0 volte un post tipico a parità di formato');
  assert.equal(hintFor({ type: 'retire_candidate', dimension: 'weekday', value: 'lun', n: 3, median_viral_index: 0.5, like_for_like: false }).tone, 'warn');
});

test('followers are compared with about a week before', () => {
  const week = followerSummary([
    { at: '2026-12-01T10:00+01:00', followers: 100 },
    { at: '2026-12-03T10:00+01:00', followers: 104 },
    { at: '2026-12-10T10:00+01:00', followers: 112 },
  ]);
  assert.deepEqual(week, { now: 112, delta: 8, days: 7 });
  assert.equal(followerCaption(week), 'follower (+8 in 7 giorni)');
  const first = followerSummary([{ at: '2026-12-10T10:00+01:00', followers: 112 }]);
  assert.deepEqual(first, { now: 112, delta: null, days: null });
  assert.equal(followerCaption(first), 'follower');
  assert.equal(followerCaption({ now: 90, delta: -3, days: 1 }), 'follower (−3 in 1 giorno)');
  assert.equal(followerSummary([]), null);
});

test('a waiting post says when its numbers should arrive', () => {
  const now = new Date('2026-12-10T10:00:00+01:00');
  const today = '2026-12-10';
  assert.equal(expectedText('2026-12-10T19:01+01:00', now, today), 'oggi dopo le 19:01');
  assert.equal(expectedText('2026-12-11T09:00+01:00', now, today), 'domani dopo le 09:00');
  assert.equal(expectedText('2026-12-17T09:00+01:00', now, today), 'gio 17 dic dopo le 09:00');
  assert.match(expectedText('2026-12-10T09:00+01:00', now, today), /^in arrivo/);

  const fresh = { no_data: false, has_numbers: false, first_at: '2026-12-10T19:01+01:00', compare_at: '2026-12-16T19:01+01:00' };
  assert.equal(waitingText(fresh, 168, now, today), 'primi numeri oggi dopo le 19:01');
  assert.equal(waitingText({ ...fresh, has_numbers: true }, 168, now, today), 'numeri a 7 giorni: mer 16 dic dopo le 19:01');
  assert.equal(waitingText({ ...fresh, no_data: true }, 168, now, today), 'Instagram non ha dato i numeri');

  const later = { ...fresh, first_at: '2026-12-11T19:01+01:00' };
  assert.equal(nextToArrive([{ ...fresh, no_data: true }, later, fresh]), fresh);
  assert.equal(nextToArrive([{ ...fresh, has_numbers: true }]), null);
});
