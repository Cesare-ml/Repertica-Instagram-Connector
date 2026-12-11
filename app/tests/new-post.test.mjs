import test from 'node:test';
import assert from 'node:assert/strict';
import { addPaths, duration, fillsTheScreen, moved, needsBackground, suggestedWhen } from '../src/app/new-post.ts';
import { contentName, postCode } from '../src/app/format.ts';
import { profilePreview } from '../src/app/profile.ts';

test('photos change place one step at a time, and never fall off the ends', () => {
  assert.deepEqual(moved(['a', 'b', 'c'], 0, 1), ['b', 'a', 'c']);
  assert.deepEqual(moved(['a', 'b', 'c'], 2, -1), ['a', 'c', 'b']);
  assert.deepEqual(moved(['a', 'b'], 0, -1), ['a', 'b']);
  assert.deepEqual(moved(['a', 'b'], 1, 1), ['a', 'b']);
});

test('the background is asked for only when some photo has another shape', () => {
  assert.equal(needsBackground([{ width: 800, height: 1000 }, { width: 1080, height: 1350 }]), false);
  assert.equal(needsBackground([{ width: 800, height: 1000 }, { width: 1600, height: 900 }]), true);
  assert.equal(needsBackground([{ width: 400, height: 1200 }]), true);   // too tall for Instagram on its own
  assert.equal(needsBackground([]), false);
});

test('adding photos skips repeats and stops at twenty', () => {
  assert.deepEqual(addPaths(['a'], ['a', 'b']), { paths: ['a', 'b'], dropped: 0 });
  const many = Array.from({ length: 25 }, (_, i) => `f${i}`);
  const result = addPaths([], many);
  assert.equal(result.paths.length, 20);
  assert.equal(result.dropped, 5);
});

test('the suggested date is tomorrow at six, also at the end of a month', () => {
  assert.equal(suggestedWhen(new Date(2026, 11, 31, 23, 50)), '2027-01-01T18:00');
  assert.equal(suggestedWhen(new Date(2026, 2, 9, 8, 0)), '2026-03-10T18:00');
});

test('how long a video is, and how a post is named', () => {
  assert.equal(duration(8), '0:08');
  assert.equal(duration(125.4), '2:05');
  assert.equal(contentName({ kind: 'reel', slides: [1] }), 'il video');
  assert.equal(contentName({ kind: 'photo', slides: [1] }), 'la foto');
  assert.equal(contentName({ kind: 'carousel', slides: [1, 2, 3] }), 'le 3 slide');
});

test('the internal code of a post made in the app is never shown', () => {
  assert.equal(postCode('DRAFT-655bfae927ed44bd'), 'tuo post');
  assert.equal(postCode('G04-1'), 'G04-1');
  assert.equal(postCode(null, 'bozza'), 'bozza');
});

test('a story needs a margin only when the photo is not shaped like a phone screen', () => {
  assert.equal(fillsTheScreen({ width: 1080, height: 1920 }), true);
  assert.equal(fillsTheScreen({ width: 1080, height: 1350 }), false);
  assert.equal(fillsTheScreen(undefined), false);
  assert.equal(contentName({ kind: 'story', slides: [1], video: 'v.mp4' }), 'il video');
  assert.equal(contentName({ kind: 'story', slides: [1], video: null }), 'la foto');
});

test('stories are not part of the profile grid', () => {
  const entries = [
    { key: '1', draft_id: 'a', kind: 'photo', state: 'published', planned_at: '2026-12-01T10:00:00+01:00' },
    { key: '2', draft_id: 'b', kind: 'story', state: 'published', planned_at: '2026-12-02T10:00:00+01:00' },
    { key: '3', draft_id: 'c', kind: 'story', state: 'scheduled', planned_at: '2026-12-03T10:00:00+01:00' },
  ];
  assert.deepEqual(profilePreview(entries, 10).tiles.map((tile) => tile.item.draft_id), ['a']);
});
