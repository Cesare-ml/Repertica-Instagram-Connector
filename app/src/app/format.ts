/** Pure helpers for the screens: labels, filters, grouping by day, caption counters. No Angular, easy to test. */
import type { PlanItem, PostState } from './models';

export type Tone = 'warn' | 'bad' | 'info' | 'ok' | 'done';

export interface StateInfo {
  label: string;
  tone: Tone;
  /** One sentence for the owner: what this state means and what to do. */
  hint: string;
}

export const STATE_INFO: Record<PostState, StateInfo> = {
  to_approve: { label: 'Da approvare', tone: 'warn', hint: 'Leggilo e approvalo: finché non lo fai non verrà pubblicato.' },
  blocked: { label: 'Bloccato', tone: 'bad', hint: 'Non si può approvare finché non sistemi ciò che manca.' },
  approved: { label: 'Approvato', tone: 'info', hint: 'Approvato ma non ancora in coda: non uscirà finché non lo metti in coda.' },
  scheduled: { label: 'In coda', tone: 'ok', hint: 'Parte da solo all\'orario previsto.' },
  reschedule_needed: { label: 'Orario cambiato', tone: 'warn', hint: 'La data è cambiata dopo che era in coda: riallinea la coda.' },
  running: { label: 'In invio', tone: 'info', hint: 'Si sta pubblicando in questo momento.' },
  missed: { label: 'Saltato', tone: 'bad', hint: 'Il PC era spento all\'orario previsto: non esce più da solo. Scegli una nuova data.' },
  failed: { label: 'Non inviato', tone: 'bad', hint: 'Instagram ha rifiutato l\'invio: nulla è stato pubblicato.' },
  needs_review: { label: 'Da verificare', tone: 'bad', hint: 'Esito incerto: controlla il profilo Instagram prima di fare altro.' },
  published: { label: 'Pubblicato', tone: 'done', hint: 'Già sul profilo.' },
};

export function stateInfo(state: string): StateInfo {
  return STATE_INFO[state as PostState] ?? { label: state, tone: 'info', hint: '' };
}

export interface FilterDef {
  id: string;
  label: string;
  states: PostState[] | null;      // null: everything
}

export const FILTERS: FilterDef[] = [
  { id: 'all', label: 'Tutti', states: null },
  { id: 'to_approve', label: 'Da approvare', states: ['to_approve'] },
  { id: 'blocked', label: 'Bloccati', states: ['blocked'] },
  { id: 'approved', label: 'Approvati', states: ['approved'] },
  { id: 'scheduled', label: 'In coda', states: ['scheduled'] },
  { id: 'attention', label: 'Da guardare', states: ['reschedule_needed', 'missed', 'failed', 'needs_review', 'running'] },
  { id: 'published', label: 'Pubblicati', states: ['published'] },
];

/** Posts that can still change place or time: the same rule as the engine (not published, in the future). */
const MOVABLE: ReadonlySet<string> = new Set(['to_approve', 'blocked', 'approved', 'scheduled', 'reschedule_needed']);

export function isMovable(item: PlanItem): boolean {
  return !!item.key && !!item.planned_at && !item.past && MOVABLE.has(item.state);
}

export function countByFilter(items: PlanItem[]): Record<string, number> {
  const out: Record<string, number> = {};
  for (const filter of FILTERS) {
    out[filter.id] = filter.states ? items.filter(i => filter.states!.includes(i.state)).length : items.length;
  }
  return out;
}

