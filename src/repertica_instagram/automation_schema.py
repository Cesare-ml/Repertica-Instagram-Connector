"""Tables of the comment automations (v0.6.0). Additive only: an older database simply gets them on first open."""

SCHEMA = '''
CREATE TABLE IF NOT EXISTS automations (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    media_id TEXT NOT NULL,
    media_label TEXT,
    media_permalink TEXT,
    match_mode TEXT NOT NULL,
    keywords TEXT NOT NULL,
    dm_text TEXT NOT NULL,
    destination_url TEXT,
    destination_title TEXT,
    reply_enabled INTEGER NOT NULL DEFAULT 0,
    reply_variants TEXT NOT NULL DEFAULT '[]',
    reply_rotation TEXT,
    dedupe_mode TEXT NOT NULL DEFAULT 'ONCE_PER_USER',
    starts_at TEXT,
    ends_at TEXT,
    include_existing INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'draft',
    activated_digest TEXT,
    activated_at TEXT,
    scan_from TEXT,
    last_polled_at TEXT,
    last_poll_error TEXT,
    first_dm_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS automations_by_media ON automations(media_id);
-- One row per comment that matched an automation. The two unique indexes are the guarantee that nobody is
-- answered twice: one row per (automation, comment), and one claim per (automation, person) or comment.
CREATE TABLE IF NOT EXISTS automation_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    automation_id TEXT NOT NULL,
    comment_id TEXT NOT NULL,
    media_id TEXT NOT NULL,
    user_key TEXT,
    dedupe_key TEXT,
    username TEXT,
    comment_text TEXT,
    comment_at TEXT,
    matched_keyword TEXT,
    state TEXT NOT NULL,
    reason TEXT,
    detail TEXT,
    dm_state TEXT NOT NULL DEFAULT 'pending',
    dm_text TEXT,
    dm_message_id TEXT,
    dm_at TEXT,
    reply_state TEXT NOT NULL DEFAULT 'none',
    reply_text TEXT,
    reply_comment_id TEXT,
    reply_at TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(automation_id) REFERENCES automations(id)
);
CREATE UNIQUE INDEX IF NOT EXISTS automation_event_per_comment ON automation_events(automation_id, comment_id);
CREATE UNIQUE INDEX IF NOT EXISTS automation_one_answer_per_key ON automation_events(automation_id, dedupe_key)
  WHERE dedupe_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS automation_events_open ON automation_events(state, next_attempt_at);
CREATE INDEX IF NOT EXISTS automation_events_by_automation ON automation_events(automation_id, id);
-- The latest posts of the account, as the runner last read them: what the picker in the app offers.
CREATE TABLE IF NOT EXISTS automation_media (
    media_id TEXT PRIMARY KEY,
    caption TEXT,
    media_type TEXT,
    product_type TEXT,
    posted_at TEXT,
    permalink TEXT,
    comments_count INTEGER,
    seen_at TEXT NOT NULL
);
-- Small key/value state of the engine: global pause, hourly cap, last run, alerts.
CREATE TABLE IF NOT EXISTS automation_state (
    k TEXT PRIMARY KEY,
    v TEXT NOT NULL
);
'''
