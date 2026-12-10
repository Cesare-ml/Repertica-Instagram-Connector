/** Pure helpers for the automations screen: labels, counters, alerts, the form the owner types. No Angular, easy to test. */
import { phraseMatches } from './format';
import type { Tone } from './format';
import type {
  AutomationEngine, AutomationEvent, AutomationForm, AutomationItem, AutomationRunSummary, AutomationStatus, MatchMode,
  MediaOption, StepState,
} from './models';

export type AutoTone = Tone | 'muted';

export interface Look {
  label: string;
  tone: AutoTone;
  /** One sentence for the owner: what this means and what to do. */
  hint: string;
}

export const STATUS_LOOK: Record<AutomationStatus, Look> = {
  draft: { label: 'Bozza', tone: 'warn', hint: 'Non sta ancora lavorando: controllala e attivala.' },
  scheduled: { label: 'Programmata', tone: 'info', hint: 'È attiva: parte da sola alla data di inizio.' },
  active: { label: 'Attiva', tone: 'ok', hint: 'Risponde ai commenti scritti dopo l\'attivazione (controllo ogni pochi minuti).' },
  paused: { label: 'In pausa', tone: 'warn', hint: 'Non risponde finché non la riprendi. I commenti scritti durante la pausa non ricevono risposta.' },
  ended: { label: 'Terminata', tone: 'done', hint: 'La data di fine è passata: non risponde più.' },
};

/** What an automation looks like; `held` is true while the general pause is on, which stops the working ones too. */
export function statusLook(status: string, held = false): Look {
  if (held && (status === 'active' || status === 'scheduled')) {
    return { label: 'Ferma', tone: 'warn', hint: 'Pausa generale: non risponde finché non la togli. I commenti scritti nel frattempo non ricevono risposta.' };
  }
  return STATUS_LOOK[status as AutomationStatus] ?? { label: status, tone: 'info', hint: '' };
}

export const MODE_HINTS: Record<MatchMode, string> = {
  ANY_TERM: 'Risponde se il commento contiene almeno una delle parole (parola intera; maiuscole, accenti e lettere ripetute non contano).',
  ALL_TERMS: 'Risponde solo se il commento le contiene tutte.',
  EXACT_COMMENT: 'Risponde solo se il commento è esattamente una delle frasi, senza altro.',
  CONTAINS_TEXT: 'Risponde se il testo compare nel commento, anche dentro un\'altra parola (almeno 3 lettere).',
};

export function modeHint(mode: string): string {
  return MODE_HINTS[mode as MatchMode] ?? '';
}

// --- what happened to one comment ----------------------------------------------------------

/** The two steps of an answer, worded for their noun: "il messaggio è inviato", "la risposta è inviata". */
const STEP_WORDS: Record<StepState, [string, string]> = {
  none: ['non previsto', 'non prevista'], pending: ['in attesa', 'in attesa'], sending: ['in invio', 'in invio'],
  sent: ['inviato', 'inviata'], failed: ['non riuscito', 'non riuscita'], uncertain: ['esito incerto', 'esito incerto'],
  skipped: ['saltato', 'saltata'],
};

export function stepWord(step: string, feminine = false): string {
  const words = STEP_WORDS[step as StepState];
  return words ? words[feminine ? 1 : 0] : step;
}

export function eventLook(event: Pick<AutomationEvent, 'state' | 'attempts' | 'reason' | 'dm_state' | 'reply_state'>): Look {
  switch (event.state) {
    case 'queued':
      return { label: event.attempts ? 'Riprova in attesa' : 'In attesa', tone: 'info', hint: 'Parte al prossimo controllo, tra pochi minuti.' };
    case 'sending':
      return { label: 'In invio', tone: 'info', hint: 'Si sta inviando in questo momento.' };
    case 'done':
      if (event.reason === 'DISMISSED') return { label: 'Messo da parte', tone: 'muted', hint: 'Il messaggio era partito: hai deciso di non occuparti dell\'esito della risposta pubblica.' };
      return { label: event.reply_state === 'sent' ? 'Messaggio e risposta' : 'Messaggio inviato', tone: 'ok', hint: 'Il messaggio privato è partito.' };
    case 'failed':
      return { label: 'Non inviato', tone: 'bad', hint: 'Instagram ha rifiutato l\'invio o i tentativi sono finiti: leggi il motivo.' };
    case 'uncertain':
      return { label: 'Da verificare', tone: 'bad', hint: 'Non si sa se è partito: controlla su Instagram prima di riprovare, per non scrivere due volte alla stessa persona.' };
    case 'skipped':
      return { label: 'Saltato', tone: 'muted', hint: 'Non ha ricevuto risposta: il motivo è scritto accanto.' };
    default:
      return { label: String(event.state), tone: 'info', hint: '' };
  }
}