/** Lower case, without accents: "Caffè" matches "caffe". */
export function plain(text: string): string {
  return (text ?? '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();
}

export function filterItems(items: PlanItem[], filterId: string, query: string): PlanItem[] {
  const filter = FILTERS.find(f => f.id === filterId);
  const wanted = plain(query).trim();
  return items.filter(item => {
    if (filter?.states && !filter.states.includes(item.state)) return false;
    if (!wanted) return true;
    return plain(`${item.key ?? ''} ${item.title} ${item.excerpt}`).includes(wanted);
  });
}

export interface DayGroup {
  date: string | null;
  label: string;
  items: PlanItem[];
}

const WEEKDAYS = ['lun', 'mar', 'mer', 'gio', 'ven', 'sab', 'dom'];
const MONTHS = ['gen', 'feb', 'mar', 'apr', 'mag', 'giu', 'lug', 'ago', 'set', 'ott', 'nov', 'dic'];

export function weekdayName(index: number | null): string {
  return index === null || index === undefined ? '' : WEEKDAYS[index] ?? '';
}

/** "gio 10 dic" (with the year when it is not the current one). */
export function dayText(date: string, today: string): string {
  const [y, m, d] = date.split('-').map(Number);
  const weekday = (new Date(Date.UTC(y, m - 1, d)).getUTCDay() + 6) % 7;      // 0 = Monday
  const year = String(y) === today.slice(0, 4) ? '' : ` ${y}`;
  return `${WEEKDAYS[weekday]} ${d} ${MONTHS[m - 1]}${year}`;
}

export function dayLabel(date: string | null, today: string): string {
  if (!date) return 'Senza data';
  const diff = daysBetween(today, date);
  const text = dayText(date, today);
  if (diff === 0) return `Oggi · ${text}`;
  if (diff === 1) return `Domani · ${text}`;
  if (diff === -1) return `Ieri · ${text}`;
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function daysBetween(from: string, to: string): number {
  const [fy, fm, fd] = from.split('-').map(Number);
  const [ty, tm, td] = to.split('-').map(Number);
  return Math.round((Date.UTC(ty, tm - 1, td) - Date.UTC(fy, fm - 1, fd)) / 86_400_000);
}

/** Today's date in the calendar's time zone, YYYY-MM-DD. */
export function todayIn(timeZone: string, now: Date = new Date()): string {
  try {
    return new Intl.DateTimeFormat('en-CA', { timeZone, year: 'numeric', month: '2-digit', day: '2-digit' }).format(now);
  } catch {
    return now.toISOString().slice(0, 10);
  }
}

/** The engine's order is already chronological with undated posts last: keep it, cut it into days. */
export function groupByDay(items: PlanItem[], today: string): DayGroup[] {
  const groups: DayGroup[] = [];
  for (const item of items) {
    const date = item.when?.date ?? null;
    const last = groups[groups.length - 1];
    if (last && last.date === date) {
      last.items.push(item);
    } else {
      groups.push({ date, label: dayLabel(date, today), items: [item] });
    }
  }
  return groups;
}

/** The next (+1) or previous (-1) post that can change place, for the "one place later/earlier" buttons. */
export function movableNeighbour(items: PlanItem[], key: string, direction: -1 | 1): string | null {
  const movable = items.filter(isMovable);
  const index = movable.findIndex(i => i.key === key);
  if (index < 0) return null;
  return movable[index + direction]?.key ?? null;
}

export function firstUpcoming(groups: DayGroup[], today: string): string | null {
  const next = groups.find(g => g.date && g.date >= today);
  return next?.date ?? null;
}

// --- captions ------------------------------------------------------------------------------

export interface CaptionCounts {
  length: number;
  hashtags: number;
  mentions: number;
  placeholders: string[];
}

export const CAPTION_LIMITS = { length: 2200, hashtags: 30, mentions: 20 };

// The engine counts with Python's \w (Unicode letters); \p{L}\p{N}_ is the same in JavaScript.
const HASHTAG = /(?<![\p{L}\p{N}_&])#[\p{L}\p{N}_]+/gu;
const MENTION = /(?<![\p{L}\p{N}_@.&])@[\p{L}\p{N}_][\p{L}\p{N}_.]*/gu;
const PLACEHOLDER = /\[[A-Z][A-Z0-9 _-]{0,24}\]|\b(?:TODO|TBD|XXX|LOREM|DA COMPLETARE)\b/g;

/** Live counters while typing. The engine has the last word when the text is saved. */
export function captionCounts(text: string): CaptionCounts {
  const value = text ?? '';
  return {
    length: value.length,
    hashtags: (value.match(HASHTAG) ?? []).length,
    mentions: (value.match(MENTION) ?? []).length,
    placeholders: [...new Set(value.match(PLACEHOLDER) ?? [])],
  };
}

export function captionProblem(counts: CaptionCounts, text: string): string | null {
  if (!text.trim()) return 'La descrizione non può essere vuota';
  if (counts.length > CAPTION_LIMITS.length) return `Troppo lunga: ${counts.length} caratteri su ${CAPTION_LIMITS.length}`;
  if (counts.hashtags > CAPTION_LIMITS.hashtags) return `Troppi hashtag: ${counts.hashtags} su ${CAPTION_LIMITS.hashtags}`;
  if (counts.mentions > CAPTION_LIMITS.mentions) return `Troppe menzioni: ${counts.mentions} su ${CAPTION_LIMITS.mentions}`;
  return null;
}

/** The datetime-local input wants "YYYY-MM-DDTHH:MM". */
export function toInputValue(plannedAt: string | null): string {
  return plannedAt ? plannedAt.slice(0, 16) : '';
}

export function whenText(when: { date: string | null; time: string | null; weekday: number | null }, today: string): string {
  if (!when.date) return 'Senza data';
  return `${dayText(when.date, today)} · ${when.time ?? ''}`.trim();
}

export function plural(count: number, one: string, many: string): string {
  return count === 1 ? `1 ${one}` : `${count} ${many}`;
}

/** Everything the owner can type in the approval box, compared the way the engine does (spaces around are ignored). */
export function phraseMatches(typed: string, expected: string): boolean {
  return typed.trim() === expected;
}

/** How the screen names what a post shows: "il video", "la foto" or "le 5 slide". */
export function contentName(post: { kind?: string; slides: unknown[]; video?: string | null }): string {
  if (post.kind === 'reel' || (post.kind === 'story' && post.video)) return 'il video';
  return post.slides.length === 1 ? 'la foto' : `le ${post.slides.length} slide`;
}

/** A post made in the app has an internal code that means nothing to the owner: show plain words instead. */
export function postCode(key: string | null | undefined, plain = 'tuo post'): string {
  return !key || key.startsWith('DRAFT-') ? plain : key;
}
