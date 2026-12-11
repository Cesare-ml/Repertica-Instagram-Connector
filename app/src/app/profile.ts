/** The Instagram page preview: which covers the grid shows and in which order. No Angular, easy to test. */
import { dayText } from './format';
import type { PlanItem } from './models';

/** "A calendario completato": more posts than any calendar will ever hold. */
export const AHEAD_ALL = 10_000;
/** How many of the coming posts the owner can add to the page, to see how it looks after they are out. */
export const AHEAD_CHOICES: readonly number[] = [0, 3, 6, 9, 12, 18, 24, 36, 60, AHEAD_ALL];
export const AHEAD_DEFAULT = 12;

export function aheadLabel(ahead: number): string {
  if (ahead <= 0) return 'Oggi, solo i già pubblicati';
  if (ahead >= AHEAD_ALL) return 'A calendario completato';
  return `Dopo i prossimi ${ahead} post`;
}

/** A remembered choice that is no longer on the list (or was never a number) falls back to the default. */
export function validAhead(value: unknown): number {
  const number = typeof value === 'string' ? Number(value) : value;
  return typeof number === 'number' && AHEAD_CHOICES.includes(number) ? number : AHEAD_DEFAULT;
}

/**
 * Slides are 4:5 (1080x1350); Instagram lists them on the profile as 3:4 pictures, cutting the sides.
 * What is cut, as a share of the slide's width on each side: 1 - (3/4) / (4/5) = 6.25% in all, 3.125% per side.
 */
export const SLIDE_RATIO = 4 / 5;
export const GRID_RATIO = 3 / 4;
export const CUT_PER_SIDE = (1 - GRID_RATIO / SLIDE_RATIO) / 2;

export interface Tile {
  item: PlanItem;
  /** Already on the profile (published). The others are planned: they take this place once they are out. */
  live: boolean;
}

export interface ProfilePreview {
  /** In the order of the grid: Instagram lists the newest post first, top left. */
  tiles: Tile[];
  /** How many of the tiles are already published, and how many are still to come. */
  live: number;
  planned: number;
  /** Planned posts beyond the chosen horizon: not in the grid. */
  later: number;
  /** Planned posts without a day: they have no place in the order yet. */
  undated: number;
}

function instant(item: PlanItem): number {
  const at = item.planned_at ? Date.parse(item.planned_at) : NaN;
  return Number.isNaN(at) ? Number.NEGATIVE_INFINITY : at;
}

/** Oldest first; posts at the same moment (or with no moment) keep the order they came in. */
function chronological(items: PlanItem[]): PlanItem[] {
  return items
    .map((item, index) => ({ item, index, at: instant(item) }))
    .sort((a, b) => a.at - b.at || a.index - b.index)
    .map(entry => entry.item);
}

/**
 * The profile as it will be once the next ``ahead`` posts are out: those first, the last to come on top, then what is
 * already published, newest first. A post that is not published yet, even a missed or failed one, takes its place by
 * its date; one without a date has none.
 */
export function profilePreview(entries: PlanItem[], ahead: number): ProfilePreview {
  const published: PlanItem[] = [];
  const coming: PlanItem[] = [];
  let undated = 0;
  for (const item of entries) {
    if (item.kind === 'story') continue;          // stories are not part of the profile
    if (item.state === 'published') published.push(item);
    else if (!item.planned_at) undated += 1;
    else coming.push(item);
  }
  const shown = chronological(coming).slice(0, Math.max(0, Math.floor(ahead)));
  const tiles: Tile[] = [
    ...shown.reverse().map(item => ({ item, live: false })),
    ...chronological(published).reverse().map(item => ({ item, live: true })),
  ];
  return { tiles, live: published.length, planned: shown.length, later: coming.length - shown.length, undated };
}

/** The little label on a planned cover: "10 dic" and "09:00". The weekday is noise on a small picture. */
export function pillText(item: PlanItem, today: string): { day: string; time: string } {
  const day = item.when.date ? dayText(item.when.date, today).replace(/^\S+\s/, '') : 'senza data';
  return { day, time: item.when.time ?? '' };
}