/**
 * "Messaggio privato: inviato · Risposta pubblica: in attesa" (only the steps this automation has). Nothing for a comment
 * that was skipped: the reason says it all.
 */
export function stepsLine(event: Pick<AutomationEvent, 'dm_state' | 'reply_state'>): string {
  if (event.dm_state === 'skipped') return '';
  const parts = [`Messaggio privato: ${stepWord(event.dm_state)}`];
  if (event.reply_state !== 'none') parts.push(`Risposta pubblica: ${stepWord(event.reply_state, true)}`);
  return parts.join(' · ');
}

const STATUS_RANK: Record<string, number> = { active: 0, scheduled: 1, paused: 2, draft: 3, ended: 4 };

/** The ones working first, then paused, then drafts, the ended last; the same kind by name. */
export function sortItems<T extends Pick<AutomationItem, 'status' | 'name'>>(items: readonly T[]): T[] {
  return [...items].sort((a, b) => (STATUS_RANK[a.status] ?? 9) - (STATUS_RANK[b.status] ?? 9) || a.name.localeCompare(b.name, 'it'));
}

/** The newest comment first, by when it was written (the engine lists them in the order it recorded them). */
export function sortEvents<T extends Pick<AutomationEvent, 'comment_at' | 'created_at' | 'id'>>(events: readonly T[]): T[] {
  const when = (event: T) => Date.parse(event.comment_at ?? event.created_at) || 0;
  return [...events].sort((a, b) => when(b) - when(a) || b.id - a.id);
}

export function attentionCount(items: ReadonlyArray<Pick<AutomationItem, 'counts'>>): number {
  return items.reduce((sum, item) => sum + item.counts.failed + item.counts.uncertain, 0);
}

export function activeCount(items: ReadonlyArray<Pick<AutomationItem, 'status'>>): number {
  return items.filter(item => item.status === 'active' || item.status === 'scheduled').length;
}

export interface Tally {
  label: string;
  value: number;
  tone?: AutoTone;
}

/** The numbers shown on a card: the useful two always, the others only when there is something to say. */
export function tallies(item: Pick<AutomationItem, 'counts' | 'reply_enabled'>): Tally[] {
  const c = item.counts;
  const out: Tally[] = [{ label: c.dm_sent === 1 ? 'messaggio inviato' : 'messaggi inviati', value: c.dm_sent, tone: 'ok' }];
  if (item.reply_enabled) out.push({ label: c.reply_sent === 1 ? 'risposta pubblica' : 'risposte pubbliche', value: c.reply_sent, tone: 'ok' });
  if (c.queued) out.push({ label: 'in attesa', value: c.queued, tone: 'info' });
  if (c.uncertain) out.push({ label: 'da verificare', value: c.uncertain, tone: 'bad' });
  if (c.failed) out.push({ label: c.failed === 1 ? 'non riuscito' : 'non riusciti', value: c.failed, tone: 'bad' });
  if (c.skipped) out.push({ label: c.skipped === 1 ? 'saltato' : 'saltati', value: c.skipped, tone: 'muted' });
  return out;
}

// --- times ---------------------------------------------------------------------------------

function instant(iso: string | null | undefined): number {
  return iso ? Date.parse(iso) : NaN;
}

function formatter(timeZone: string, options: Intl.DateTimeFormatOptions): Intl.DateTimeFormat {
  try {
    return new Intl.DateTimeFormat('it-IT', { timeZone, ...options });
  } catch {
    return new Intl.DateTimeFormat('it-IT', options);
  }
}

