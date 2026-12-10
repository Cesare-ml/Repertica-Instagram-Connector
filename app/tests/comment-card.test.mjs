import test from 'node:test';
import assert from 'node:assert/strict';
import {
  DEFAULT_STYLE, FORMATS, cleanStyle, linesThatFit, maskUsername, replyLabel, truncateCharacters, wrapLines,
} from '../src/app/comment-card.ts';

// Every letter 10 wide: enough to test where the lines break.
const ruler = { measureText: (text) => ({ width: [...text].length * 10 }) };

test('names are partly masked', () => {
  assert.equal(maskUsername('@mario.rossi', 'DISCREET'), 'mar••••••si');
  assert.equal(maskUsername('anna', 'DISCREET'), 'anna');
  assert.equal(maskUsername('mario.rossi', 'ORIGINAL'), 'mario.rossi');
  assert.equal(replyLabel('mario.rossi', 'ANONYMOUS'), 'Risposta a utente Instagram');
  assert.equal(replyLabel('', 'ORIGINAL'), 'Risposta a @utente');
});

test('a long comment is cut with an ellipsis on the last line', () => {
  const result = wrapLines(ruler, 'uno due tre quattro cinque sei sette', 100, 2);
  assert.equal(result.lines.length, 2);
  assert.ok(result.truncated);
  assert.ok(result.lines[1].endsWith('…'));
  assert.ok(result.lines.every((line) => line.length <= 10));
  assert.deepEqual(wrapLines(ruler, 'ciao a tutti', 200, 2), { lines: ['ciao a tutti'], truncated: false });
});

test('at most 220 characters', () => {
  assert.equal(truncateCharacters('a'.repeat(300)).text.length, 220);
  assert.equal(truncateCharacters('  ').text, 'Commento Instagram');
});

test('big text fits fewer lines, and saved settings are made safe', () => {
  assert.equal(linesThatFit(DEFAULT_STYLE), 2);
  assert.ok(linesThatFit({ ...DEFAULT_STYLE, maxLines: 5, fontSize: 64 }) < 5);
  assert.equal(linesThatFit({ ...DEFAULT_STYLE, format: 'STORY', maxLines: 5 }), 5);
  assert.deepEqual(cleanStyle({ format: 'NOPE', fontSize: 900, maxLines: 'x' }), { ...DEFAULT_STYLE, fontSize: 64 });
  assert.equal(FORMATS.STORY.height, 1920);
});
