import test from 'node:test';
import assert from 'node:assert/strict';
import {
  AHEAD_ALL, AHEAD_CHOICES, AHEAD_DEFAULT, CUT_PER_SIDE, aheadLabel, pillText, profilePreview, validAhead,
} from '../src/app/profile.ts';

function item(key, date, time, state = 'to_approve', extra = {}) {
  return {
    key, draft_id: `d-${key}`, planned_at: date ? `${date}T${time}:00+01:00` : null, state, blockers: [], slides: 3,
    job: null, last_error: null, edited: false, past: false, title: `Post ${key}`, excerpt: `Testo ${key}`,
    has_notes: false, when: { date, time: date ? time : null, weekday: date ? 3 : null }, thumb: null, ...extra,
  };
}

const keys = preview => preview.tiles.map(tile => tile.item.key);

// Three published posts (oldest 01), then five still to come, the way the engine lists them: by date.
const calendar = [
  item('01', '2026-12-01', '09:00', 'published'),
  item('02', '2026-12-03', '09:00', 'published'),
  item('03', '2026-12-06', '09:00', 'published'),
  item('04', '2026-12-10', '09:00', 'scheduled'),
  item('05', '2026-12-12', '18:00', 'approved'),
  item('06', '2026-12-15', '09:00', 'to_approve'),
  item('07', '2026-12-18', '09:00', 'to_approve'),
  item('08', '2026-12-21', '09:00', 'to_approve'),
];

test('the page lists the newest post first, the way Instagram does', () => {
  const preview = profilePreview(calendar, AHEAD_ALL);
  assert.deepEqual(keys(preview), ['08', '07', '06', '05', '04', '03', '02', '01']);
  assert.deepEqual(preview.tiles.map(t => t.live), [false, false, false, false, false, true, true, true]);
  assert.deepEqual([preview.live, preview.planned, preview.later, preview.undated], [3, 5, 0, 0]);
});

test('the horizon adds the next posts only: the soonest ones, the farthest of them on top', () => {
  const preview = profilePreview(calendar, 2);
  assert.deepEqual(keys(preview), ['05', '04', '03', '02', '01']);
  assert.deepEqual([preview.live, preview.planned, preview.later], [3, 2, 3]);
});

test('with no horizon the page is what is published today', () => {
  const preview = profilePreview(calendar, 0);
  assert.deepEqual(keys(preview), ['03', '02', '01']);
  assert.ok(preview.tiles.every(tile => tile.live));
  assert.equal(preview.later, 5);
  assert.deepEqual(keys(profilePreview(calendar, -4)), ['03', '02', '01']);
});

test('a horizon longer than the calendar just shows everything', () => {
  assert.equal(profilePreview(calendar, 60).tiles.length, 8);
  assert.equal(profilePreview(calendar, 60).later, 0);
});

test('a calendar with nothing in it gives an empty page, not an error', () => {
  const preview = profilePreview([], 12);
  assert.deepEqual(preview.tiles, []);
  assert.deepEqual([preview.live, preview.planned, preview.later, preview.undated], [0, 0, 0, 0]);
});

test('posts without a day have no place in the grid but are counted', () => {
  const preview = profilePreview([...calendar, item('09', null, null), item('10', null, null, 'blocked')], AHEAD_ALL);
  assert.equal(preview.tiles.length, 8);
  assert.equal(preview.undated, 2);
});

test('a published post without a date goes to the end, as the oldest', () => {
  const preview = profilePreview([item('00', null, null, 'published'), ...calendar], 0);
  assert.deepEqual(keys(preview), ['03', '02', '01', '00']);
  assert.equal(preview.undated, 0);
});

test('the order comes from the dates, not from the order the posts arrive in', () => {
  const shuffled = [calendar[5], calendar[0], calendar[7], calendar[3], calendar[1], calendar[6], calendar[4], calendar[2]];
  assert.deepEqual(keys(profilePreview(shuffled, AHEAD_ALL)), ['08', '07', '06', '05', '04', '03', '02', '01']);
});

test('dates are compared as moments, so the night the clocks go back does not swap two posts', () => {
  // 02:30 at +02:00 is 00:30 UTC; 02:10 at +01:00 (after the change) is 01:10 UTC: B comes later although its text is smaller.
  const first = item('A', '2026-10-25', '02:30', 'to_approve', { planned_at: '2026-10-25T02:30:00+02:00' });
  const later = item('B', '2026-10-25', '02:10', 'to_approve', { planned_at: '2026-10-25T02:10:00+01:00' });
  assert.deepEqual(keys(profilePreview([later, first], AHEAD_ALL)), ['B', 'A']);
});

test('posts at the same moment keep the order they came in', () => {
  const same = [item('X', '2026-12-10', '09:00'), item('Y', '2026-12-10', '09:00'), item('Z', '2026-12-10', '09:00')];
  assert.deepEqual(keys(profilePreview(same, AHEAD_ALL)), ['Z', 'Y', 'X']);
});

test('a missed or failed post is still to come: it takes its place by its date, not on the profile', () => {
  const trouble = [
    item('M', '2026-12-08', '09:00', 'missed', { past: true }),
    item('F', '2026-12-09', '09:00', 'failed', { past: true }),
    item('R', '2026-12-09', '12:00', 'needs_review', { past: true }),
    item('P', '2026-12-05', '09:00', 'published', { past: true }),
  ];
  const preview = profilePreview(trouble, AHEAD_ALL);
  assert.deepEqual(keys(preview), ['R', 'F', 'M', 'P']);
  assert.deepEqual(preview.tiles.map(t => t.live), [false, false, false, true]);
});

test('every choice of the selector is a number the preview understands, and the labels read well', () => {
  assert.equal(aheadLabel(0), 'Oggi, solo i già pubblicati');
  assert.equal(aheadLabel(12), 'Dopo i prossimi 12 post');
  assert.equal(aheadLabel(AHEAD_ALL), 'A calendario completato');
  assert.ok(AHEAD_CHOICES.includes(AHEAD_DEFAULT));
  assert.deepEqual([...AHEAD_CHOICES].sort((a, b) => a - b), [...AHEAD_CHOICES]);
  for (const choice of AHEAD_CHOICES) assert.equal(validAhead(choice), choice);
});

test('a remembered horizon that is not on the list falls back to the default', () => {
  assert.equal(validAhead('9'), 9);
  assert.equal(validAhead('7'), AHEAD_DEFAULT);
  assert.equal(validAhead(null), AHEAD_DEFAULT);
  assert.equal(validAhead('abc'), AHEAD_DEFAULT);
  assert.equal(validAhead(undefined), AHEAD_DEFAULT);
});

test('the grid cuts 3.125% of the slide at each side: a 4:5 slide shown as 3:4', () => {
  assert.equal(CUT_PER_SIDE, 0.03125);
  assert.equal(Math.round(1080 * (1 - 2 * CUT_PER_SIDE)), 1013);        // the width that stays: about 1013 px of 1080
  assert.equal(Math.round(1350 * 3 / 4), 1013);                        // exactly what a 3:4 picture of that height is
});

test('the label on a planned cover has the day and the time, without the weekday', () => {
  assert.deepEqual(pillText(item('04', '2026-12-10', '09:00'), '2026-12-09'), { day: '10 dic', time: '09:00' });
  assert.deepEqual(pillText(item('50', '2027-03-09', '18:30'), '2026-12-09'), { day: '9 mar 2027', time: '18:30' });
  assert.deepEqual(pillText(item('99', null, null), '2026-12-09'), { day: 'senza data', time: '' });
});
