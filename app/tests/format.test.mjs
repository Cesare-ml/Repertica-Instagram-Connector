import test from 'node:test';
import assert from 'node:assert/strict';
import {
  CAPTION_LIMITS, FILTERS, captionCounts, captionProblem, countByFilter, dayLabel, dayText, daysBetween,
  filterItems, firstUpcoming, groupByDay, isMovable, movableNeighbour, phraseMatches, plain, plural, stateInfo,
  todayIn, toInputValue, whenText,
} from '../src/app/format.ts';

function item(key, date, time, state = 'to_approve', extra = {}) {
  return {
    key, draft_id: `d-${key}`, planned_at: date ? `${date}T${time}+01:00` : null, state, blockers: [], slides: 3,
    job: null, last_error: null, edited: false, past: false, title: `Post ${key}`, excerpt: `Testo ${key}`,
    has_notes: false, when: { date, time: date ? time : null, weekday: date ? 3 : null }, thumb: null, ...extra,
  };
}

test('days are labelled relative to today and carry the year only when it differs', () => {
  assert.equal(dayText('2026-12-10', '2026-12-09'), 'gio 10 dic');
  assert.equal(dayText('2027-03-09', '2026-12-09'), 'mar 9 mar 2027');
  assert.equal(dayLabel('2026-12-09', '2026-12-09'), 'Oggi · mer 9 dic');
  assert.equal(dayLabel('2026-12-10', '2026-12-09'), 'Domani · gio 10 dic');
  assert.equal(dayLabel('2026-12-08', '2026-12-09'), 'Ieri · mar 8 dic');
  assert.equal(dayLabel('2026-12-12', '2026-12-09'), 'Sab 12 dic');
  assert.equal(dayLabel(null, '2026-12-09'), 'Senza data');
});

test('day arithmetic crosses months and years', () => {
  assert.equal(daysBetween('2026-12-31', '2027-01-01'), 1);
  assert.equal(daysBetween('2027-03-09', '2026-12-10'), -89);
  assert.equal(daysBetween('2026-03-28', '2026-03-30'), 2);       // the clocks change that night: still whole days
});

test('today is read in the calendar time zone, not in the PC one', () => {
  const lateEvening = new Date('2026-12-09T23:30:00Z');
  assert.equal(todayIn('Europe/Rome', lateEvening), '2026-12-10');
  assert.equal(todayIn('America/New_York', lateEvening), '2026-12-09');
  assert.match(todayIn('Not/AZone', lateEvening), /^\d{4}-\d{2}-\d{2}$/);
});

test('posts are cut into days in the engine order, undated ones last', () => {
  const items = [item('A', '2026-12-10', '09:00'), item('B', '2026-12-10', '13:00'), item('C', '2026-12-11', '09:00'), item('X', null, null)];
  const groups = groupByDay(items, '2026-12-09');
  assert.deepEqual(groups.map(g => [g.date, g.items.length]), [['2026-12-10', 2], ['2026-12-11', 1], [null, 1]]);
  assert.equal(groups[0].label, 'Domani · gio 10 dic');
  assert.equal(firstUpcoming(groups, '2026-12-11'), '2026-12-11');
  assert.equal(firstUpcoming(groups, '2027-01-01'), null);
});

test('filters count and match by state, and the search ignores accents and case', () => {
  const items = [item('1', '2026-12-10', '09:00', 'to_approve', { title: 'Caffè con gli artisti' }),
    item('2', '2026-12-10', '13:00', 'scheduled'), item('3', '2026-12-10', '18:00', 'missed'), item('4', '2026-12-11', '09:00', 'published')];
  const counts = countByFilter(items);
  assert.deepEqual([counts['all'], counts['to_approve'], counts['scheduled'], counts['attention'], counts['published']], [4, 1, 1, 1, 1]);
  assert.deepEqual(filterItems(items, 'attention', '').map(i => i.key), ['3']);
  assert.deepEqual(filterItems(items, 'all', 'CAFFE').map(i => i.key), ['1']);
  assert.deepEqual(filterItems(items, 'all', 'post 2').map(i => i.key), ['2']);
  assert.equal(filterItems(items, 'all', '').length, 4);
  assert.equal(plain('Perché È così'), 'perche e cosi');
  assert.ok(FILTERS.every(f => f.id && f.label));
});

