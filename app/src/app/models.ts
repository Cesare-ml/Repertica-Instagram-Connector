/** What the engine's bridge (src/repertica_instagram/gui_bridge.py) sends. Keep in step with it. */

export type PostState =
  | 'to_approve' | 'blocked' | 'approved' | 'scheduled' | 'reschedule_needed'
  | 'running' | 'missed' | 'failed' | 'needs_review' | 'published';

export interface JobBrief {
  id: string;
  status: string;
  publish_at: string;
  attempts: number;
  media_id: string | null;
  last_error: string | null;
}

export interface When {
  date: string | null;      // YYYY-MM-DD in the calendar's time zone
  time: string | null;      // HH:MM
  weekday: number | null;   // 0 = Monday
}

/** One post in a list: a calendar entry, or a draft outside the calendar (``key`` is null). */
export type PostKind = 'photo' | 'carousel' | 'reel' | 'story';

export interface PlanItem {
  key: string | null;
  kind?: PostKind;
  draft_id: string;
  planned_at: string | null;
  state: PostState;
  blockers: string[];
  slides: number;
  job: JobBrief | null;
  last_error: string | null;
  edited: boolean;
  past: boolean;
  title: string;
  excerpt: string;
  has_notes: boolean;
  when: When;
  thumb: string | null;
  created_at?: string;
}

export interface PlanData {
  entries: PlanItem[];
  loose: PlanItem[];
  counts: Record<string, number>;
  timezone: string;
}

export interface CaptionStats {
  length: number;
  hashtags: number;
  mentions: number;
  placeholders: string[];
  limits: { length: number; hashtags: number; mentions: number };
}

export interface JobRow extends JobBrief {
  publish_at_local: string | null;
}

export interface PostDetail {
  can_delete?: boolean;
  kind?: PostKind;
  video?: string | null;
  seconds?: number | null;
  draft_id: string;
  key: string | null;
  folder: string | null;
  state: PostState;
  blockers: string[];
  planned_at: string | null;
  when: When;
  past: boolean;
  title: string;
  tags: Record<string, string>;
  caption: string;
  caption_original: string | null;
  edited: boolean;
  edited_at: string | null;
  stats: CaptionStats;
  notes: string;
  slides: string[];
  preview: string | null;
  slide_texts: Array<Record<string, unknown>>;
  user_tags?: Array<{slide: number; username: string; x: number; y: number}>;
  jobs: JobRow[];
  queued: boolean;
  published_at: string | null;
  media_id: string | null;
  approved_at: string | null;
  last_error: string | null;
  digest: string | null;
  fixed_date: boolean;
  can_edit: boolean;
  can_move: boolean;
  can_set_date: boolean;
  can_approve: boolean;
  can_publish_now: boolean;
}

export interface Check {
  id: string;
  status: 'ok' | 'warn' | 'fail';
  detail: string;
  action: string | null;
}

export interface Brief {
  key: string | null;
  planned_at: string | null;
  state: PostState;
  title: string;
}

export interface OverviewData {
  at: string;
  local_time: string;
  timezone: string;
  ready: boolean;
  checks: Check[];
  calendar: Record<string, number>;
  in_calendar: number;
  next_posts: Brief[];
  scheduled_total: number;
  last_published: Brief[];
  needs_attention: Brief[];
}

export interface QueueJob {
  id: string;
  draft_id: string;
  key: string | null;
  publish_at: string;
  publish_at_local: string | null;
  status: string;
  attempts: number;
  media_id: string | null;
  last_error: string | null;
  title: string;
  thumb: string | null;
  state: PostState | null;
}

export interface QueueData {
  counts: Record<string, number>;
  jobs: QueueJob[];
  misaligned: string[];
  approved_not_queued: string[];
}

export interface Snapshot {
  plan: PlanData;
  overview: OverviewData;
  queue: QueueData;
}

export interface Accounts {
  current: string;
  accounts: { id: string; username: string | null }[];
}