function parts(iso: string | null | undefined, timeZone: string): Record<string, string> | null {
  const t = instant(iso);
  if (Number.isNaN(t)) return null;
  const out: Record<string, string> = {};
  for (const part of formatter(timeZone, { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).formatToParts(t)) {
    out[part.type] = part.value;
  }
  out['month'] = (out['month'] ?? '').replace(/\./g, '');
  return out;
}

/** "10:35" in the account's time zone. */
export function clock(iso: string | null | undefined, timeZone: string): string {
  const p = parts(iso, timeZone);
  return p ? `${p['hour']}:${p['minute']}` : '';
}

/** "12 dic" in the account's time zone. */
export function dayOf(iso: string | null | undefined, timeZone: string): string {
  const p = parts(iso, timeZone);
  return p ? `${p['day']} ${p['month']}` : '';
}

/** "12 dic 10:35" in the account's time zone. */
export function stamp(iso: string | null | undefined, timeZone: string): string {
  const p = parts(iso, timeZone);
  return p ? `${p['day']} ${p['month']} ${p['hour']}:${p['minute']}` : '';
}

/** "3 min fa", "2 ore fa", "ieri". */
export function ago(iso: string | null | undefined, now: Date = new Date()): string {
  const t = instant(iso);
  if (Number.isNaN(t)) return 'mai';
  const minutes = Math.max(0, Math.round((now.getTime() - t) / 60_000));
  if (minutes < 1) return 'adesso';
  if (minutes < 60) return `${minutes} min fa`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return hours === 1 ? '1 ora fa' : `${hours} ore fa`;
  const days = Math.round(hours / 24);
  return days === 1 ? 'ieri' : `${days} giorni fa`;
}

// --- the engine ----------------------------------------------------------------------------

/** After this long without a pass of the Windows task, the same line the overview uses says it is not running. */
export const HEARTBEAT_STALE_MINUTES = 20;

export interface Alert {
  tone: 'bad' | 'warn' | 'info';
  text: string;
}

export function engineAlerts(engine: AutomationEngine, timeZone: string, working: boolean, now: Date = new Date()): Alert[] {
  const out: Alert[] = [];
  if (!engine.meta_ready) {
    out.push({ tone: 'bad', text: 'Instagram non risulta collegato: nessuna risposta può partire. Controlla la Panoramica.' });
  }
  if (engine.blocked) {
    out.push({ tone: 'bad', text: `Fermo: ${engine.blocked.message} Riprovo alle ${clock(engine.blocked.until, timeZone)}.` });
  }
  if (engine.throttled) {
    out.push({ tone: 'warn', text: `Instagram ha chiesto di rallentare: i messaggi riprendono alle ${clock(engine.throttled.until, timeZone)}.` });
  }
  if (engine.paused) {
    out.push({ tone: 'warn', text: 'Pausa generale: nessuna automazione risponde finché non la togli.' });
  } else if (working) {
    const beat = instant(engine.heartbeat_at);
    if (Number.isNaN(beat)) {
      out.push({ tone: 'warn', text: 'Il controllo periodico di Windows non risulta mai partito: le automazioni rispondono solo quando gira.' });
    } else if (now.getTime() - beat > HEARTBEAT_STALE_MINUTES * 60_000) {
      out.push({ tone: 'warn', text: `Il controllo periodico di Windows non gira da ${ago(engine.heartbeat_at, now).replace(' fa', '')}: finché il PC è spento o senza sessione aperta nessuna risposta parte.` });
    }
  }
  if (engine.catalog_error) {
    out.push({ tone: 'info', text: `L'elenco dei post di Instagram non si è aggiornato: ${engine.catalog_error}` });
  }
  return out;
}

/** One line on the last pass of the runner, or null when it never ran. */
export function runLine(run: AutomationRunSummary | null | undefined, timeZone: string): string | null {
  if (!run || !run.at) return null;
  const when = clock(run.at, timeZone);
  if (run.error) return `Ultimo giro alle ${when}: errore (${run.error})`;
  if (run.stopped === 'blocked') return `Ultimo giro alle ${when}: in attesa, l'invio è fermo`;
  if (run.stopped === 'rate_limited') return `Ultimo giro alle ${when}: in attesa, Instagram chiede di rallentare`;
  const parts: string[] = [];
  const add = (count: number | undefined, one: string, many: string) => {
    if (count) parts.push(`${count} ${count === 1 ? one : many}`);
  };
  add(run.new, 'commento nuovo', 'commenti nuovi');
  add(run.sent, 'messaggio inviato', 'messaggi inviati');
  add(run.replied, 'risposta pubblica', 'risposte pubbliche');
  add(run.uncertain, 'da verificare', 'da verificare');
  add(run.failed, 'non riuscito', 'non riusciti');
  return `Ultimo giro alle ${when}: ${parts.length ? parts.join(', ') : 'nessun commento nuovo'}`;
}

// --- the form ------------------------------------------------------------------------------

/** What the editor binds to: the two lists are plain text, one entry per line. */
export interface EditorModel extends Omit<AutomationForm, 'keywords' | 'reply_variants'> {
  keywords: string;
  reply_variants: string;
}

export function blankModel(): EditorModel {
  return {
    name: '', media_id: '', media_label: '', media_permalink: '', match_mode: 'ANY_TERM', keywords: '',
    dm_text: '', destination_url: '', destination_title: '', reply_enabled: true, reply_variants: '',
    dedupe_mode: 'ONCE_PER_USER', starts_at: '', ends_at: '', include_existing: false,
  };
}

export function modelOf(item: AutomationItem): EditorModel {
  return {
    name: item.name, media_id: item.media_id, media_label: item.media_label, media_permalink: item.media_permalink,
    match_mode: item.match_mode, keywords: item.keywords.join('\n'), dm_text: item.dm_text,
    destination_url: item.destination_url, destination_title: item.destination_title, reply_enabled: item.reply_enabled,
    reply_variants: item.reply_variants.join('\n'), dedupe_mode: item.dedupe_mode, starts_at: item.starts_local,
    ends_at: item.ends_local, include_existing: item.include_existing,
  };
}

/** Each non-empty line, trimmed, once. The engine cleans again; this only makes what we compare and send stable. */
export function splitLines(text: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of (text ?? '').split(/\r?\n/)) {
    const line = raw.replace(/\s+/g, ' ').trim();
    if (line && !seen.has(line)) {
      seen.add(line);
      out.push(line);
    }
  }
  return out;
}

