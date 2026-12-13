// What kind of message it is, from the fields Meta sends. The kinds in QUIET are the ones that rarely need an answer:
// an emoji, a mention in someone's story, a silent reaction to a story.

export const QUIET = ['reaction', 'mention', 'story_reply'];
const MAX_TEXT = 1200;          // an Instagram message holds 1000 characters

const emojiOnly = (text) => /\p{Extended_Pictographic}/u.test(text) && !/[\p{L}\p{N}?]/u.test(text);

function attachmentName(attachment) {
  const mime = String(attachment?.mime_type || '');
  if (attachment?.image_data || mime.startsWith('image/')) return 'foto';
  if (attachment?.video_data || mime.startsWith('video/')) return 'video';
  if (mime.startsWith('audio/')) return 'audio';
  return 'allegato';
}

/** {kind, text}. Only words are copied: never a picture, a recording or a link to them. */
export function classify(message) {
  const text = String(message?.message || '').trim().slice(0, MAX_TEXT);
  if (text) return { kind: emojiOnly(text) ? 'reaction' : 'text', text };
  if (message?.story?.mention) return { kind: 'mention', text: '' };
  if (message?.story) return { kind: 'story_reply', text: '' };
  const attachments = message?.attachments?.data || [];
  const card = attachments.find((item) => item?.generic_template);
  if (card) return { kind: 'card', text: String(card.generic_template.title || '').slice(0, 300) };
  if (attachments.length) return { kind: 'media', text: [...new Set(attachments.map(attachmentName))].join(', ') };
  if (message?.shares?.data?.length) return { kind: 'share', text: '' };
  return { kind: 'other', text: '' };
}
