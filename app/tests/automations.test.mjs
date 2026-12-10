import test from 'node:test';
import assert from 'node:assert/strict';
import {
  HEARTBEAT_STALE_MINUTES, ago, activeCount, attentionCount, blankModel, canActivate, clock, dayOf, dmBytes, engineAlerts,
  eventLook, formOf, insertVariable, isMediaId, mediaFor, mediaInUse, mediaTitle, modelOf, modeHint, runLine, sameContent, sameModel,
  sortEvents, sortItems, splitLines, stamp, statusLook, stepsLine, tallies, unknownVariables, variablesIn,
} from '../src/app/automations.ts';

const ZONE = 'Europe/Rome';
const NOW = new Date('2026-12-12T10:00:00Z');

function engine(extra = {}) {
  return {
    heartbeat_at: '2026-12-12T09:58:00+00:00', paused: false, max_per_hour: 100, sent_last_hour: 0, last_run: null,
    blocked: null, throttled: null, meta_ready: true, catalog_at: null, catalog_error: null, catalog_requested: false, ...extra,
  };
}

function item(extra = {}) {
  return {
    id: 'abc123def456', name: 'Link asta', media_id: '17900000000000001', media_label: 'Carosello asta', media_permalink: '',
    match_mode: 'ANY_TERM', keywords: ['info', 'asta'], dm_text: 'Ciao {{username}}', destination_url: 'https://repertica.com/asta',
    destination_title: 'Asta', reply_enabled: true, reply_variants: ['Ti ho scritto!', 'Guarda i messaggi'],
    dedupe_mode: 'ONCE_PER_USER', starts_local: '2026-12-13T09:30', ends_local: '', include_existing: false, status: 'draft',
    digest: 'd'.repeat(64), phrase: 'ATTIVO ABC123', activated_at: null, last_polled_at: null, last_poll_error: null,
    created_at: '2026-12-12T09:00:00+00:00',
    counts: { queued: 0, done: 0, failed: 0, uncertain: 0, skipped: 0, dm_sent: 0, reply_sent: 0, last_dm_at: null },
    problems: [], warnings: [], can_activate: true, can_pause: false, can_resume: false, can_delete: true, ...extra,
  };
}

test('every status has a label and a way to read it', () => {
  for (const status of ['draft', 'scheduled', 'active', 'paused', 'ended']) {
    const look = statusLook(status);
    assert.ok(look.label && look.hint, status);
  }
  assert.equal(statusLook('active').tone, 'ok');
  assert.equal(statusLook('paused').tone, 'warn');
  assert.equal(statusLook('boh').label, 'boh');
});

test('under the general pause the working ones read as stopped, the others do not change', () => {
  for (const status of ['active', 'scheduled']) {
    const held = statusLook(status, true);
    assert.equal(held.label, 'Ferma');
    assert.equal(held.tone, 'warn');
    assert.match(held.hint, /Pausa generale/);
  }
  for (const status of ['draft', 'paused', 'ended']) assert.deepEqual(statusLook(status, true), statusLook(status), status);
});

test('a match mode explains itself, an unknown one stays quiet', () => {
  assert.match(modeHint('ALL_TERMS'), /tutte/);
  assert.equal(modeHint('altro'), '');
});

test('what happened to a comment is told in plain words', () => {
  const base = { attempts: 0, reason: null, dm_state: 'sent', reply_state: 'none' };
  assert.deepEqual([eventLook({ ...base, state: 'queued', dm_state: 'pending' }).label, eventLook({ ...base, state: 'queued', attempts: 1 }).label], ['In attesa', 'Riprova in attesa']);
  assert.equal(eventLook({ ...base, state: 'done' }).label, 'Messaggio inviato');
  assert.equal(eventLook({ ...base, state: 'done', reply_state: 'sent' }).label, 'Messaggio e risposta');
  assert.equal(eventLook({ ...base, state: 'done', reason: 'DISMISSED' }).tone, 'muted');
  assert.equal(eventLook({ ...base, state: 'failed' }).tone, 'bad');
  assert.match(eventLook({ ...base, state: 'uncertain' }).hint, /controlla su Instagram/);
  assert.equal(eventLook({ ...base, state: 'skipped' }).label, 'Saltato');
});

test('the line under a comment lists only the steps the automation has', () => {
  assert.equal(stepsLine({ dm_state: 'sent', reply_state: 'none' }), 'Messaggio privato: inviato');
  assert.equal(stepsLine({ dm_state: 'sent', reply_state: 'failed' }), 'Messaggio privato: inviato · Risposta pubblica: non riuscita');
  assert.equal(stepsLine({ dm_state: 'failed', reply_state: 'skipped' }), 'Messaggio privato: non riuscito · Risposta pubblica: saltata');
  assert.equal(stepsLine({ dm_state: 'skipped', reply_state: 'skipped' }), '', 'a skipped comment is explained by its reason');
});