export function formOf(model: EditorModel): AutomationForm {
  return {
    ...model,
    name: model.name.trim(),
    media_id: model.media_id.trim(),
    keywords: splitLines(model.keywords),
    reply_variants: splitLines(model.reply_variants),
    destination_url: model.destination_url.trim(),
    destination_title: model.destination_title.trim(),
  };
}

/** True when two editor states would be saved as the same automation. */
export function sameModel(a: EditorModel, b: EditorModel): boolean {
  return JSON.stringify(formOf(a)) === JSON.stringify(formOf(b));
}

/** The fields the owner confirms when activating: changing one of them stops a running automation. The name and the post's label do not count. */
export function sameContent(a: EditorModel, b: EditorModel): boolean {
  const strip = (model: EditorModel) => {
    const { name: _name, media_label: _label, media_permalink: _link, ...content } = formOf(model);
    return JSON.stringify(content);
  };
  return strip(a) === strip(b);
}

export function isMediaId(value: string): boolean {
  return /^\d{5,30}$/.test(value.trim());
}

/** UTF-8 bytes: Meta limits a message to 1000 of them, not to 1000 characters. */
export function dmBytes(text: string): number {
  return new TextEncoder().encode(text ?? '').length;
}

const VARIABLE = /\{\{\s*([a-zA-Z0-9_.]+)\s*\}\}/g;

export function variablesIn(text: string): string[] {
  return [...new Set([...(text ?? '').matchAll(VARIABLE)].map(match => match[1]))];
}

export function unknownVariables(text: string, allowed: readonly string[]): string[] {
  return variablesIn(text).filter(name => !allowed.includes(name));
}

/** Put ``{{name}}`` where the cursor is (or replace the selection). Returns the new text and where the cursor goes. */
export function insertVariable(text: string, name: string, start: number, end: number): { text: string; caret: number } {
  const from = Math.max(0, Math.min(start, text.length));
  const to = Math.max(from, Math.min(end, text.length));
  const token = `{{${name}}}`;
  return { text: text.slice(0, from) + token + text.slice(to), caret: from + token.length };
}

/** The typed activation phrase, compared exactly as the engine does. */
export function canActivate(item: Pick<AutomationItem, 'phrase' | 'can_activate'>, typed: string, dirty: boolean, busy: boolean): boolean {
  return item.can_activate && !dirty && !busy && phraseMatches(typed, item.phrase);
}

// --- the picker of posts -------------------------------------------------------------------

export function mediaTitle(option: MediaOption, timeZone: string): string {
  const day = dayOf(option.posted_at, timeZone);
  const kind = option.kind === 'reel' ? 'Reel' : 'Post';
  return `${day ? day + ' · ' : ''}${kind} · ${option.label}`;
}

/** The posts that already have an automation working or paused on them (only one can work on a post): code -> its name. */
export function mediaInUse(
  items: ReadonlyArray<Pick<AutomationItem, 'id' | 'name' | 'media_id' | 'status'>>, exceptId: string | null,
): Record<string, string> {
  const out: Record<string, string> = {};
  for (const item of items) {
    if (item.id !== exceptId && ['active', 'scheduled', 'paused'].includes(item.status)) out[item.media_id] = item.name;
  }
  return out;
}

/** The option for the post an automation already uses, even when the lists do not carry it any more. */
export function mediaFor(options: readonly MediaOption[], mediaId: string, label = '', permalink = ''): MediaOption | null {
  const known = options.find(option => option.media_id === mediaId);
  if (known) return known;
  if (!mediaId) return null;
  return { media_id: mediaId, label: label || 'Post scelto', posted_at: null, permalink, kind: 'post', comments: null, source: 'instagram' };
}
