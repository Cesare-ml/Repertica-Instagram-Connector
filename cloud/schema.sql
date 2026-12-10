-- The cloud's copy of the posts the PC has queued. The PC stays the place where posts are written and approved;
-- the cloud only publishes what it was sent, and reports back what happened.
CREATE TABLE IF NOT EXISTS jobs (
  id            TEXT PRIMARY KEY,           -- the PC's job id
  draft_id      TEXT NOT NULL,
  publish_at    INTEGER NOT NULL,           -- seconds since 1970, UTC
  grace_minutes INTEGER NOT NULL,
  caption       TEXT NOT NULL,
  urls          TEXT NOT NULL,              -- JSON list of public image addresses
  user_tags     TEXT NOT NULL,              -- JSON list
  label         TEXT NOT NULL DEFAULT '',
  status        TEXT NOT NULL DEFAULT 'scheduled',  -- scheduled | running | published | missed | failed | needs_review | cancelled
  attempts      INTEGER NOT NULL DEFAULT 0,
  not_before    INTEGER,
  claimed_at    INTEGER,
  finished_at   INTEGER,
  media_id      TEXT,
  last_error    TEXT,
  updated_at    INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_due ON jobs(status, publish_at);

CREATE TABLE IF NOT EXISTS state (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

-- Comment automations. The owner writes and activates them on the PC; the cloud receives only the activated ones.
CREATE TABLE IF NOT EXISTS automations (
  id               TEXT PRIMARY KEY,
  definition       TEXT NOT NULL,            -- JSON: exactly what the owner confirmed
  digest           TEXT NOT NULL,
  status           TEXT NOT NULL,            -- active | paused | off
  activated_at     TEXT,
  restart_at       TEXT,                     -- reading starts again from here after a pause
  scan_from        TEXT,
  rotation         TEXT,
  last_polled_at   TEXT,
  last_poll_error  TEXT,
  first_dm_at      TEXT
);
-- One row per comment that matched. The two unique indexes are the guarantee that nobody is answered twice.
CREATE TABLE IF NOT EXISTS events (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  automation_id    TEXT NOT NULL,
  comment_id       TEXT NOT NULL,
  media_id         TEXT NOT NULL,
  user_key         TEXT,
  dedupe_key       TEXT,
  username         TEXT,
  comment_text     TEXT,
  comment_at       TEXT,
  matched_keyword  TEXT,
  state            TEXT NOT NULL,
  reason           TEXT,
  detail           TEXT,
  dm_state         TEXT NOT NULL DEFAULT 'pending',
  dm_text          TEXT,
  dm_message_id    TEXT,
  dm_at            TEXT,
  reply_state      TEXT NOT NULL DEFAULT 'none',
  reply_text       TEXT,
  reply_comment_id TEXT,
  reply_at         TEXT,
  attempts         INTEGER NOT NULL DEFAULT 0,
  next_attempt_at  TEXT,
  created_at       TEXT NOT NULL,
  updated_at       TEXT NOT NULL,
  seq              INTEGER NOT NULL DEFAULT 0   -- grows at every change: the PC asks only for what is new
);
CREATE UNIQUE INDEX IF NOT EXISTS event_per_comment ON events(automation_id, comment_id);
CREATE UNIQUE INDEX IF NOT EXISTS one_answer_per_key ON events(automation_id, dedupe_key) WHERE dedupe_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS events_open ON events(state, next_attempt_at);
CREATE INDEX IF NOT EXISTS events_by_seq ON events(seq);

-- Posts whose numbers the cloud reads at 1, 3, 7, 14 and 30 days, and what it read.
CREATE TABLE IF NOT EXISTS media (
  media_id      TEXT PRIMARY KEY,
  published_at  INTEGER NOT NULL,           -- seconds since 1970, UTC
  done          INTEGER NOT NULL DEFAULT 0, -- the oldest age (hours) already read
  next_try      INTEGER
);
CREATE TABLE IF NOT EXISTS readings (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  media_id     TEXT NOT NULL,
  taken_at     TEXT NOT NULL,
  milestone    INTEGER NOT NULL,
  age_hours    REAL NOT NULL,
  metrics      TEXT NOT NULL,
  unavailable  TEXT NOT NULL,
  fields       TEXT NOT NULL,
  error        TEXT
);
CREATE TABLE IF NOT EXISTS followers (
  taken_at     TEXT PRIMARY KEY,
  followers    INTEGER NOT NULL,
  media_count  INTEGER
);
