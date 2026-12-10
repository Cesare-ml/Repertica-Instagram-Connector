/** The comment card ("PNG commenti"): formats, colours, line wrapping and name masking. */

export type ThemeKey = 'CLASSIC' | 'CHARCOAL' | 'SAGE' | 'TERRACOTTA' | 'PAPER';
export type FormatKey = 'WIDE' | 'SQUARE' | 'FEED' | 'STORY';
export type PrivacyMode = 'ORIGINAL' | 'DISCREET' | 'ANONYMOUS';

export const THEMES: Record<ThemeKey, { label: string; card: string; text: string; secondary: string; shadow: string }> = {
  CLASSIC: { label: 'Classico', card: 'rgba(239, 239, 239, .97)', text: '#111111', secondary: '#757575', shadow: 'rgba(0, 0, 0, .18)' },
  CHARCOAL: { label: 'Antracite', card: 'rgba(34, 37, 36, .98)', text: '#F7F5EF', secondary: '#B8C0BC', shadow: 'rgba(0, 0, 0, .32)' },
  SAGE: { label: 'Salvia', card: 'rgba(220, 232, 225, .98)', text: '#17342E', secondary: '#58756D', shadow: 'rgba(25, 50, 43, .18)' },
  TERRACOTTA: { label: 'Terracotta', card: 'rgba(235, 216, 203, .98)', text: '#3B2119', secondary: '#855D4D', shadow: 'rgba(72, 39, 28, .18)' },
  PAPER: { label: 'Carta', card: 'rgba(247, 241, 229, .98)', text: '#282118', secondary: '#766A59', shadow: 'rgba(62, 49, 29, .16)' },
};

interface Format {
  label: string; width: number; height: number; suffix: string; wide: boolean;
  card: { x: number; y: number; width: number; height: number; radius: number };
  avatar: { x: number; y: number; size: number };
  text: { x: number; maxWidth: number; zoneStart: number; zoneEnd: number; labelBaseline: number };
}

export const FORMATS: Record<FormatKey, Format> = {
  WIDE: {
    label: 'Panoramico', width: 1200, height: 400, suffix: 'panoramico', wide: true,
    card: { x: 24, y: 24, width: 1152, height: 352, radius: 52 }, avatar: { x: 82, y: 118, size: 136 },
    text: { x: 262, maxWidth: 850, zoneStart: 86, zoneEnd: 280, labelBaseline: 328 },
  },
  SQUARE: {
    label: 'Quadrato', width: 1080, height: 1080, suffix: 'quadrato', wide: false,
    card: { x: 36, y: 36, width: 1008, height: 1008, radius: 58 }, avatar: { x: 84, y: 92, size: 150 },
    text: { x: 84, maxWidth: 912, zoneStart: 320, zoneEnd: 810, labelBaseline: 950 },
  },
  FEED: {
    label: 'Post 4:5', width: 1080, height: 1350, suffix: 'post', wide: false,
    card: { x: 36, y: 36, width: 1008, height: 1278, radius: 58 }, avatar: { x: 84, y: 100, size: 156 },
    text: { x: 84, maxWidth: 912, zoneStart: 350, zoneEnd: 1050, labelBaseline: 1208 },
  },
  STORY: {
    label: 'Story 9:16', width: 1080, height: 1920, suffix: 'story', wide: false,
    card: { x: 48, y: 120, width: 984, height: 1680, radius: 64 }, avatar: { x: 100, y: 210, size: 160 },
    text: { x: 100, maxWidth: 880, zoneStart: 500, zoneEnd: 1460, labelBaseline: 1645 },
  },
};

export interface CardStyle {
  privacy: PrivacyMode;
  format: FormatKey;
  theme: ThemeKey;
  fontSize: number;   // 32–64
  maxLines: number;   // 1–5
}

export const DEFAULT_STYLE: CardStyle = { privacy: 'DISCREET', format: 'WIDE', theme: 'CLASSIC', fontSize: 52, maxLines: 2 };
export const MAX_CHARACTERS = 220;

const clamp = (value: unknown, min: number, max: number, fallback: number): number =>
  Number.isInteger(value) ? Math.min(max, Math.max(min, value as number)) : fallback;