test('the automations are listed working first, then paused, then drafts', () => {
  const rows = [
    { name: 'Zeta', status: 'draft' }, { name: 'Beta', status: 'paused' }, { name: 'Alfa', status: 'active' },
    { name: 'Gamma', status: 'ended' }, { name: 'Delta', status: 'scheduled' }, { name: 'Aaa', status: 'draft' }, { name: 'Alfa 2', status: 'active' },
  ];
  assert.deepEqual(sortItems(rows).map(r => r.name), ['Alfa', 'Alfa 2', 'Delta', 'Beta', 'Aaa', 'Zeta', 'Gamma']);
  assert.equal(rows[0].name, 'Zeta', 'the list the engine sent is not reordered in place');
});

test('the history shows the newest comment first, whatever order the engine recorded them in', () => {
  const events = [
    { id: 1, comment_at: '2026-12-12T10:00:00+00:00', created_at: '2026-12-12T11:00:00+00:00' },
    { id: 2, comment_at: '2026-12-12T10:30:00+00:00', created_at: '2026-12-12T11:00:00+00:00' },
    { id: 3, comment_at: null, created_at: '2026-12-12T10:45:00+00:00' },
    { id: 4, comment_at: '2026-12-12T10:30:00+00:00', created_at: '2026-12-12T11:00:00+00:00' },
  ];
  assert.deepEqual(sortEvents(events).map(e => e.id), [3, 4, 2, 1]);
});

test('what needs the owner is counted over every automation', () => {
  const a = item({ counts: { ...item().counts, failed: 2, uncertain: 1 } });
  const b = item({ counts: { ...item().counts, failed: 1 } });
  assert.equal(attentionCount([a, b, item()]), 4);
  assert.equal(activeCount([item({ status: 'active' }), item({ status: 'scheduled' }), item({ status: 'paused' }), item()]), 2);
});

test('a card shows the useful numbers and only the other ones that are not zero', () => {
  const quiet = tallies(item({ counts: { ...item().counts, dm_sent: 1 } }));
  assert.deepEqual(quiet.map(t => [t.label, t.value]), [['messaggio inviato', 1], ['risposte pubbliche', 0]]);
  const noisy = tallies(item({ reply_enabled: false, counts: { queued: 2, done: 5, failed: 1, uncertain: 1, skipped: 3, dm_sent: 5, reply_sent: 0, last_dm_at: null } }));
  assert.deepEqual(noisy.map(t => t.label), ['messaggi inviati', 'in attesa', 'da verificare', 'non riuscito', 'saltati']);
});

test('times are shown in the account\'s time zone', () => {
  assert.equal(clock('2026-12-12T09:35:00+00:00', ZONE), '10:35');
  assert.equal(clock('2026-07-12T09:35:00+00:00', ZONE), '11:35');           // summer time
  assert.equal(dayOf('2026-12-12T09:35:00+00:00', ZONE), '12 dic');
  assert.equal(stamp('2026-12-12T23:30:00+00:00', ZONE), '13 dic 00:30');   // after midnight there: next day, never "24:30"
  assert.equal(clock('non una data', ZONE), '');
  assert.match(clock('2026-12-12T09:35:00+00:00', 'Non/Esiste'), /^\d\d:\d\d$/, 'an unknown zone must not break the screen');
});

test('"how long ago" is rounded the way people say it', () => {
  const at = minutes => new Date(NOW.getTime() - minutes * 60_000).toISOString();
  assert.equal(ago(at(0), NOW), 'adesso');
  assert.equal(ago(at(5), NOW), '5 min fa');
  assert.equal(ago(at(60), NOW), '1 ora fa');
  assert.equal(ago(at(180), NOW), '3 ore fa');
  assert.equal(ago(at(60 * 24), NOW), 'ieri');
  assert.equal(ago(at(60 * 24 * 4), NOW), '4 giorni fa');
  assert.equal(ago(null, NOW), 'mai');
  assert.equal(ago(new Date(NOW.getTime() + 60_000).toISOString(), NOW), 'adesso');
});

test('a healthy engine has nothing to warn about', () => {
  assert.deepEqual(engineAlerts(engine(), ZONE, true, NOW), []);
});

