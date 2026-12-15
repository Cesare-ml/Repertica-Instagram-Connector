import test from 'node:test';
import assert from 'node:assert/strict';
import { CHAT_FILTERS, TASK_PROMPT, byteCount, canSend, canWrite, messageText, previewLine, shortWhen, userName, waitingText } from '../src/app/chats.ts';

const message = (kind, text = '', from = 'them') => ({ at: '2026-12-13 10:00', from, kind, text });
const chat = (messages, extra = {}) => ({ user: 'giulia', unreadable: false, messages, ...extra });

test('a message that is not words is said in words', () => {
  assert.equal(messageText(message('text', 'Quanto costa?')), 'Quanto costa?');
  assert.equal(messageText(message('mention')), 'Ti ha menzionato in una storia');
  assert.equal(messageText(message('mention', '', 'me')), 'Menzione in una storia');
  assert.equal(messageText(message('story_reply')), 'Reazione a una tua storia');
  assert.equal(messageText(message('media', 'foto, audio')), '[foto, audio]');
  assert.equal(messageText(message('card', 'Offerta')), 'Contenuto condiviso: Offerta');
  assert.match(messageText(message('other')), /solo su Instagram/);
});

test('the line of the list says who wrote last', () => {
  assert.equal(previewLine(chat([message('text', 'ciao'), message('text', 'ecco', 'me')])), 'Tu: ecco');
  assert.match(previewLine(chat([], { unreadable: true })), /non permette/);
  assert.equal(previewLine(chat([])), '');
  assert.equal(userName({ user: null }), 'utente senza nome');
});

test('how long someone has been waiting, and when a message arrived', () => {
  assert.equal(waitingText(0), 'da meno di un\'ora');
  assert.equal(waitingText(1), 'da un\'ora');
  assert.equal(waitingText(30), 'da 30 ore');
  assert.equal(waitingText(72), 'da 3 giorni');
  assert.equal(waitingText(null), '');
  const now = '2027-01-01 09:00';
  assert.equal(shortWhen('2027-01-01 08:15', now), 'oggi 08:15');
  assert.equal(shortWhen('2026-12-31 23:00', now), 'ieri 23:00');
  assert.equal(shortWhen('2026-12-05 10:30', now), '5 dic 10:30');
  assert.equal(shortWhen(null, now), '');
});

test('every list has its filter', () => {
  assert.deepEqual(CHAT_FILTERS.map(f => f[0]), ['to_reply', 'drafts', 'reactions', 'clients', 'all', 'ignored']);
});

test('Messenger uses the Page contact name and only the exact pending text can be approved', () => {
  const c = chat([], { channel: 'messenger', user: 'Ada Demo', waiting: true, reply_window_until: '2027-01-01 10:00',
    last_message_id: 'm', draft: { status: 'pending', text: 'Sì', message_id: 'm', stale: false } });
  assert.equal(userName(c), 'Ada Demo');
  assert.match(messageText(message('other'), c.channel), /Messenger/);
  assert.equal(byteCount('Sì'), 3);
  assert.ok(canSend(c, 'Sì'));
  assert.ok(!canSend(c, 'Si'));
  for (const change of [{ label: 'ignore' }, { waiting: false }, { unreadable: true }, { reply_window_until: null }]) {
    assert.ok(!canWrite({ ...c, ...change }));
  }
  for (const change of [{ stale: true }, { status: 'unknown' }, { status: 'sending' }, { message_id: 'other' }]) {
    assert.ok(!canSend({ ...c, draft: { ...c.draft, ...change } }, 'Sì'));
  }
  assert.ok(TASK_PROMPT.indexOf('instagram_reply_settings') < TASK_PROMPT.indexOf('instagram_save_reply_draft'));
  assert.match(TASK_PROMPT, /Non inviare/);
});