test('only unpublished posts with a future time can be moved', () => {
  assert.equal(isMovable(item('1', '2026-12-10', '09:00', 'to_approve')), true);
  assert.equal(isMovable(item('2', '2026-12-10', '09:00', 'scheduled')), true);
  assert.equal(isMovable(item('3', '2026-12-10', '09:00', 'published')), false);
  assert.equal(isMovable(item('4', '2026-12-10', '09:00', 'to_approve', { past: true })), false);
  assert.equal(isMovable(item('5', null, null, 'to_approve')), false);
  assert.equal(isMovable(item(null, '2026-12-10', '09:00', 'to_approve')), false);
});

test('"one place earlier/later" skips posts that cannot move', () => {
  const items = [item('1', '2026-12-10', '09:00', 'published'), item('2', '2026-12-10', '13:00'), item('3', '2026-12-10', '18:00', 'published'),
    item('4', '2026-12-11', '09:00'), item('5', '2026-12-11', '13:00')];
  assert.equal(movableNeighbour(items, '4', -1), '2');
  assert.equal(movableNeighbour(items, '2', -1), null);
  assert.equal(movableNeighbour(items, '4', 1), '5');
  assert.equal(movableNeighbour(items, '5', 1), null);
  assert.equal(movableNeighbour(items, '1', 1), null);
  assert.equal(movableNeighbour(items, '99', 1), null);
});

test('caption counters follow the engine rules', () => {
  const counts = captionCounts('Ciao @repertica #arte #design\n[N]');
  assert.deepEqual([counts.hashtags, counts.mentions, counts.placeholders], [2, 1, ['[N]']]);
  assert.equal(captionCounts('scrivici a info@example.com oppure a ciao@x.it').mentions, 0);     // e-mail, not a tag
  assert.equal(captionCounts('Seguici @repertica.studio, poi @repertica.').mentions, 2);
  assert.equal(captionCounts('#caffè e #arte_moderna').hashtags, 2);
  assert.equal(captionCounts('&#39; non è un hashtag').hashtags, 0);
  assert.deepEqual(captionCounts('Ha raggiunto €[FINAL] con [N] offerte [FINAL] TODO').placeholders, ['[FINAL]', '[N]', 'TODO']);
  assert.deepEqual(captionCounts('Offerte [nota] e URL [1]').placeholders, []);
  assert.equal(captionCounts(undefined).length, 0);
});

test('a caption problem is said in plain words before the engine has to refuse it', () => {
  const limits = CAPTION_LIMITS;
  assert.equal(captionProblem(captionCounts('ok #a'), 'ok #a'), null);
  assert.match(captionProblem(captionCounts('  '), '  '), /vuota/);
  const long = 'x'.repeat(limits.length + 1);
  assert.match(captionProblem(captionCounts(long), long), /Troppo lunga: 2201/);
  const tags = Array.from({ length: 31 }, (_, i) => `#t${i}`).join(' ');
  assert.match(captionProblem(captionCounts(tags), tags), /Troppi hashtag: 31 su 30/);
  const mentions = Array.from({ length: 21 }, (_, i) => `@a${i}`).join(' ');
  assert.match(captionProblem(captionCounts(mentions), mentions), /Troppe menzioni/);
});

test('small helpers', () => {
  assert.equal(toInputValue('2026-12-10T09:00+01:00'), '2026-12-10T09:00');
  assert.equal(toInputValue(null), '');
  assert.equal(whenText({ date: '2026-12-10', time: '09:00', weekday: 3 }, '2026-12-09'), 'gio 10 dic · 09:00');
  assert.equal(whenText({ date: null, time: null, weekday: null }, '2026-12-09'), 'Senza data');
  assert.equal(plural(1, 'post', 'post'), '1 post');
  assert.equal(plural(3, 'giorno', 'giorni'), '3 giorni');
  assert.equal(phraseMatches('  APPROVO G01-1 ', 'APPROVO G01-1'), true);
  assert.equal(phraseMatches('approvo g01-1', 'APPROVO G01-1'), false);
  assert.equal(stateInfo('scheduled').tone, 'ok');
  assert.equal(stateInfo('something_new').label, 'something_new');
});