test('everything that stops the answers is said, worst first', () => {
  const text = alerts => alerts.map(a => `${a.tone}:${a.text}`).join('|');
  assert.match(text(engineAlerts(engine({ meta_ready: false }), ZONE, true, NOW)), /^bad:Instagram non risulta collegato/);
  const blocked = engineAlerts(engine({ blocked: { reason: 'token', until: '2026-12-12T10:10:00+00:00', message: 'Il token non è valido.' } }), ZONE, true, NOW);
  assert.equal(blocked[0].tone, 'bad');
  assert.match(blocked[0].text, /Il token non è valido\. Riprovo alle 11:10\./);
  const slow = engineAlerts(engine({ throttled: { until: '2026-12-12T10:15:00+00:00', message: 'x' } }), ZONE, true, NOW);
  assert.match(slow[0].text, /rallentare.*11:15/);
  assert.match(engineAlerts(engine({ paused: true }), ZONE, true, NOW)[0].text, /Pausa generale/);
});

test('a silent Windows task is reported only when something should be answering', () => {
  const stale = engine({ heartbeat_at: new Date(NOW.getTime() - (HEARTBEAT_STALE_MINUTES + 5) * 60_000).toISOString() });
  assert.match(engineAlerts(stale, ZONE, true, NOW)[0].text, /non gira da 25 min/);
  assert.deepEqual(engineAlerts(stale, ZONE, false, NOW), []);                                    // nothing is waiting for it
  assert.match(engineAlerts(engine({ heartbeat_at: null }), ZONE, true, NOW)[0].text, /non risulta mai partito/);
  assert.deepEqual(engineAlerts(engine({ paused: true, heartbeat_at: null }), ZONE, true, NOW).map(a => a.tone), ['warn']);   // only the pause
  assert.deepEqual(engineAlerts(engine({ heartbeat_at: new Date(NOW.getTime() - 19 * 60_000).toISOString() }), ZONE, true, NOW), []);
});

test('the post list failing is a note, not an alarm', () => {
  const [alert] = engineAlerts(engine({ catalog_error: 'Meta ha risposto 400' }), ZONE, true, NOW);
  assert.equal(alert.tone, 'info');
  assert.match(alert.text, /Meta ha risposto 400/);
});

test('the last pass of the runner in one line', () => {
  const at = '2026-12-12T09:05:00+00:00';
  assert.equal(runLine(null, ZONE), null);
  assert.equal(runLine({}, ZONE), null);
  assert.equal(runLine({ at, polled: 2 }, ZONE), 'Ultimo giro alle 10:05: nessun commento nuovo');
  assert.equal(runLine({ at, new: 1, sent: 1, replied: 1 }, ZONE), 'Ultimo giro alle 10:05: 1 commento nuovo, 1 messaggio inviato, 1 risposta pubblica');
  assert.equal(runLine({ at, new: 3, sent: 2, uncertain: 1, failed: 2 }, ZONE), 'Ultimo giro alle 10:05: 3 commenti nuovi, 2 messaggi inviati, 1 da verificare, 2 non riusciti');
  assert.match(runLine({ at, stopped: 'rate_limited' }, ZONE), /rallentare/);
  assert.match(runLine({ at, stopped: 'blocked' }, ZONE), /fermo/);
  assert.match(runLine({ at, error: 'boom' }, ZONE), /errore \(boom\)/);
});

test('lines are cleaned the way the engine cleans them', () => {
  assert.deepEqual(splitLines('  info \r\n\r\nasta   2026\ninfo\n'), ['info', 'asta 2026']);
  assert.deepEqual(splitLines(''), []);
  assert.deepEqual(splitLines(undefined), []);
});

test('the editor round-trips an automation without changing it', () => {
  const original = item();
  const model = modelOf(original);
  assert.equal(model.keywords, 'info\nasta');
  assert.equal(model.reply_variants, 'Ti ho scritto!\nGuarda i messaggi');
  const form = formOf(model);
  assert.deepEqual(form.keywords, ['info', 'asta']);
  assert.deepEqual(form.reply_variants, ['Ti ho scritto!', 'Guarda i messaggi']);
  assert.equal(form.starts_at, '2026-12-13T09:30');
  assert.equal(form.name, 'Link asta');
  assert.ok(sameModel(model, modelOf(original)));
});

test('only a real change counts as a change', () => {
  const model = modelOf(item());
  assert.ok(sameModel(model, { ...model, name: '  Link asta ', keywords: 'info\n\nasta\n', dm_text: model.dm_text }));
  assert.ok(!sameModel(model, { ...model, dm_text: model.dm_text + '!' }));
  assert.ok(!sameModel(model, { ...model, keywords: 'info' }));
  assert.ok(!sameModel(model, { ...model, ends_at: '2026-12-20T18:00' }));
  assert.ok(!sameModel(model, { ...model, include_existing: true }));
});