export interface Hello {
  protocol: number;
  version: string;
  data_dir: string;
  timezone: string;
  account: string | null;
  instagram_ready: boolean;
  hosting_ready: boolean;
  calendar_dir: string | null;
  cloud?: boolean;
  account_id?: string;
}

export interface QueueOutcome {
  requeued: string[];
  problems: Array<{ key: string; reason: string }>;
}

export interface MoveResult {
  moved: Array<{ key: string; planned_at: string | null }>;
  queue: QueueOutcome;
}

export interface ImportResult {
  summary: {
    total: number;
    counts: Record<string, number>;
    first_planned_at: string | null;
    last_planned_at: string | null;
    notable: Array<{ key: string; status: string; issues: string[] }>;
    notable_total: number;
  };
  queue: QueueOutcome;
}

export interface EngineStatus {
  running: boolean;
  project_dir: string | null;
  python: string | null;
  problem: string | null;
  log: string[];
}

// --- comment automations (src/repertica_instagram/gui_automations.py) -------------------------

export type AutomationStatus = 'draft' | 'scheduled' | 'active' | 'paused' | 'ended';
export type MatchMode = 'ANY_TERM' | 'ALL_TERMS' | 'EXACT_COMMENT' | 'CONTAINS_TEXT';
export type DedupeMode = 'ONCE_PER_USER' | 'ONCE_PER_COMMENT';
export type EventState = 'queued' | 'sending' | 'done' | 'failed' | 'uncertain' | 'skipped';
export type StepState = 'none' | 'pending' | 'sending' | 'sent' | 'failed' | 'uncertain' | 'skipped';

export interface AutomationCounts {
  queued: number;
  done: number;
  failed: number;
  uncertain: number;
  skipped: number;
  dm_sent: number;
  reply_sent: number;
  last_dm_at: string | null;
}

/** What the owner writes. Dates are local ("YYYY-MM-DDTHH:MM", empty = no limit); lists are one entry per line. */
export interface AutomationForm {
  name: string;
  media_id: string;
  media_label: string;
  media_permalink: string;
  match_mode: MatchMode;
  keywords: string[];
  dm_text: string;
  destination_url: string;
  destination_title: string;
  reply_enabled: boolean;
  reply_variants: string[];
  dedupe_mode: DedupeMode;
  starts_at: string;
  ends_at: string;
  include_existing: boolean;
}

export interface AutomationItem {
  id: string;
  name: string;
  media_id: string;
  media_label: string;
  media_permalink: string;
  match_mode: MatchMode;
  keywords: string[];
  dm_text: string;
  destination_url: string;
  destination_title: string;
  reply_enabled: boolean;
  reply_variants: string[];
  dedupe_mode: DedupeMode;
  starts_local: string;
  ends_local: string;
  include_existing: boolean;
  status: AutomationStatus;
  /** Of the content: the activation is bound to the one the owner looked at. */
  digest: string;
  /** What the owner types to start it ("ATTIVO 3FA9C1"). */
  phrase: string;
  activated_at: string | null;
  last_polled_at: string | null;
  last_poll_error: string | null;
  created_at: string;
  counts: AutomationCounts;
  problems: string[];
  warnings: string[];
  can_activate: boolean;
  can_pause: boolean;
  can_resume: boolean;
  can_delete: boolean;
}

export interface AutomationEvent {
  id: number;
  comment_id: string;
  username: string | null;
  comment_text: string | null;
  comment_at: string | null;
  keyword: string | null;
  state: EventState;
  reason: string | null;
  reason_text: string | null;
  detail: string | null;
  dm_state: StepState;
  dm_text: string | null;
  dm_at: string | null;
  reply_state: StepState;
  reply_text: string | null;
  reply_at: string | null;
  attempts: number;
  next_attempt_at: string | null;
  created_at: string;
  can_retry: boolean;
  can_dismiss: boolean;
}

