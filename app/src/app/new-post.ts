/** The pure rules of the "Nuovo post" screen. */

export interface ChosenPhoto { path: string; view: string; name: string; width: number; height: number }
export interface ChosenVideo { path: string; view: string; name: string; seconds: number; width: number; height: number; megabytes: number }

export const MAX_PHOTOS = 20;
export const STORY_SECONDS = 60;

/** Whether a photo has the shape of a phone screen, so a story needs no coloured margin around it. */
export function fillsTheScreen(photo: { width: number; height: number } | undefined): boolean {
  return !!photo && Math.abs(photo.width / photo.height - 9 / 16) < 0.01;
}

/** Moves one photo a step left or right; the order on screen is the order of the slides. */
export function moved<T>(list: T[], index: number, step: -1 | 1): T[] {
  const target = index + step;
  if (index < 0 || target < 0 || index >= list.length || target >= list.length) return list;
  const next = [...list];
  [next[index], next[target]] = [next[target], next[index]];
  return next;
}

/** Whether some photo will get a coloured margin: Instagram gives every slide the shape of the first one. */
export function needsBackground(photos: { width: number; height: number }[]): boolean {
  if (!photos.length) return false;
  const shape = (p: { width: number; height: number }) => p.width / p.height;
  const first = Math.min(1.91, Math.max(0.8, shape(photos[0])));
  return photos.some(p => Math.abs(shape(p) - first) > 0.01);
}

/** Photos added to the ones already chosen: no file twice, never more than Instagram takes. */
export function addPaths(current: string[], added: string[]): { paths: string[]; dropped: number } {
  const all = [...new Set([...current, ...added])];
  return { paths: all.slice(0, MAX_PHOTOS), dropped: Math.max(0, all.length - MAX_PHOTOS) };
}

/** Tomorrow at 18:00, as a date-and-time field wants it: a starting suggestion the owner can change or clear. */
export function suggestedWhen(now: Date): string {
  const day = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  const two = (n: number) => String(n).padStart(2, '0');
  return `${day.getFullYear()}-${two(day.getMonth() + 1)}-${two(day.getDate())}T18:00`;
}

export function duration(seconds: number): string {
  const whole = Math.round(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`;
}