/** Whatever was saved last time, made safe to use. */
export function cleanStyle(saved: unknown): CardStyle {
  const s = (saved && typeof saved === 'object' ? saved : {}) as Partial<CardStyle>;
  return {
    privacy: s.privacy === 'ORIGINAL' || s.privacy === 'ANONYMOUS' ? s.privacy : 'DISCREET',
    format: s.format && Object.hasOwn(FORMATS, s.format) ? s.format : 'WIDE',
    theme: s.theme && Object.hasOwn(THEMES, s.theme) ? s.theme : 'CLASSIC',
    fontSize: clamp(s.fontSize, 32, 64, 52),
    maxLines: clamp(s.maxLines, 1, 5, 2),
  };
}

export function maskUsername(username: string, mode: PrivacyMode): string {
  const clean = (username.trim() || 'utente').replace(/^@/u, '');
  if (mode === 'ANONYMOUS') return 'utente Instagram';
  if (mode === 'ORIGINAL' || clean.length <= 4) return clean;
  const start = Math.min(3, Math.max(1, clean.length - 2));
  const end = Math.min(2, clean.length - start);
  return `${clean.slice(0, start)}${'•'.repeat(Math.min(8, clean.length - start - end))}${clean.slice(-end)}`;
}

export function replyLabel(username: string, mode: PrivacyMode): string {
  return mode === 'ANONYMOUS' ? 'Risposta a utente Instagram' : `Risposta a @${maskUsername(username, mode)}`;
}

type Measure = Pick<CanvasRenderingContext2D, 'measureText'>;

function ellipsize(context: Measure, text: string, maxWidth: number): string {
  if (context.measureText(text).width <= maxWidth) return text;
  let value = text.trimEnd();
  while (value && context.measureText(`${value}…`).width > maxWidth) value = value.slice(0, -1);
  return `${value.trimEnd()}…`;
}

function forceEllipsis(context: Measure, text: string, maxWidth: number): string {
  const clean = text.replace(/…+$/u, '').trimEnd();
  if (!clean) return '…';
  return context.measureText(`${clean}…`).width <= maxWidth ? `${clean}…` : ellipsize(context, clean, maxWidth);
}

export function truncateCharacters(text: string, max = MAX_CHARACTERS): { text: string; truncated: boolean } {
  const normalized = text.replace(/\r\n?/gu, '\n').trim();
  if (!normalized) return { text: 'Commento Instagram', truncated: false };
  if (normalized.length <= max) return { text: normalized, truncated: false };
  return { text: `${normalized.slice(0, Math.max(1, max - 1)).trimEnd()}…`, truncated: true };
}

export function wrapLines(context: Measure, text: string, maxWidth: number, maxLines: number): { lines: string[]; truncated: boolean } {
  const paragraphs = text.split('\n');
  const lines: string[] = [];
  let truncated = false;

  paragraphLoop:
  for (let p = 0; p < paragraphs.length; p += 1) {
    const words = paragraphs[p].trim().split(/\s+/u).filter(Boolean);
    if (!words.length) {
      if (lines.length < maxLines && p < paragraphs.length - 1) lines.push('');
      else if (p < paragraphs.length - 1) truncated = true;
      if (truncated) break;
      continue;
    }
    let current = '';
    for (const word of words) {
      const candidate = current ? `${current} ${word}` : word;
      if (context.measureText(candidate).width <= maxWidth) {
        current = candidate;
        continue;
      }
      if (!current) {
        lines.push(ellipsize(context, word, maxWidth));
        truncated = true;
        break paragraphLoop;
      }
      lines.push(current);
      current = word;
      if (lines.length >= maxLines) {
        truncated = true;
        break paragraphLoop;
      }
      if (context.measureText(current).width > maxWidth) {
        lines.push(ellipsize(context, current, maxWidth));
        current = '';
        truncated = true;
        break paragraphLoop;
      }
    }
    if (current) {
      if (lines.length < maxLines) lines.push(current);
      else truncated = true;
    }
    if (p < paragraphs.length - 1 && lines.length >= maxLines) {
      truncated = true;
      break;
    }
  }

  if (!lines.length) lines.push('Commento Instagram');
  if (lines.length > maxLines) {
    lines.length = maxLines;
    truncated = true;
  }
  if (truncated) lines[lines.length - 1] = forceEllipsis(context, lines[lines.length - 1], maxWidth);
  return { lines, truncated };
}

const lineHeightOf = (fontSize: number): number => fontSize + 8;

/** The original wide card at its standard type size keeps the exact positions it always had. */
const classicWide = (style: CardStyle): boolean => FORMATS[style.format].wide && style.maxLines <= 2 && style.fontSize === 52;

