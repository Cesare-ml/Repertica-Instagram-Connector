"""SQLite state and strong approval binding: no auto-post without manual CLI approval."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager

from .media import file_digest, is_video, kind_of
from .automation_schema import SCHEMA as AUTOMATION_SCHEMA


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, base: Path):
        self.base = base
        self.base.mkdir(parents=True, exist_ok=True)
        self.drafts_dir = self.base / 'drafts'
        self.drafts_dir.mkdir(exist_ok=True)
        self.db = self.base / 'repertica.db'
        with self.connect() as con:
            con.executescript('''
                CREATE TABLE IF NOT EXISTS drafts (
                    id TEXT PRIMARY KEY,
                    manifest_path TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    approved_digest TEXT,
                    approved_at TEXT,
                    publish_state TEXT NOT NULL DEFAULT 'draft',
                    media_id TEXT,
                    published_at TEXT,
                    last_error TEXT
                );
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    draft_id TEXT NOT NULL,
                    publish_at TEXT NOT NULL,
                    public_urls TEXT,
                    status TEXT NOT NULL DEFAULT 'scheduled',
                    created_at TEXT NOT NULL,
                    claimed_at TEXT,
                    finished_at TEXT,
                    last_error TEXT,
                    media_id TEXT,
                    FOREIGN KEY(draft_id) REFERENCES drafts(id)
                );
                CREATE UNIQUE INDEX IF NOT EXISTS one_active_job_per_draft
                  ON jobs(draft_id) WHERE status IN ('scheduled','running');
                -- Editorial calendar: which draft is planned for which instant (v0.2.0).
                CREATE TABLE IF NOT EXISTS calendar_plan (
                    entry_key TEXT PRIMARY KEY,
                    folder TEXT NOT NULL,
                    draft_id TEXT NOT NULL,
                    planned_at TEXT,
                    source_digest TEXT NOT NULL,
                    imported_at TEXT NOT NULL,
                    FOREIGN KEY(draft_id) REFERENCES drafts(id)
                );
                -- Format/pillar/hook labels used to compare posts. Kept OUT of the manifest so that
                -- labelling a post never revokes its approval (v0.3.0).
                CREATE TABLE IF NOT EXISTS post_tags (
                    draft_id TEXT NOT NULL,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'manual',
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(draft_id, key),
                    FOREIGN KEY(draft_id) REFERENCES drafts(id)
                );
                -- Point-in-time readings of Instagram insights for published posts (v0.3.0).
                CREATE TABLE IF NOT EXISTS insight_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    draft_id TEXT NOT NULL,
                    media_id TEXT NOT NULL,
                    taken_at TEXT NOT NULL,
                    milestone INTEGER NOT NULL,
                    age_hours REAL NOT NULL,
                    metrics TEXT NOT NULL,
                    unavailable TEXT NOT NULL,
                    fields TEXT NOT NULL,
                    error TEXT,
                    FOREIGN KEY(draft_id) REFERENCES drafts(id)
                );
                CREATE INDEX IF NOT EXISTS snapshots_by_draft ON insight_snapshots(draft_id, taken_at);
                CREATE TABLE IF NOT EXISTS account_snapshots (
                    taken_at TEXT PRIMARY KEY,
                    followers INTEGER,
                    media_count INTEGER
                );
            ''')
            con.executescript(AUTOMATION_SCHEMA)        # comment automations (v0.6.0): new tables only
            # Additive migration for databases created by v0.1.x.
            columns = {row['name'] for row in con.execute('PRAGMA table_info(jobs)')}
            if 'attempts' not in columns:
                con.execute('ALTER TABLE jobs ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0')
            if 'not_before' not in columns:
                con.execute('ALTER TABLE jobs ADD COLUMN not_before TEXT')

    @contextmanager
    def connect(self):
        con = sqlite3.connect(str(self.db), timeout=12)
        con.row_factory = sqlite3.Row
        try:
            with con:
                yield con
        finally:
            con.close()

    def create(self, manifest: dict, draft_id: str):
        path = self.drafts_dir / draft_id / 'manifest.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        with self.connect() as con:
            con.execute('INSERT INTO drafts(id,manifest_path,created_at) VALUES(?,?,?)', (draft_id, str(path), utc_now()))
        return path

    def record(self, draft_id: str) -> dict:
        with self.connect() as con:
            row = con.execute('SELECT * FROM drafts WHERE id=?', (draft_id,)).fetchone()
        if not row:
            raise ValueError(f'Bozza {draft_id} non trovata')
        return dict(row)

    def get(self, draft_id: str) -> dict:
        row = self.record(draft_id)
        manifest = json.loads(Path(row['manifest_path']).read_text(encoding='utf-8'))
        return {'record': row, 'manifest': manifest}

    DRAFT_COLUMNS = 'id,created_at,approved_at,publish_state,media_id,last_error'

    def list_drafts(self, limit=30, state=None):
        """Newest first. ``state``: one publish state or a list of them."""
        states = [state] if isinstance(state, str) else list(state or [])
        where = f' WHERE publish_state IN ({",".join("?" * len(states))})' if states else ''
        with self.connect() as con:
            return [dict(x) for x in con.execute(
                f'SELECT {self.DRAFT_COLUMNS} FROM drafts{where} ORDER BY created_at DESC LIMIT ?', (*states, int(limit))).fetchall()]

    def drafts_in_states(self, states) -> list[dict]:
        """Every draft in these states, however many drafts exist (no hidden cap)."""
        states = list(states)
        with self.connect() as con:
            return [dict(x) for x in con.execute(
                f'SELECT {self.DRAFT_COLUMNS} FROM drafts WHERE publish_state IN ({",".join("?" * len(states))}) '
                'ORDER BY created_at', states).fetchall()]

    def draft_counts(self) -> dict[str, int]:
        with self.connect() as con:
            return {row['publish_state']: row['n'] for row in con.execute(
                'SELECT publish_state,COUNT(*) AS n FROM drafts GROUP BY publish_state').fetchall()}

    def loose_drafts(self) -> list[dict]:
        """Drafts outside the calendar (an agent created them from the MCP, or they were imported one by one).

        Re-imported calendar posts leave a 'superseded' draft behind: those are history, not drafts.
        """
        with self.connect() as con:
            return [dict(x) for x in con.execute(
                f"SELECT {self.DRAFT_COLUMNS} FROM drafts WHERE publish_state NOT IN ('superseded','deleted') "
                'AND id NOT IN (SELECT draft_id FROM calendar_plan) ORDER BY created_at DESC').fetchall()]

    def content_digest(self, draft_id: str) -> str:
        """Covers the manifest AND every file of the post; modifying anything revokes approval."""
        data = self.get(draft_id)
        manifest = data['manifest']
        h = hashlib.sha256(json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode('utf-8'))
        images = manifest.get('images', [])
        kind = kind_of(manifest)
        # A reel always has a video, a story may; both show a single picture in the app.
        moving = kind == 'reel' or (kind == 'story' and bool(manifest.get('video')))
        if not 1 <= len(images) <= 20 or (kind in ('reel', 'story') and len(images) != 1):
            raise ValueError('Un post deve avere da 1 a 20 immagini')
        draft_dir = (self.drafts_dir / draft_id).resolve()
        # Approval covers both the source slides and the visual contact sheet.
        # Do not let an agent replace the preview after the user reviewed it.
        files = [*images, manifest.get('preview', '')]
        for image in files:
            path = Path(image).resolve()
            if draft_dir not in path.parents or path.suffix.lower() not in ('.jpg', '.jpeg'):
                raise ValueError('Immagine bozza o anteprima esterna/non JPEG')
            with path.open('rb') as file:
                for block in iter(lambda: file.read(65536), b''):
                    h.update(block)
        if moving:
            video = Path(manifest.get('video') or '').resolve()
            if draft_dir not in video.parents or not is_video(video.name):
                raise ValueError('Il video della bozza è esterno o non è un MP4/MOV')
            h.update(file_digest(video))
        return h.hexdigest()

    def approve(self, draft_id: str, expected_digest: str | None = None):
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute('SELECT publish_state FROM drafts WHERE id=?', (draft_id,)).fetchone()
            if not row or row['publish_state'] != 'draft':
                raise ValueError('Bozza non approvabile; verifica lo stato')
            digest = self.content_digest(draft_id)
            if expected_digest is not None and digest != expected_digest:
                raise ValueError('Il post è cambiato mentre lo guardavi: riaprilo e controllalo di nuovo prima di approvare')
            con.execute('UPDATE drafts SET approved_digest=?, approved_at=? WHERE id=?', (digest, utc_now(), draft_id))
        return digest

    def bind_public_urls(self, draft_id: str, urls: list[str]):
        """Set hosted image URLs BEFORE manual approval; changing the list voids approval.

        The manifest is covered by the same SHA256 digest as the slide JPEGs.
        Never allow an agent to substitute published URLs after review.
        """
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            record = con.execute('SELECT manifest_path,publish_state FROM drafts WHERE id=?', (draft_id,)).fetchone()
            if record is None or record['publish_state'] != 'draft':
                raise ValueError('Bozza non modificabile dopo pubblicazione o in stato incerto')
            pending = con.execute("SELECT 1 FROM jobs WHERE draft_id=? AND status IN ('scheduled','running')", (draft_id,)).fetchone()
            if pending:
                raise ValueError('Prima annulla la programmazione attiva')
            path = Path(record['manifest_path'])
            manifest = json.loads(path.read_text(encoding='utf-8'))
            manifest['public_urls'] = urls
            # If a process crashes before SQLite update, the approval digest
            # still differs from the changed manifest and publication is blocked.
            path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
            con.execute('UPDATE drafts SET approved_digest=NULL, approved_at=NULL WHERE id=?', (draft_id,))

    def set_caption(self, draft_id: str, caption: str, edited_at: str) -> bool:
        """Replace the caption of a draft nobody has published. Returns False when it is already that text.

        The manifest is covered by the approval digest, so a changed caption always withdraws the approval:
        the owner must look at the post again. The first text is kept (``caption_original``) and the draft is
        marked as edited by hand, so a later re-import of the calendar never silently overwrites the edit.
        """
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            record = con.execute('SELECT manifest_path,publish_state FROM drafts WHERE id=?', (draft_id,)).fetchone()
            if record is None:
                raise ValueError(f'Bozza {draft_id} non trovata')
            if record['publish_state'] != 'draft':
                raise ValueError('Bozza non modificabile dopo pubblicazione o in stato incerto')
            if con.execute("SELECT 1 FROM jobs WHERE draft_id=? AND status IN ('scheduled','running')", (draft_id,)).fetchone():
                raise ValueError('Prima annulla la programmazione attiva')
            path = Path(record['manifest_path'])
            manifest = json.loads(path.read_text(encoding='utf-8'))
            current = manifest.get('caption', '')
            if current == caption:
                return False
            original = manifest.get('caption_original', current)
            manifest['caption'] = caption
            if caption == original:           # back to the very first text: the draft is pristine again
                manifest.pop('caption_original', None)
                manifest.pop('caption_edited_at', None)
            else:
                manifest['caption_original'] = original
                manifest['caption_edited_at'] = edited_at
            # Same order as bind_public_urls: if the process dies before the SQLite update, the stale approval
            # digest no longer matches the changed manifest and publication stays blocked.
            path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
            con.execute('UPDATE drafts SET approved_digest=NULL, approved_at=NULL WHERE id=?', (draft_id,))
        return True

    def ensure_approved(self, draft_id: str):
        record = self.record(draft_id)
        if not record['approved_digest'] or record['approved_digest'] != self.content_digest(draft_id):
            raise ValueError('Bozza non approvata o modificata dopo approvazione. Usa il comando locale approve.')
        return record

    def _ensure_approved_locked(self, con, draft_id: str):
        """Check approved digest while holding a SQLite write lock.

        Prevents a second agent changing hosted image URLs between validation
        and claiming the publication/scheduling operation.
        """
        row = con.execute('SELECT approved_digest,publish_state FROM drafts WHERE id=?', (draft_id,)).fetchone()
        if row is None:
            raise ValueError(f'Bozza {draft_id} non trovata')
        if not row['approved_digest'] or row['approved_digest'] != self.content_digest(draft_id):
            raise ValueError('Bozza non approvata o modificata dopo approvazione. Usa il comando locale approve.')
        return row

    def claim_publish(self, draft_id: str) -> None:
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            row = self._ensure_approved_locked(con, draft_id)
            if row['publish_state'] != 'draft':
                raise ValueError(f'Pubblicazione non ripetibile, stato: {row["publish_state"]}')
            con.execute("UPDATE drafts SET publish_state='publishing' WHERE id=?", (draft_id,))

    def finish_publish(self, draft_id: str, media_id: str):
        with self.connect() as con:
            con.execute("UPDATE drafts SET publish_state='published',media_id=?,published_at=?,last_error=NULL WHERE id=?", (media_id, utc_now(), draft_id))
            # A manual publication cancels any future duplicate schedule for this draft.
            con.execute("UPDATE jobs SET status='cancelled' WHERE draft_id=? AND status='scheduled'", (draft_id,))

    def fail_publish(self, draft_id: str, message: str):
        with self.connect() as con:
            con.execute("UPDATE drafts SET publish_state='needs_review',last_error=? WHERE id=?", (message[:1000], draft_id))

    def schedule(self, draft_id: str, when: str, urls: list[str] | None = None, avoid_collision: bool = False):
        job_id = uuid.uuid4().hex[:12]
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            row = self._ensure_approved_locked(con, draft_id)
            if row['publish_state'] != 'draft':
                raise ValueError('Bozza non programmabile nello stato corrente')
            existing=con.execute("SELECT id FROM jobs WHERE draft_id=? AND status IN ('scheduled','running')", (draft_id,)).fetchone()
            if existing: raise ValueError(f'Bozza già programmata nel job {existing["id"]}')
            if avoid_collision:
                collision = con.execute("SELECT id FROM jobs WHERE status IN ('scheduled','running') AND julianday(publish_at)=julianday(?)", (when,)).fetchone()
                if collision:
                    raise ValueError('Questo orario è già occupato da un altro post: scegli un orario diverso')
            con.execute('INSERT INTO jobs(id,draft_id,publish_at,public_urls,created_at) VALUES(?,?,?,?,?)',
                        (job_id, draft_id, when, json.dumps(urls) if urls else None, utc_now()))
        return job_id

    def schedule_next(self, entry_key: str, tz, now: datetime, urls: list[str] | None = None):
        """Reserve the next calendar slot and insert its job under the same SQLite write lock."""
        from .queueing import next_slot
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute('SELECT draft_id FROM calendar_plan WHERE entry_key=?', (entry_key,)).fetchone()
            if not row:
                raise ValueError('Post non trovato nel calendario')
            draft_id = row['draft_id']
            approved = self._ensure_approved_locked(con, draft_id)
            if approved['publish_state'] != 'draft':
                raise ValueError('Post non disponibile per la coda')
            if con.execute("SELECT 1 FROM jobs WHERE draft_id=? AND status IN ('scheduled','running')", (draft_id,)).fetchone():
                raise ValueError('Questo post è già in coda')
            plans = [dict(x) for x in con.execute('SELECT planned_at FROM calendar_plan')]
            active = [dict(x) for x in con.execute("""
                SELECT j.publish_at,
                  (SELECT value FROM post_tags WHERE draft_id=j.draft_id AND key='title') AS title,
                  (SELECT value FROM post_tags WHERE draft_id=j.draft_id AND key='fixed_date') AS fixed_date
                FROM jobs j WHERE j.status IN ('scheduled','running')
            """)]
            when = next_slot(plans, active, tz, now)
            if when is None:
                raise ValueError('Non ci sono altri orari liberi nel calendario: aggiungi una data')
            job_id = uuid.uuid4().hex[:12]
            con.execute('UPDATE calendar_plan SET planned_at=? WHERE entry_key=?', (when.isoformat(), entry_key))
            con.execute('INSERT INTO jobs(id,draft_id,publish_at,public_urls,created_at) VALUES(?,?,?,?,?)',
                        (job_id, draft_id, when.isoformat(), json.dumps(urls) if urls else None, utc_now()))
        return {'job_id': job_id, 'publish_at': when.isoformat()}

    def list_jobs(self, limit=500, status=None):
        """Jobs still to run first (soonest first), then the history (latest first).

        ``status``: one job status or a list of them. The cap is generous on purpose: a
        three-posts-a-day calendar queues hundreds of jobs and the next ones must never be cut off.
        """
        states = [status] if isinstance(status, str) else list(status or [])
        where = f' WHERE status IN ({",".join("?" * len(states))})' if states else ''
        active = "status IN ('scheduled','running')"
        with self.connect() as con:
            return [dict(x) for x in con.execute(
                f'SELECT * FROM jobs{where} ORDER BY CASE WHEN {active} THEN 0 ELSE 1 END, '
                f'CASE WHEN {active} THEN publish_at END ASC, publish_at DESC LIMIT ?', (*states, int(limit))).fetchall()]

    def job_counts(self) -> dict[str, int]:
        with self.connect() as con:
            return {row['status']: row['n'] for row in con.execute('SELECT status,COUNT(*) AS n FROM jobs GROUP BY status').fetchall()}

    def scheduled_before(self, cutoff_iso: str) -> bool:
        """Is any job waiting (or running) that is due at or before this instant?"""
        with self.connect() as con:
            return con.execute("SELECT 1 FROM jobs WHERE status IN ('scheduled','running') AND publish_at<=? LIMIT 1",
                               (cutoff_iso,)).fetchone() is not None

    def job(self, job_id: str) -> dict | None:
        with self.connect() as con:
            row = con.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        return dict(row) if row else None

    def published_elsewhere(self, job_id: str, draft_id: str, media_id: str, published_at: str):
        """The cloud published this post: record it here as it happened, in one step."""
        with self.connect() as con:
            con.execute("UPDATE jobs SET status='published',finished_at=?,media_id=?,last_error=NULL WHERE id=?",
                        (published_at, media_id, job_id))
            con.execute("UPDATE drafts SET publish_state='published',media_id=?,published_at=?,last_error=NULL WHERE id=?",
                        (media_id, published_at, draft_id))
            con.execute("UPDATE jobs SET status='cancelled' WHERE draft_id=? AND status='scheduled'", (draft_id,))

    def cancel_job(self, job_id: str):
        with self.connect() as con:
            cur = con.execute("UPDATE jobs SET status='cancelled' WHERE id=? AND status='scheduled'", (job_id,))
            if cur.rowcount != 1:
                raise ValueError('Programmazione non trovata o già in esecuzione')

    def claim_due(self, now: str | None = None):
        """Atomic claim; do not silently retry uncertain Meta POST requests."""
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            now = now or utc_now()
            row = con.execute("SELECT * FROM jobs WHERE status='scheduled' AND publish_at<=? "
                              "AND (not_before IS NULL OR not_before<=?) ORDER BY publish_at LIMIT 1", (now, now)).fetchone()
            if row is None:
                return None
            con.execute("UPDATE jobs SET status='running',claimed_at=? WHERE id=?", (now, row['id']))
            return dict(row)

    def finish_job(self, job_id: str, media_id: str):
        with self.connect() as con:
            con.execute("UPDATE jobs SET status='published',finished_at=?,media_id=? WHERE id=?", (utc_now(), media_id, job_id))

    def fail_job(self, job_id: str, message: str):
        """Uncertain outcome: the post may be live. A human must check the profile."""
        with self.connect() as con:
            con.execute("UPDATE jobs SET status='needs_review',finished_at=?,last_error=? WHERE id=?", (utc_now(), message[:1000], job_id))

    def end_job(self, job_id: str, status: str, message: str):
        """Terminal state for a job that certainly published nothing ('missed', 'failed')."""
        if status not in ('missed', 'failed'):
            raise ValueError('Stato job non valido')
        with self.connect() as con:
            con.execute("UPDATE jobs SET status=?,finished_at=?,last_error=? WHERE id=?", (status, utc_now(), message[:1000], job_id))

    def requeue_job(self, job_id: str, attempts: int, not_before: str, message: str):
        """Give a job that certainly published nothing another go after a short pause."""
        with self.connect() as con:
            con.execute("UPDATE jobs SET status='scheduled',attempts=?,not_before=?,last_error=?,claimed_at=NULL WHERE id=?",
                        (attempts, not_before, message[:1000], job_id))

    def active_job(self, draft_id: str):
        with self.connect() as con:
            row = con.execute("SELECT * FROM jobs WHERE draft_id=? AND status IN ('scheduled','running')", (draft_id,)).fetchone()
        return dict(row) if row else None

    def latest_job(self, draft_id: str):
        with self.connect() as con:
            row = con.execute("SELECT * FROM jobs WHERE draft_id=? ORDER BY created_at DESC LIMIT 1", (draft_id,)).fetchone()
        return dict(row) if row else None

    def jobs_of(self, draft_id: str, limit: int = 20) -> list[dict]:
        """The history of one draft's queue entries, newest first."""
        with self.connect() as con:
            return [dict(x) for x in con.execute(
                'SELECT * FROM jobs WHERE draft_id=? ORDER BY created_at DESC LIMIT ?', (draft_id, int(limit))).fetchall()]

    def recover_stale(self, older_than_iso: str) -> list[str]:
        """A job stuck in 'running' means the process died mid-publication (crash, power cut).

        The outcome is unknown, so it becomes needs_review: never retried automatically.
        """
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            rows = con.execute("SELECT id,draft_id FROM jobs WHERE status='running' AND claimed_at<?", (older_than_iso,)).fetchall()
            for row in rows:
                con.execute("UPDATE jobs SET status='needs_review',finished_at=?,last_error=? WHERE id=?",
                            (utc_now(), 'Interrotto durante la pubblicazione: controlla il profilo prima di qualsiasi nuovo tentativo', row['id']))
                con.execute("UPDATE drafts SET publish_state='needs_review',last_error=? WHERE id=? AND publish_state='publishing'",
                            ('Interrotto durante la pubblicazione: controlla il profilo', row['draft_id']))
            return [row['id'] for row in rows]

    def release_publish(self, draft_id: str, message: str):
        """Undo claim_publish after a failure that provably sent nothing to Instagram."""
        with self.connect() as con:
            con.execute("UPDATE drafts SET publish_state='draft',last_error=? WHERE id=? AND publish_state='publishing'",
                        (message[:1000], draft_id))

    def resolve_uncertain(self, draft_id: str, published: bool, media_id: str | None = None):
        """Human decision after checking the real profile on a needs_review draft."""
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute('SELECT publish_state FROM drafts WHERE id=?', (draft_id,)).fetchone()
            if row is None:
                raise ValueError(f'Bozza {draft_id} non trovata')
            if row['publish_state'] not in ('needs_review', 'publishing'):
                raise ValueError('Solo le bozze in stato needs_review o publishing richiedono una verifica')
            if published:
                con.execute("UPDATE drafts SET publish_state='published',media_id=?,published_at=?,last_error=NULL WHERE id=?",
                            (media_id or 'verificato-manualmente', utc_now(), draft_id))
            else:
                # Back to a plain draft, and the approval is revoked: it needs a new human look.
                con.execute("UPDATE drafts SET publish_state='draft',approved_digest=NULL,approved_at=NULL,"
                            "last_error='Verificato dal proprietario: non pubblicato' WHERE id=?", (draft_id,))
            con.execute("UPDATE jobs SET status='cancelled' WHERE draft_id=? AND status IN ('scheduled','running','needs_review')", (draft_id,))

    def supersede(self, draft_id: str):
        """Retire a never-published draft replaced by a re-imported version."""
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute('SELECT publish_state FROM drafts WHERE id=?', (draft_id,)).fetchone()
            if row is None or row['publish_state'] != 'draft':
                raise ValueError('Solo una bozza non pubblicata può essere sostituita')
            if con.execute("SELECT 1 FROM jobs WHERE draft_id=? AND status='running'", (draft_id,)).fetchone():
                raise ValueError('Pubblicazione in corso: riprova più tardi')
            con.execute("UPDATE jobs SET status='cancelled' WHERE draft_id=? AND status='scheduled'", (draft_id,))
            con.execute("UPDATE drafts SET publish_state='superseded',approved_digest=NULL,approved_at=NULL WHERE id=?", (draft_id,))

    def delete_draft(self, draft_id: str):
        """The owner threw away a post that never went out: it disappears from every list.

        The row and the files stay (nothing is destroyed on disk), and its calendar entry too, so that reading the
        same calendar folder again does not bring the post back.
        """
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            row = con.execute('SELECT publish_state FROM drafts WHERE id=?', (draft_id,)).fetchone()
            if row is None:
                raise ValueError(f'Bozza {draft_id} non trovata')
            if row['publish_state'] != 'draft':
                raise ValueError('Si possono eliminare solo i post che non sono ancora usciti')
            if con.execute("SELECT 1 FROM jobs WHERE draft_id=? AND status IN ('scheduled','running')", (draft_id,)).fetchone():
                raise ValueError('Prima annulla l\'invio')
            con.execute("UPDATE drafts SET publish_state='deleted',approved_digest=NULL,approved_at=NULL WHERE id=?", (draft_id,))

    # --- labels and performance ---------------------------------------------------
    def tags_get(self, draft_id: str) -> dict[str, str]:
        with self.connect() as con:
            rows = con.execute('SELECT key,value FROM post_tags WHERE draft_id=? ORDER BY key', (draft_id,)).fetchall()
        return {row['key']: row['value'] for row in rows}

    def tags_for(self, keys: tuple[str, ...]) -> dict[str, dict[str, str]]:
        """{draft_id: {key: value}} for the given label names, in one query (for whole-calendar views)."""
        marks = ','.join('?' for _ in keys)
        with self.connect() as con:
            rows = con.execute(f'SELECT draft_id,key,value FROM post_tags WHERE key IN ({marks})', tuple(keys)).fetchall()
        out: dict[str, dict[str, str]] = {}
        for row in rows:
            out.setdefault(row['draft_id'], {})[row['key']] = row['value']
        return out

    def tags_sources(self, draft_id: str) -> dict[str, str]:
        with self.connect() as con:
            rows = con.execute('SELECT key,source FROM post_tags WHERE draft_id=?', (draft_id,)).fetchall()
        return {row['key']: row['source'] for row in rows}

    def tags_set(self, draft_id: str, tags: dict, source: str = 'manual', keep_manual: bool = False):
        """Set (or, with an empty value, remove) labels. ``keep_manual`` lets an import fill
        gaps without overwriting what a person or an agent chose."""
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            if con.execute('SELECT 1 FROM drafts WHERE id=?', (draft_id,)).fetchone() is None:
                raise ValueError(f'Bozza {draft_id} non trovata')
            for key, value in tags.items():
                current = con.execute('SELECT source FROM post_tags WHERE draft_id=? AND key=?', (draft_id, key)).fetchone()
                if keep_manual and current and current['source'] == 'manual':
                    continue
                if value in (None, ''):
                    con.execute('DELETE FROM post_tags WHERE draft_id=? AND key=?', (draft_id, key))
                else:
                    con.execute('''INSERT INTO post_tags(draft_id,key,value,source,updated_at) VALUES(?,?,?,?,?)
                                   ON CONFLICT(draft_id,key) DO UPDATE SET value=excluded.value,source=excluded.source,
                                   updated_at=excluded.updated_at''', (draft_id, key, str(value), source, utc_now()))

    def tags_copy(self, old_id: str, new_id: str):
        with self.connect() as con:
            con.execute('''INSERT OR IGNORE INTO post_tags(draft_id,key,value,source,updated_at)
                           SELECT ?,key,value,source,updated_at FROM post_tags WHERE draft_id=?''', (new_id, old_id))

    def published_posts(self) -> list[dict]:
        """Published drafts whose Instagram media id is known (a number)."""
        with self.connect() as con:
            rows = con.execute("SELECT id,media_id,published_at FROM drafts WHERE publish_state='published' "
                               "AND media_id GLOB '[0-9]*' ORDER BY published_at").fetchall()
        return [dict(row) for row in rows]

    def snapshot_add(self, draft_id: str, media_id: str, taken_at: str, milestone: int, age_hours: float,
                     metrics: dict, unavailable: list, fields: dict, error: str | None):
        with self.connect() as con:
            con.execute('''INSERT INTO insight_snapshots(draft_id,media_id,taken_at,milestone,age_hours,metrics,unavailable,fields,error)
                           VALUES(?,?,?,?,?,?,?,?,?)''',
                        (draft_id, media_id, taken_at, milestone, age_hours, json.dumps(metrics), json.dumps(unavailable),
                         json.dumps(fields), error[:500] if error else None))

    def snapshots(self, draft_id: str | None = None) -> list[dict]:
        query = 'SELECT * FROM insight_snapshots'
        args: tuple = ()
        if draft_id is not None:
            query += ' WHERE draft_id=?'
            args = (draft_id,)
        with self.connect() as con:
            rows = con.execute(query + ' ORDER BY taken_at', args).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            for column in ('metrics', 'unavailable', 'fields'):
                item[column] = json.loads(item[column])
            out.append(item)
        return out

    def account_snapshot_add(self, taken_at: str, followers: int | None, media_count: int | None):
        with self.connect() as con:
            con.execute('INSERT OR REPLACE INTO account_snapshots(taken_at,followers,media_count) VALUES(?,?,?)',
                        (taken_at, followers, media_count))

    def account_snapshots(self) -> list[dict]:
        with self.connect() as con:
            return [dict(row) for row in con.execute('SELECT * FROM account_snapshots ORDER BY taken_at').fetchall()]

    # --- editorial calendar ---------------------------------------------------
    def plan_get(self, entry_key: str):
        with self.connect() as con:
            row = con.execute('SELECT * FROM calendar_plan WHERE entry_key=?', (entry_key,)).fetchone()
        return dict(row) if row else None

    def plan_list(self) -> list[dict]:
        with self.connect() as con:
            rows = con.execute("SELECT * FROM calendar_plan WHERE draft_id NOT IN "
                               "(SELECT id FROM drafts WHERE publish_state='deleted') "
                               "ORDER BY (planned_at IS NULL), planned_at, entry_key").fetchall()
        return [dict(row) for row in rows]

    def plan_upsert(self, entry_key: str, folder: str, draft_id: str, planned_at: str | None, source_digest: str):
        with self.connect() as con:
            con.execute('''INSERT INTO calendar_plan(entry_key,folder,draft_id,planned_at,source_digest,imported_at)
                           VALUES(?,?,?,?,?,?)
                           ON CONFLICT(entry_key) DO UPDATE SET folder=excluded.folder,draft_id=excluded.draft_id,
                             planned_at=excluded.planned_at,source_digest=excluded.source_digest,imported_at=excluded.imported_at''',
                        (entry_key, folder, draft_id, planned_at, source_digest, utc_now()))

    def plan_set_time(self, entry_key: str, planned_at: str | None):
        with self.connect() as con:
            cur = con.execute('UPDATE calendar_plan SET planned_at=? WHERE entry_key=?', (planned_at, entry_key))
            if cur.rowcount != 1:
                raise ValueError(f'Voce di calendario {entry_key} non trovata')

    def plan_assign(self, planned: dict[str, str | None]):
        """Set the planned instant of several entries in ONE transaction: a reorder happens whole or not at all."""
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            for entry_key, planned_at in planned.items():
                cur = con.execute('UPDATE calendar_plan SET planned_at=? WHERE entry_key=?', (planned_at, entry_key))
                if cur.rowcount != 1:
                    raise ValueError(f'Voce di calendario {entry_key} non trovata')

    def plan_swap(self, key_a: str, key_b: str) -> tuple[str | None, str | None]:
        """Exchange the planned instants of two entries in ONE transaction; returns the new instants of (a, b)."""
        with self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            rows = [con.execute('SELECT planned_at FROM calendar_plan WHERE entry_key=?', (key,)).fetchone()
                    for key in (key_a, key_b)]
            if any(row is None for row in rows):
                raise ValueError('Voce di calendario non trovata')
            first, second = rows[0]['planned_at'], rows[1]['planned_at']
            con.execute('UPDATE calendar_plan SET planned_at=? WHERE entry_key=?', (second, key_a))
            con.execute('UPDATE calendar_plan SET planned_at=? WHERE entry_key=?', (first, key_b))
        return second, first