test('renaming does not touch what the owner confirmed, rewording does', () => {
  const model = modelOf(item());
  assert.ok(sameContent(model, { ...model, name: 'Altro nome', media_label: 'Altra etichetta', media_permalink: 'https://www.instagram.com/p/x/' }));
  assert.ok(!sameContent(model, { ...model, dm_text: 'Altro testo' }));
  assert.ok(!sameContent(model, { ...model, media_id: '17900000000000002' }));
  assert.ok(!sameContent(model, { ...model, reply_enabled: false }));
  assert.ok(!sameContent(model, { ...model, starts_at: '' }));
});

test('a new automation starts with the public reply on and nothing confirmed', () => {
  const blank = blankModel();
  assert.equal(blank.reply_enabled, true);
  assert.equal(blank.match_mode, 'ANY_TERM');
  assert.equal(blank.dedupe_mode, 'ONCE_PER_USER');
  assert.equal(blank.include_existing, false);
  assert.equal(formOf(blank).keywords.length, 0);
});

test('a post code is recognised', () => {
  assert.ok(isMediaId('17900000000000001'));
  assert.ok(isMediaId(' 17900000000000001 '));
  assert.ok(!isMediaId('abc'));
  assert.ok(!isMediaId('123'));
  assert.ok(!isMediaId('1790 0000'));
});

test('a message is measured in bytes, as Meta does', () => {
  assert.equal(dmBytes('ciao'), 4);
  assert.equal(dmBytes('è'), 2);
  assert.equal(dmBytes('😀'), 4);
  assert.equal(dmBytes(''), 0);
});

test('the variables of a text are found once each, unknown ones are named', () => {
  assert.deepEqual(variablesIn('Ciao {{username}}, {{ link }} e ancora {{username}}'), ['username', 'link']);
  assert.deepEqual(variablesIn('niente'), []);
  assert.deepEqual(unknownVariables('Ciao {{nome}} {{username}}', ['username', 'link']), ['nome']);
});

test('a variable goes where the cursor is, or over the selection', () => {
  assert.deepEqual(insertVariable('Ciao , benvenuto', 'username', 5, 5), { text: 'Ciao {{username}}, benvenuto', caret: 17 });
  assert.deepEqual(insertVariable('Ciao XXX!', 'link', 5, 8), { text: 'Ciao {{link}}!', caret: 13 });
  assert.deepEqual(insertVariable('ab', 'data', 99, 99), { text: 'ab{{data}}', caret: 10 });
  assert.deepEqual(insertVariable('', 'ora', 0, 0), { text: '{{ora}}', caret: 7 });
});

test('the typed phrase must be exact and the draft untouched', () => {
  const draft = item();
  assert.ok(canActivate(draft, 'ATTIVO ABC123', false, false));
  assert.ok(canActivate(draft, '  ATTIVO ABC123  ', false, false));
  assert.ok(!canActivate(draft, 'attivo abc123', false, false));
  assert.ok(!canActivate(draft, 'ATTIVO', false, false));
  assert.ok(!canActivate(draft, 'ATTIVO ABC123', true, false), 'unsaved changes');
  assert.ok(!canActivate(draft, 'ATTIVO ABC123', false, true), 'busy');
  assert.ok(!canActivate(item({ can_activate: false }), 'ATTIVO ABC123', false, false), 'the engine says no');
});

test('a post that already has an automation working or paused is marked, a draft or a finished one does not block it', () => {
  const rows = [
    { id: 'a', name: 'Asta', media_id: '1', status: 'active' }, { id: 'b', name: 'Guida', media_id: '2', status: 'paused' },
    { id: 'c', name: 'Bozza', media_id: '3', status: 'draft' }, { id: 'd', name: 'Vecchia', media_id: '4', status: 'ended' },
    { id: 'e', name: 'Domani', media_id: '5', status: 'scheduled' },
  ];
  assert.deepEqual(mediaInUse(rows, null), { 1: 'Asta', 2: 'Guida', 5: 'Domani' });
  assert.deepEqual(mediaInUse(rows, 'a'), { 2: 'Guida', 5: 'Domani' }, 'an automation never blocks its own post');
});

test('the post picker shows when, what kind and which post', () => {
  const reel = { media_id: '1', label: 'Un reel', posted_at: '2026-12-11T08:00:00+00:00', permalink: '', kind: 'reel', comments: 2, source: 'instagram' };
  assert.equal(mediaTitle(reel, ZONE), '11 dic · Reel · Un reel');
  assert.equal(mediaTitle({ ...reel, kind: 'post', posted_at: null }, ZONE), 'Post · Un reel');
  assert.equal(mediaFor([reel], '1'), reel);
  assert.equal(mediaFor([reel], ''), null);
  assert.deepEqual(mediaFor([reel], '999', 'Vecchio', 'https://www.instagram.com/p/x/'),
    { media_id: '999', label: 'Vecchio', posted_at: null, permalink: 'https://www.instagram.com/p/x/', kind: 'post', comments: null, source: 'instagram' });
});