/** How many lines really fit in this format at this type size. */
export function linesThatFit(style: CardStyle): number {
  const format = FORMATS[style.format];
  if (classicWide(style)) return style.maxLines;
  const lineHeight = lineHeightOf(style.fontSize);
  if (format.wide) {
    const first = Math.round(Math.max(86, 76 + style.fontSize * 0.3));
    return Math.min(style.maxLines, Math.max(1, Math.floor((format.text.zoneEnd - first) / lineHeight) + 1));
  }
  const zone = format.text.zoneEnd - format.text.zoneStart;
  return Math.min(style.maxLines, Math.max(1, Math.floor((zone - style.fontSize) / lineHeight) + 1));
}

function baselines(style: CardStyle, count: number): { first: number; label: number } {
  const format = FORMATS[style.format];
  if (classicWide(style)) return { first: count === 1 ? 174 : 140, label: count === 1 ? 244 : 272 };
  if (format.wide) return { first: Math.round(Math.max(86, 76 + style.fontSize * 0.3)), label: format.text.labelBaseline };
  const block = style.fontSize + Math.max(0, count - 1) * lineHeightOf(style.fontSize);
  const top = format.text.zoneStart + Math.max(0, format.text.zoneEnd - format.text.zoneStart - block) / 2;
  return { first: Math.round(top + style.fontSize * 0.82), label: format.text.labelBaseline };
}

/** A number that stays the same for the same person, to pick the colours of the drawn avatar. */
export function seedOf(username: string): number {
  return [...username].reduce((sum, letter) => (sum * 31 + letter.codePointAt(0)!) % 100_000, 7);
}

function drawAvatar(context: CanvasRenderingContext2D, x: number, y: number, size: number, seed: number): void {
  const palettes = [['#e8a66a', '#6e8f72'], ['#c77b67', '#829a79'], ['#d2b36d', '#657f75'], ['#b78092', '#718b75']];
  const [body, leaf] = palettes[Math.abs(seed) % palettes.length];
  context.fillStyle = '#eee7dc';
  context.fillRect(x, y, size, size);
  context.fillStyle = body;
  context.beginPath();
  context.arc(x + size * 0.5, y + size * 0.57, size * 0.28, 0, Math.PI * 2);
  context.fill();
  context.fillStyle = leaf;
  context.beginPath();
  context.ellipse(x + size * 0.62, y + size * 0.27, size * 0.18, size * 0.09, -0.45, 0, Math.PI * 2);
  context.fill();
}

/** Draws the card on the canvas (resized to the format, transparent around the card). Says whether text was cut. */
export function drawCommentCard(
  canvas: HTMLCanvasElement,
  comment: { username: string; text: string },
  style: CardStyle,
  photo: HTMLImageElement | null = null,
): { truncated: boolean } {
  const format = FORMATS[style.format];
  const theme = THEMES[style.theme];
  canvas.width = format.width;
  canvas.height = format.height;
  const context = canvas.getContext('2d')!;

  context.shadowColor = theme.shadow;
  context.shadowBlur = 18;
  context.shadowOffsetY = 7;
  context.beginPath();
  context.roundRect(format.card.x, format.card.y, format.card.width, format.card.height, format.card.radius);
  context.fillStyle = theme.card;
  context.fill();
  context.shadowColor = 'transparent';

  const { x, y, size } = format.avatar;
  context.save();
  context.beginPath();
  context.arc(x + size / 2, y + size / 2, size / 2, 0, Math.PI * 2);
  context.clip();
  if (photo) {
    const scale = Math.max(size / photo.width, size / photo.height);
    context.drawImage(photo, x + (size - photo.width * scale) / 2, y + (size - photo.height * scale) / 2,
      photo.width * scale, photo.height * scale);
  } else {
    drawAvatar(context, x, y, size, seedOf(comment.username));
  }
  context.restore();

  context.fillStyle = theme.text;
  context.font = `500 ${style.fontSize}px Arial, Helvetica, sans-serif`;
  context.textBaseline = 'alphabetic';
  const cut = truncateCharacters(comment.text);
  const wrapped = wrapLines(context, cut.text, format.text.maxWidth, linesThatFit(style));
  const at = baselines(style, wrapped.lines.length);
  wrapped.lines.forEach((line, index) => context.fillText(line, format.text.x, at.first + index * lineHeightOf(style.fontSize)));

  context.fillStyle = theme.secondary;
  context.font = '400 34px Arial, Helvetica, sans-serif';
  context.fillText(ellipsize(context, replyLabel(comment.username, style.privacy), format.text.maxWidth), format.text.x, at.label);
  return { truncated: cut.truncated || wrapped.truncated };
}
