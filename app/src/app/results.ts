/** Pure helpers for the Results screen: wording, sorting, number formats. No Angular, easy to test. */
import { daysBetween, dayText } from './format';
import type { MilestoneChoice, ResultGroup, ResultPost, ResultSignal, ResultWaiting } from './models';

export const MILESTONE_CHOICES: Array<{ value: MilestoneChoice; label: string }> = [
  { value: 'auto', label: 'Automatico' },
  { value: 24, label: '1 giorno' },
  { value: 72, label: '3 giorni' },
  { value: 168, label: '7 giorni' },
  { value: 336, label: '14 giorni' },
  { value: 720, label: '30 giorni' },
];

export function validMilestone(value: unknown): MilestoneChoice {
  return MILESTONE_CHOICES.find(c => String(c.value) === String(value))?.value ?? 'auto';
}

/** Below this many posts a ranking says nothing: only the raw numbers are shown. */
export const MIN_COMPARE = 3;

export function ageText(hours: number): string {
  const days = Math.round(hours / 24);
  return days === 1 ? '1 giorno' : `${days} giorni`;
}

const COUNT = new Intl.NumberFormat('it-IT', { maximumFractionDigits: 0 });
const INDEX = new Intl.NumberFormat('it-IT', { minimumFractionDigits: 1, maximumFractionDigits: 1 });

export function countText(value: number | null | undefined): string {
  return typeof value === 'number' ? COUNT.format(value) : '—';
}

/** 1.84 → "1,8×": how many times a typical post. */
export function indexText(value: number | null | undefined): string {
  return typeof value === 'number' ? `${INDEX.format(value)}×` : '—';
}

export interface Level {
  label: string;
  tone: 'ok' | 'muted' | 'warn';
}

/** The same borders the engine uses for its hints: 1.25 and up is above, 0.75 and down is below. */
export function indexLevel(value: number | null): Level | null {
  if (value === null) return null;
  if (value >= 1.75) return { label: 'Molto sopra la media', tone: 'ok' };
  if (value >= 1.25) return { label: 'Sopra la media', tone: 'ok' };
  if (value > 0.75) return { label: 'Nella media', tone: 'muted' };
  return { label: 'Sotto la media', tone: 'warn' };
}

export type SortKey = 'index' | 'reach' | 'shares' | 'saved' | 'date';

export const SORT_CHOICES: Array<{ value: SortKey; label: string }> = [
  { value: 'index', label: 'I migliori' },
  { value: 'reach', label: 'Persone raggiunte' },
  { value: 'shares', label: 'Condivisioni' },
  { value: 'saved', label: 'Salvataggi' },
  { value: 'date', label: 'Più recenti' },
];

export function validSort(value: unknown): SortKey {
  return SORT_CHOICES.find(c => c.value === value)?.value ?? 'index';
}

/** Highest first; a post without that number goes last; equal ones newest first. */
export function sortPosts(posts: ResultPost[], key: SortKey): ResultPost[] {
  const value = (p: ResultPost): number | null =>
    key === 'index' ? p.viral_index : key === 'reach' ? p.reach : key === 'date' ? Date.parse(p.published_at) : p.metrics[key] ?? null;
  return [...posts].sort((a, b) => {
    const x = value(a);
    const y = value(b);
    if (x === null || y === null) {
      if (x !== y) return x === null ? 1 : -1;
    } else if (x !== y) {
      return y - x;
    }
    return Date.parse(b.published_at) - Date.parse(a.published_at);
  });
}

const DIMENSION_NAMES: Record<string, string> = {
  format: 'Formato', pillar: 'Tema', slot: 'Fascia oraria', hook: 'Gancio', template_cover: 'Meme in copertina',
  weekday: 'Giorno', hour: 'Ora', slides: 'Numero di slide', caption_length: 'Lunghezza del testo',
  cta: 'Invito a salvare', question: 'Domanda nel testo',
};
const DIMENSION_ORDER = Object.keys(DIMENSION_NAMES);

export function dimensionName(dimension: string): string {
  return DIMENSION_NAMES[dimension] ?? dimension;
}

/** The ways of grouping that have something to compare (at least two groups), the useful ones first. */
export function comparableDimensions(groups: Record<string, ResultGroup[]>): string[] {
  const place = (d: string) => {
    const index = DIMENSION_ORDER.indexOf(d);
    return index < 0 ? DIMENSION_ORDER.length : index;
  };
  return Object.keys(groups).filter(d => groups[d].length >= 2).sort((a, b) => place(a) - place(b) || a.localeCompare(b));
}

