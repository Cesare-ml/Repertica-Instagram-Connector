/** The words and small rules of the "Chat" screen (no Angular here, so it can be tested on its own). */

export type ChatFilter = 'to_reply' | 'reactions' | 'clients' | 'all' | 'ignored';
export type ChatLabel = 'client' | 'quote' | 'ignore' | 'none';

export interface ChatMessage {
  at: string;
  from: 'me' | 'them';
  kind: 'text' | 'reaction' | 'mention' | 'story_reply' | 'card' | 'media' | 'share' | 'other';
  text: string;
}

export interface Chat {
  id: string;
  user: string | null;
  profile_url: string | null;
  label: ChatLabel;
  note: string;
  handled: boolean;
  waiting: boolean;
  needs_reply: boolean;
  waiting_hours: number | null;
  last_message_at: string | null;
  reply_window_until: string | null;
  unreadable: boolean;
  messages: ChatMessage[];
}

export interface ChatsJob { kind: 'on' | 'off'; lines: string[]; done: boolean; ok: boolean }

export interface ChatsScreen {
  active: boolean;
  ready: boolean;
  node: boolean;
  job: ChatsJob | null;
  problem?: string;
  now?: string;
  updated_at?: string | null;
  error?: string | null;
  complete?: boolean;
  counts?: Record<ChatFilter, number>;
  total?: number;
  chats?: Chat[];
}

export const CHAT_FILTERS: readonly [ChatFilter, string][] = [
  ['to_reply', 'Da rispondere'],
  ['reactions', 'Reazioni e storie'],
  ['clients', 'Clienti e preventivi'],
  ['all', 'Tutte'],
  ['ignored', 'Ignorate'],
];

export const EMPTY_TEXT: Record<ChatFilter, string> = {
  to_reply: 'Nessuno sta aspettando una risposta.',
  reactions: 'Nessuna reazione o menzione in attesa.',
  clients: 'Nessuna chat segnata come cliente o preventivo.',
  all: 'Ancora nessuna chat.',
  ignored: 'Nessuna chat ignorata.',
};

export const LABEL_NAMES: Record<ChatLabel, string> = {
  client: 'Cliente', quote: 'Preventivo', ignore: 'Ignorata', none: '',
};

export function userName(chat: Pick<Chat, 'user'>): string {
  return chat.user ? `@${chat.user}` : 'utente senza nome';
}

/** What to write for a message that is not only words. */
export function messageText(message: ChatMessage): string {
  switch (message.kind) {
    case 'mention': return message.from === 'me' ? 'Menzione in una storia' : 'Ti ha menzionato in una storia';
    case 'story_reply': return message.from === 'me' ? 'Reazione a una storia' : 'Reazione a una tua storia';
    case 'card': return message.text ? `Contenuto condiviso: ${message.text}` : 'Contenuto condiviso';
    case 'media': return `[${message.text || 'allegato'}]`;
    case 'share': return '[contenuto condiviso]';
    case 'other': return '[messaggio visibile solo su Instagram]';
    default: return message.text;
  }
}

export function previewLine(chat: Chat): string {
  if (chat.unreadable) return 'Instagram non permette di leggerla qui';
  const last = chat.messages.at(-1);
  if (!last) return '';
  return `${last.from === 'me' ? 'Tu: ' : ''}${messageText(last)}`;
}

export function waitingText(hours: number | null): string {
  if (hours === null) return '';
  if (hours < 1) return 'da meno di un\'ora';
  if (hours < 48) return `da ${hours === 1 ? 'un\'ora' : `${hours} ore`}`;
  return `da ${Math.floor(hours / 24)} giorni`;
}

const MONTHS = ['gen', 'feb', 'mar', 'apr', 'mag', 'giu', 'lug', 'ago', 'set', 'ott', 'nov', 'dic'];

/** "2026-12-13 14:05" (the service's local time) as "oggi 14:05", "ieri 14:05", "3 dic 14:05". */
export function shortWhen(stamp: string | null | undefined, now: string | null | undefined): string {
  if (!stamp) return '';
  const [day, time] = stamp.split(' ');
  const today = (now ?? '').split(' ')[0];
  if (day === today) return `oggi ${time}`;
  const before = today ? new Date(Date.parse(`${today}T00:00:00Z`) - 86_400_000).toISOString().slice(0, 10) : '';
  if (day === before) return `ieri ${time}`;
  const [, month, date] = day.split('-');
  return `${Number(date)} ${MONTHS[Number(month) - 1]} ${time}`;
}
