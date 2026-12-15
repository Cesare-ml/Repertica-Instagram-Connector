-- Private Instagram chats and optional Facebook Page conversations. Instagram keeps its original ids.
-- Messenger chat and message ids are namespaced by Page, including in the sends ledger.
-- Times are seconds since 1970, UTC.
CREATE TABLE IF NOT EXISTS chats (
  id          TEXT PRIMARY KEY,           -- Instagram's conversation id
  peer        TEXT NOT NULL DEFAULT '',   -- the other person's user name
  updated_time TEXT NOT NULL DEFAULT '',  -- as Meta gave it when the messages were last read
  updated_at  INTEGER NOT NULL DEFAULT 0,
  unreadable  INTEGER NOT NULL DEFAULT 0, -- Meta refuses this conversation's messages
  last_at     INTEGER,
  last_in_at  INTEGER,                    -- newest message from them
  last_out_at INTEGER,                    -- newest from the account
  label       TEXT NOT NULL DEFAULT '',   -- '' | client | quote | ignore
  note        TEXT NOT NULL DEFAULT '',
  done_at     INTEGER                     -- handled up to here: a newer message of theirs opens it again
);
CREATE INDEX IF NOT EXISTS chats_by_time ON chats(updated_at);

CREATE TABLE IF NOT EXISTS messages (
  id       TEXT PRIMARY KEY,
  chat_id  TEXT NOT NULL,
  sent_at  INTEGER NOT NULL,
  from_me  INTEGER NOT NULL,
  kind     TEXT NOT NULL,                 -- text | reaction | mention | story_reply | card | media | share | other
  text     TEXT NOT NULL DEFAULT ''       -- media are not copied, and no link to them is kept
);
CREATE INDEX IF NOT EXISTS messages_by_chat ON messages(chat_id, sent_at);
CREATE INDEX IF NOT EXISTS messages_by_age ON messages(sent_at);

CREATE TABLE IF NOT EXISTS state (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

-- One review slot per chat. Discarding keeps the message id, so the next run doesn't propose it again.
CREATE TABLE IF NOT EXISTS reply_drafts (
  chat_id TEXT PRIMARY KEY,
  id TEXT NOT NULL UNIQUE,
  message_id TEXT NOT NULL,
  revision TEXT NOT NULL,
  text TEXT NOT NULL,
  author TEXT NOT NULL,
  updated_at INTEGER NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('pending','sending','unknown','discarded','sent'))
);
CREATE INDEX IF NOT EXISTS drafts_by_age ON reply_drafts(updated_at);

CREATE TABLE IF NOT EXISTS reply_settings (
  id INTEGER PRIMARY KEY CHECK(id=1),
  instructions TEXT NOT NULL,
  revision TEXT NOT NULL,
  review_only INTEGER NOT NULL DEFAULT 1
);

-- Replies sent from here: enough to never send one twice and to hold the hourly limit. The text is not kept here.
CREATE TABLE IF NOT EXISTS sends (
  id        INTEGER PRIMARY KEY,
  chat_id   TEXT NOT NULL,
  text_hash TEXT NOT NULL,
  at        INTEGER NOT NULL,
  status    TEXT NOT NULL                 -- sending | sent | failed | unknown
);

-- Sign-in of the AI assistants (OAuth). Only hashes of codes and tokens are stored.
CREATE TABLE IF NOT EXISTS oauth_clients (
  id            TEXT PRIMARY KEY,
  name          TEXT NOT NULL,
  redirect_uris TEXT NOT NULL,            -- JSON list
  created_at    INTEGER NOT NULL
);
-- The assistants the owner signed in from a page that said they may send.
CREATE TABLE IF NOT EXISTS oauth_send (
  client_id TEXT PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS oauth_codes (
  hash         TEXT PRIMARY KEY,
  client_id    TEXT NOT NULL,
  redirect_uri TEXT NOT NULL,
  challenge    TEXT NOT NULL,
  expires_at   INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS oauth_tokens (
  hash       TEXT PRIMARY KEY,
  kind       TEXT NOT NULL,               -- access | refresh
  client_id  TEXT NOT NULL,
  expires_at INTEGER NOT NULL
);