const WEEKDAY_NAMES: Record<string, string> = {
  lun: 'Lunedì', mar: 'Martedì', mer: 'Mercoledì', gio: 'Giovedì', ven: 'Venerdì', sab: 'Sabato', dom: 'Domenica',
};

export function valueName(dimension: string, value: string): string {
  switch (dimension) {
    case 'weekday': return WEEKDAY_NAMES[value] ?? value;
    case 'hour': return `Alle ${Number(value)}`;
    case 'slides': return `${value} slide`;
    case 'caption_length': return value === '<300' ? 'Corto (sotto 300 caratteri)' : value === '>500' ? 'Lungo (oltre 500)' : 'Medio (300–500)';
    case 'cta': return value === 'nessuna' ? 'Senza invito' : 'Chiede di salvare o mandare';
    case 'question': return value === 'no' ? 'Senza domande' : 'Con una domanda';
    default: return value;
  }
}

/** What a group is ranked by: against posts of the same format when the engine could, else on its own. */
export function groupScore(group: ResultGroup): number {
  return group.median_vs_format ?? group.median_viral_index;
}

/** The scale of the bars: at least 0–2×, so the "typical post" mark sits in the middle when nothing goes further. */
export function barScale(groups: ResultGroup[]): number {
  return Math.max(2, ...groups.map(groupScore));
}

export interface Hint {
  verb: string;
  tone: 'ok' | 'info' | 'warn';
  text: string;
}

const HINTS: Record<ResultSignal['type'], { verb: string; tone: Hint['tone'] }> = {
  double_down: { verb: 'Fanne ancora', tone: 'ok' },
  test_again: { verb: 'Riprovalo', tone: 'info' },
  retire_candidate: { verb: 'Mettilo da parte', tone: 'warn' },
};

export function hintFor(signal: ResultSignal): Hint {
  const what = `${dimensionName(signal.dimension)}: «${valueName(signal.dimension, signal.value)}»`;
  const posts = signal.n === 1 ? '1 post' : `${signal.n} post`;
  const times = `${INDEX.format(signal.median_viral_index)} volte un post tipico`;
  return { ...HINTS[signal.type], text: `${what} — ${posts}, ${times}${signal.like_for_like ? ' a parità di formato' : ''}` };
}

export interface FollowerSummary {
  now: number;
  /** Change since about a week before the last reading (or since the first one, when there is less history). */
  delta: number | null;
  days: number | null;
}

export function followerSummary(points: Array<{ at: string; followers: number }>): FollowerSummary | null {
  if (!points.length) return null;
  const last = points[points.length - 1];
  const weekBefore = Date.parse(last.at) - 7 * 86_400_000;
  const earlier = [...points].reverse().find(p => Date.parse(p.at) <= weekBefore) ?? points[0];
  if (earlier === last) return { now: last.followers, delta: null, days: null };
  const days = Math.max(1, Math.round((Date.parse(last.at) - Date.parse(earlier.at)) / 86_400_000));
  return { now: last.followers, delta: last.followers - earlier.followers, days };
}

export function followerCaption(summary: FollowerSummary): string {
  if (summary.delta === null || summary.days === null) return 'follower';
  const sign = summary.delta > 0 ? '+' : summary.delta < 0 ? '−' : '±';
  return `follower (${sign}${COUNT.format(Math.abs(summary.delta))} in ${summary.days === 1 ? '1 giorno' : `${summary.days} giorni`})`;
}

/** "oggi dopo le 19:01", "domani dopo le 19:01", "mer 16 dic dopo le 19:01", or that it is on its way. */
export function expectedText(at: string, now: Date, today: string): string {
  if (Date.parse(at) <= now.getTime()) return 'in arrivo, di solito entro un\'ora';
  const date = at.slice(0, 10);
  const time = at.slice(11, 16);
  const days = daysBetween(today, date);
  const day = days === 0 ? 'oggi' : days === 1 ? 'domani' : dayText(date, today);
  return `${day} dopo le ${time}`;
}

export function waitingText(post: ResultWaiting, milestoneHours: number, now: Date, today: string): string {
  if (post.no_data) return 'Instagram non ha dato i numeri';
  if (post.has_numbers) return `numeri a ${ageText(milestoneHours)}: ${expectedText(post.compare_at, now, today)}`;
  return `primi numeri ${expectedText(post.first_at, now, today)}`;
}

/** The post whose first numbers come next, for the "still waiting" message. */
export function nextToArrive(waiting: ResultWaiting[]): ResultWaiting | null {
  const fresh = waiting.filter(w => !w.no_data && !w.has_numbers);
  return fresh.sort((a, b) => Date.parse(a.first_at) - Date.parse(b.first_at))[0] ?? null;
}