export interface AutomationRunSummary {
  at?: string;
  polled?: number;
  new?: number;
  sent?: number;
  replied?: number;
  failed?: number;
  uncertain?: number;
  skipped?: number;
  stopped?: string | null;
  error?: string;
}

export interface AutomationAlert {
  reason?: string;
  until: string;
  message: string;
}

/** The engine's side of all the automations: the switches, the cap, what is blocking it. */
export interface AutomationEngine {
  heartbeat_at: string | null;
  paused: boolean;
  max_per_hour: number;
  sent_last_hour: number;
  last_run: AutomationRunSummary | null;
  blocked: AutomationAlert | null;
  throttled: AutomationAlert | null;
  meta_ready: boolean;
  catalog_at: string | null;
  catalog_error: string | null;
  catalog_requested: boolean;
}

export interface MediaOption {
  media_id: string;
  label: string;
  posted_at: string | null;
  permalink: string;
  kind: 'post' | 'reel';
  comments: number | null;
  source: 'instagram' | 'repertica' | 'both';
}

export interface Choice<T extends string = string> {
  value: T;
  label: string;
}

export interface AutomationsScreen {
  items: AutomationItem[];
  engine: AutomationEngine;
  media: MediaOption[];
  account: string | null;
  timezone: string;
  modes: Array<Choice<MatchMode>>;
  dedupe_modes: Array<Choice<DedupeMode>>;
  placeholders: { dm: string[]; reply: string[] };
  limits: { name: number; keyword: number; keywords: number; dm_bytes: number; reply_chars: number; variants: number; echo: number; max_per_hour: number };
}

export interface AutomationDetail {
  item: AutomationItem;
  events: AutomationEvent[];
}

export interface AutomationSaved {
  item: AutomationItem;
  warnings: string[];
  deactivated: boolean;
}

export interface AutomationSimulation {
  problems: string[];
  warnings: string[];
  comment: string;
  username: string;
  match: { matched: boolean; keyword: string | null; matched_keywords: string[]; missing_keywords: string[]; normalized: string };
  dm: { text: string; bytes: number } | { problem: string } | null;
  replies: Array<string | null>;
}

// --- results (src/repertica_instagram/gui_results.py) --------------------------------------

/** How old a post must be to be compared: 'auto', or an age in hours at which the engine takes a reading. */
export type MilestoneChoice = 'auto' | 24 | 72 | 168 | 336 | 720;

export interface ResultHead {
  draft_id: string;
  key: string | null;
  title: string;
  published_at: string;      // local time with its offset
  when: When;
  thumb: string | null;
}

export interface ResultPost extends ResultHead {
  age_hours: number;
  late: boolean;
  reach: number | null;
  basis: 'reach' | 'views' | null;
  metrics: Record<string, number>;
  viral_index: number | null;
  format: string | null;
  slot: string | null;
}

/** A published post with no numbers at the compared age yet. */
export interface ResultWaiting extends ResultHead {
  first_at: string;
  compare_at: string;
  has_numbers: boolean;
  no_data: boolean;
}

export interface ResultGroup {
  dimension: string;
  value: string;
  n: number;
  confidence: 'solida' | 'indicativa' | 'aneddotica';
  median_viral_index: number;
  median_vs_format?: number | null;
  median_reach: number | null;
}

export interface ResultSignal {
  type: 'double_down' | 'test_again' | 'retire_candidate';
  dimension: string;
  value: string;
  n: number;
  median_viral_index: number;
  like_for_like: boolean;
}

export interface ResultsData {
  milestone_hours: number;
  requested: MilestoneChoice;
  provisional: boolean;
  published: number;
  posts: ResultPost[];
  waiting: ResultWaiting[];
  waiting_total: number;
  no_data_total: number;
  medians: { median_reach: number | null; median_score: number | null };
  groups: Record<string, ResultGroup[]>;
  signals: ResultSignal[];
  followers: Array<{ at: string; followers: number }>;
  sync: { at: string; ok: boolean; error: string | null } | null;
  instagram_ready: boolean;
}
