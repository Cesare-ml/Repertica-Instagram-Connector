import { Injectable, computed, inject, signal } from '@angular/core';
import { EngineError, EngineService } from './engine.service';
import {
  FILTERS, countByFilter, filterItems, groupByDay, movableNeighbour, plural, todayIn, whenText,
} from './format';
import { activeCount, attentionCount } from './automations';
import { validMilestone } from './results';
import { contentName, postCode } from './format';
import type {
  AutomationDetail, AutomationEngine, AutomationEvent, AutomationForm, AutomationItem, AutomationSaved,
  AutomationSimulation, AutomationsScreen, EngineStatus, Hello, ImportResult, MilestoneChoice, MoveResult, OverviewData, PlanData, PlanItem,
  PostDetail, QueueData, QueueOutcome, ResultsData, Snapshot, Accounts,
} from './models';

export type View = 'overview' | 'new-post' | 'schedule' | 'profile' | 'automations' | 'queue' | 'results' | 'chats' | 'comment-png' | 'connections' | 'settings';
/** The automation open in its editor: its id, 'new' for one not saved yet, null for the list. */
export type AutomationRef = string | null;
export type ToastKind = 'ok' | 'bad' | 'info';

export interface Toast {
  id: number;
  kind: ToastKind;
  text: string;
}

export interface Confirmation {
  title: string;
  text: string;
  ok: string;
  danger: boolean;
  resolve: (answer: boolean) => void;
}

const CALENDAR_KEY = 'repertica.calendarDir';
const ACCOUNT_KEY = 'repertica.account';
const AUTO_NEXT_KEY = 'repertica.autoNext';
const MILESTONE_KEY = 'repertica.resultsAge';
const POLL_MS = 60_000;
/** Covers asked of the engine at once for the profile page: few enough that it keeps answering the window meanwhile. */
const GRID_BATCH = 24;

/** The app's memory: what the engine last said, which post is open, and every action the owner can take. */
@Injectable({ providedIn: 'root' })
export class Store {
  private readonly engine = inject(EngineService);

  readonly engineStatus = signal<EngineStatus | null>(null);
  readonly hello = signal<Hello | null>(null);
  readonly accounts = signal<Accounts['accounts']>([]);
  readonly problem = signal<string | null>(null);
  readonly loading = signal(true);
  readonly working = signal(false);

  readonly plan = signal<PlanData | null>(null);
  readonly overview = signal<OverviewData | null>(null);
  readonly queue = signal<QueueData | null>(null);
  readonly detail = signal<PostDetail | null>(null);
  readonly openRef = signal<string | null>(null);

  /** Bigger covers for the Instagram page preview, by draft id (null: none could be made, the small one stays). */
  readonly gridThumbs = signal<Record<string, string | null>>({});

  /** The comment automations: the whole screen as the engine last said it (list, switches, posts to pick, choices). */
  readonly automations = signal<AutomationsScreen | null>(null);
  readonly automationsProblem = signal<string | null>(null);
  readonly automationRef = signal<AutomationRef>(null);
  readonly automationDetail = signal<AutomationDetail | null>(null);
  /** For the side menu: what needs the owner (messages that failed or may not have gone), else how many are working. */
  readonly automationBadge = computed(() => {
    const items = this.automations()?.items ?? [];
    const attention = attentionCount(items);
    if (attention) return { tone: 'warn', count: attention, title: 'Messaggi da controllare' };
    const active = this.automations()?.engine.paused ? 0 : activeCount(items);
    return active ? { tone: 'ok', count: active, title: 'Automazioni attive' } : null;
  });

  /** How the published posts did, as last read for the Results screen, and the age they are compared at. */
  readonly results = signal<ResultsData | null>(null);
  readonly resultsProblem = signal<string | null>(null);
  readonly milestone = signal<MilestoneChoice>(validMilestone(localStorage.getItem(MILESTONE_KEY)));

  readonly view = signal<View>('overview');
  readonly filter = signal('all');
  readonly query = signal('');
  readonly autoNext = signal(localStorage.getItem(AUTO_NEXT_KEY) !== '0');
  readonly toasts = signal<Toast[]>([]);
  readonly confirmation = signal<Confirmation | null>(null);
  /** The last time the engine answered, for the "updated at" line. */
  readonly refreshedAt = signal<Date | null>(null);

  readonly today = computed(() => todayIn(this.plan()?.timezone ?? this.hello()?.timezone ?? 'Europe/Rome'));
  readonly entries = computed(() => this.plan()?.entries ?? []);
  readonly loose = computed(() => this.plan()?.loose ?? []);
  readonly counts = computed(() => countByFilter(this.entries()));
  readonly visible = computed(() => filterItems(this.entries(), this.filter(), this.query()));
  readonly groups = computed(() => groupByDay(this.visible(), this.today()));
  readonly visibleLoose = computed(() => filterItems(this.loose(), this.filter(), this.query()));

  private gridAsked = new Set<string>();
  private gridWaiting: string[] = [];
  private gridBusy = false;
  private gridEpoch = 0;

  private toastId = 0;
  private refreshing = false;
  private again = false;
  private timer: ReturnType<typeof setInterval> | null = null;

  // --- starting up -----------------------------------------------------------------------

  /** The account looked at last time; the main one if that one is gone. */
  private async openAccount(): Promise<Hello> {
    const saved = localStorage.getItem(ACCOUNT_KEY) ?? '';
    try {
      return await this.engine.call<Hello>('switch_account', { account: saved });
    } catch (error) {
      if (!saved) throw error;
      localStorage.removeItem(ACCOUNT_KEY);
      return this.engine.call<Hello>('switch_account', { account: '' });
    }
  }

  /** After something was connected: what the window knows about the account may have changed. */
  async reloadHello(): Promise<void> {
    this.hello.set(await this.engine.call<Hello>('hello'));
    await this.refresh();
  }

  async reloadAccounts(): Promise<void> {
    this.accounts.set((await this.engine.call<Accounts>('accounts')).accounts);
  }

  /** The owner looked at the profile after an uncertain publication. */
  async resolve(published: boolean): Promise<boolean> {
    const detail = this.detail();
    if (!detail) return false;
    const ok = await this.ask(published ? 'Il post è sul profilo?' : 'Il post NON è sul profilo?',
      published ? 'Lo segno come pubblicato.' : 'Torna in bozza: dovrai approvarlo di nuovo prima che possa uscire. Controlla bene il profilo: se invece c\'è, uscirebbe due volte.',
      published ? 'Sì, c\'è' : 'No, non c\'è', !published);
    if (!ok) return false;
    return this.act(async () => {
      await this.engine.call('resolve', { draft_id: detail.draft_id, published });
      this.toast('ok', published ? 'Segnato come pubblicato' : 'Tornato in bozza');
    });
  }

  /** Looking at another account starts the window over, so nothing of the previous one stays on screen. */
  switchAccount(id: string): void {
    localStorage.setItem(ACCOUNT_KEY, id);
    location.reload();
  }

  private calendarKey(): string {
    const id = this.hello()?.account_id;
    return id ? `${CALENDAR_KEY}:${id}` : CALENDAR_KEY;
  }

  async start(): Promise<void> {
    this.loading.set(true);
    try {
      const status = await this.engine.status();
      this.engineStatus.set(status);
      if (status.problem) {
        this.problem.set(status.problem);
        return;
      }
      this.hello.set(await this.openAccount());
      this.accounts.set((await this.engine.call<Accounts>('accounts')).accounts);
      this.problem.set(null);
      // Someone opening the app for the first time starts from what has to be connected.
      if (!this.hello()?.instagram_ready) this.view.set('connections');
      await this.refresh();
      this.watch();
    } catch (error) {
      this.problem.set(error instanceof Error ? error.message : String(error));
    } finally {
      this.loading.set(false);
    }
  }

  /** The window keeps itself current: the scheduled task publishes, and the AI may add posts, while it is open. */
  private watch(): void {
    if (this.timer) return;
    const tick = () => {
      if (document.visibilityState === 'visible' && !this.working()) void this.refresh(true);
    };
    this.timer = setInterval(tick, POLL_MS);
    window.addEventListener('focus', tick);
  }

  async chooseProject(path: string): Promise<void> {
    try {
      this.engineStatus.set(await this.engine.setProjectDir(path));
      this.problem.set(null);
      this.forgetGridThumbs();                       // another archive, another data folder: other pictures
      this.forgetAutomations();                      // ...and other automations
      this.results.set(null);                        // ...and other numbers
      await this.start();
    } catch (error) {
      this.fail(error);
    }
  }

  async restartEngine(): Promise<void> {
    this.engineStatus.set(await this.engine.restart());
    await this.start();
    this.toast('ok', 'Motore riavviato');
  }

  // --- reading ---------------------------------------------------------------------------

  async refresh(quiet = false): Promise<void> {
    if (this.refreshing) {
      this.again = true;
      return;
    }
    this.refreshing = true;
    try {
      do {
        this.again = false;
        const snapshot = await this.engine.call<Snapshot>('snapshot');
        this.plan.set(snapshot.plan);
        this.overview.set(snapshot.overview);
        this.queue.set(snapshot.queue);
        this.refreshedAt.set(new Date());
        await this.loadAutomations();
        if (this.view() === 'results') await this.loadResults();
        if (this.openRef()) await this.loadDetail();
      } while (this.again);
    } catch (error) {
      if (!quiet) this.fail(error);
    } finally {
      this.refreshing = false;
    }
  }

  async open(ref: string): Promise<void> {
    this.openRef.set(ref);
    await this.loadDetail();
  }

  close(): void {
    this.openRef.set(null);
    this.detail.set(null);
  }

  private async loadDetail(): Promise<void> {
    const ref = this.openRef();
    if (!ref) return;
    try {
      const detail = await this.engine.call<PostDetail>('post', { ref });
      if (this.openRef() === ref) this.detail.set(detail);
    } catch (error) {
      if (this.openRef() === ref) {
        this.close();
        this.fail(error);
      }
    }
  }

  fileUrl(path: string | null | undefined): string {
    return this.engine.fileUrl(path);
  }

  /**
   * The Results screen's data, asked only while that screen is open: it reads every published post. A failure is kept
   * for the screen to show. An answer for an age the owner has since changed is thrown away.
   */
  async loadResults(): Promise<void> {
    const wanted = this.milestone();
    try {
      const found = await this.engine.call<ResultsData>('results', { milestone: wanted });
      if (this.milestone() !== wanted) return;
      this.results.set(found);
      this.resultsProblem.set(null);
    } catch (error) {
      this.resultsProblem.set(error instanceof Error ? error.message : String(error));
    }
  }

  async setMilestone(value: unknown): Promise<void> {
    const milestone = validMilestone(value);
    this.milestone.set(milestone);
    localStorage.setItem(MILESTONE_KEY, String(milestone));
    await this.loadResults();
  }

  /**
   * Ask the engine for the bigger covers the profile page shows. They are made the first time and reused after, so a
   * long calendar is asked for in small batches, in the order the page shows them: the window stays responsive and
   * the covers on screen come first. A cover that cannot be made just leaves the small one in its place.
   */
  async loadGridThumbs(draftIds: string[]): Promise<void> {
    for (const id of draftIds) {
      if (id in this.gridThumbs() || this.gridAsked.has(id)) continue;
      this.gridAsked.add(id);
      this.gridWaiting.push(id);
    }
    if (this.gridBusy) return;                       // the running loop will pick up what was just added
    this.gridBusy = true;
    const epoch = this.gridEpoch;
    try {
      while (this.gridWaiting.length && epoch === this.gridEpoch) {
        const batch = this.gridWaiting.splice(0, GRID_BATCH);
        const reply = await this.engine.call<{ thumbs: Record<string, string | null> }>('grid_thumbs', { draft_ids: batch });
        if (epoch === this.gridEpoch) this.gridThumbs.update(known => ({ ...known, ...reply.thumbs }));
      }
    } catch {
      if (epoch === this.gridEpoch) this.forgetGridAsks();     // the small covers still show: try again next time
    } finally {
      if (epoch === this.gridEpoch) this.gridBusy = false;
    }
  }

  private forgetGridAsks(): void {
    this.gridAsked.clear();
    this.gridWaiting = [];
  }

  private forgetGridThumbs(): void {
    this.gridEpoch += 1;
    this.gridBusy = false;
    this.forgetGridAsks();
    this.gridThumbs.set({});
  }

  pickFolder(title: string, start?: string | null): Promise<string | null> {
    return this.engine.pickFolder(title, start);
  }

  calendarDir(): string {
    return localStorage.getItem(this.calendarKey()) || this.hello()?.calendar_dir || '';
  }

  rememberCalendarDir(path: string): void {
    localStorage.setItem(this.calendarKey(), path);
  }

  setAutoNext(on: boolean): void {
    this.autoNext.set(on);
    localStorage.setItem(AUTO_NEXT_KEY, on ? '1' : '0');
  }

  // --- the owner's actions ---------------------------------------------------------------

  async saveCaption(text: string): Promise<boolean> {
    const detail = this.detail();
    if (!detail) return false;
    if (detail.queued) {
      const ok = await this.ask('Togliere il post dalla coda?',
        'Questo post è in coda. Se cambi la descrizione esce dalla coda e dovrai approvarlo di nuovo. Continuo?', 'Salva e togli dalla coda', true);
      if (!ok) return false;
    }
    return this.act(async () => {
      const result = await this.engine.call<{ changed: boolean; approval_withdrawn: boolean; cancelled_job: string | null }>(
        'set_caption', { draft_id: detail.draft_id, caption: text, cancel_queue: detail.queued });
      this.toast('ok', !result.changed ? 'Nessuna modifica da salvare'
        : result.approval_withdrawn ? 'Descrizione salvata. L\'approvazione è stata ritirata: rileggi e approva di nuovo.'
          : 'Descrizione salvata');
    });
  }

  async restoreCaption(): Promise<boolean> {
    const detail = this.detail();
    if (!detail) return false;
    const ok = await this.ask('Ripristinare il testo originale?',
      'La tua versione verrà sostituita dal testo che era arrivato dal calendario' + (detail.queued ? ' e il post uscirà dalla coda.' : '.'),
      'Ripristina', true);
    if (!ok) return false;
    return this.act(async () => {
      await this.engine.call('restore_caption', { draft_id: detail.draft_id, cancel_queue: detail.queued });
      this.toast('ok', 'Testo originale ripristinato');
    });
  }

  async setDate(key: string, when: string): Promise<boolean> {
    return this.act(async () => {
      const result = await this.engine.call<{ planned_at: string; queue: QueueOutcome }>('plan_set', { key, when });
      this.reportQueue(result.queue, `Nuova data per ${postCode(key)}`);
    });
  }

  async setLooseDate(draftId: string, when: string): Promise<boolean> {
    return this.act(async () => {
      const result = await this.engine.call<{key: string; queue: QueueOutcome}>('plan_add', {draft_id: draftId, when});
      this.reportQueue(result.queue, `Data fissata per ${postCode(result.key)}`);
    });
  }

  async move(key: string, targetKey: string): Promise<boolean> {
    return this.act(async () => {
      const result = await this.engine.call<MoveResult>('plan_move', { key, target_key: targetKey });
      const mine = result.moved.find(m => m.key === key);
      const others = result.moved.length - 1;
      const when = mine?.planned_at ? whenText(splitWhen(mine.planned_at), this.today()) : '';
      this.reportQueue(result.queue, `${postCode(key, 'Post')} spostato${when ? ` a ${when}` : ''}${others > 0 ? ` (${plural(others, 'altro post è scalato', 'altri post sono scalati')})` : ''}`);
    });
  }

  async nudge(key: string, direction: -1 | 1): Promise<boolean> {
    const target = movableNeighbour(this.entries(), key, direction);
    if (!target) {
      this.toast('info', direction < 0 ? 'È già il primo che si può spostare' : 'È già l\'ultimo che si può spostare');
      return false;
    }
    return this.move(key, target);
  }

  async shift(days: number, fromKey: string | null, dryRun: boolean): Promise<Array<{ key: string; planned_at: string | null }> | null> {
    try {
      const result = await this.engine.call<MoveResult & { dry_run: boolean }>('plan_shift', { days, from_key: fromKey, dry_run: dryRun });
      if (!dryRun) {
        this.reportQueue(result.queue, `${plural(result.moved.length, 'post spostato', 'post spostati')} di ${plural(Math.abs(days), 'giorno', 'giorni')}`);
        await this.refresh();
      }
      return result.moved;
    } catch (error) {
      this.fail(error);
      return null;
    }
  }

  /** The owner pressed Approva: approve the content on screen and queue it. */
  async approve(fixedDate: boolean): Promise<boolean> {
    const detail = this.detail();
    if (!detail?.digest) return false;
    const next = this.autoNext() ? this.nextToApprove(detail.draft_id) : null;
    const done = await this.act(async () => {
      const result = await this.engine.call<{ queued: string[]; messages: string[]; planned_at: string | null }>('approve', {
        draft_id: detail.draft_id, seen_digest: detail.digest, fixed_date: fixedDate, queue: true });
      this.toast(result.queued.length ? 'ok' : 'info', result.queued.length ? `${postCode(detail.key, 'Post')} approvato e messo in coda${result.planned_at ? ' · ' + result.planned_at.slice(0, 16).replace('T', ' ') : ''}`
        : `${postCode(detail.key, 'Post')} approvato. ${result.messages.join(' ')}`.trim());
    });
    if (done && next) await this.open(next);
    return done;
  }

  /** "Pubblica subito": asks first, then queues the content on screen for this very moment. */
  async publishNow(): Promise<boolean> {
    const detail = this.detail();
    if (!detail?.digest) return false;
    const account = this.hello()?.account;
    const ok = await this.ask('Pubblicare subito?',
      `${postCode(detail.key, detail.title)} esce adesso su ${account ? '@' + account : 'Instagram'}${detail.kind === 'story' ? ' come storia, con ' + contentName(detail) + ' che vedi' : ', con ' + contentName(detail) + ' e la descrizione che vedi'}. `
      + (detail.state === 'to_approve' ? 'Confermando lo approvi. ' : '')
      + (detail.notes ? 'Questo post ha una nota da leggere prima di pubblicare: controlla di averla letta. ' : '')
      + 'Una volta uscito, da qui non si può ritirare.', 'Pubblica adesso');
    if (!ok) return false;
    return this.act(async () => {
      const result = await this.engine.call<{ sent: boolean; message: string }>('publish_now', {
        draft_id: detail.draft_id, seen_digest: detail.digest });
      this.toast(result.sent ? 'ok' : 'bad', result.message);
    });
  }

  /** "Elimina": asks first. Nothing happens on Instagram. */
  async deletePost(): Promise<boolean> {
    const detail = this.detail();
    if (!detail?.can_delete) return false;
    const ok = await this.ask('Eliminare questo post?',
      `«${detail.title || 'Senza titolo'}» sparisce dal programma${detail.queued ? ' e dalla coda' : ''}. Su Instagram non succede nulla.`,
      'Elimina', true);
    if (!ok) return false;
    return this.act(async () => {
      await this.engine.call('delete_post', { draft_id: detail.draft_id });
      this.close();
      this.toast('ok', 'Post eliminato');
    });
  }

  private nextToApprove(afterDraft: string): string | null {
    const list = this.entries();
    const index = list.findIndex(i => i.draft_id === afterDraft);
    const found = list.slice(index + 1).find(i => i.state === 'to_approve') ?? list.slice(0, Math.max(index, 0)).find(i => i.state === 'to_approve');
    return found?.key ?? null;
  }

  async queuePost(key: string): Promise<boolean> {
    return this.act(async () => {
      const result = await this.engine.call<{ queued: string[]; messages: string[] }>('queue_post', { key });
      this.toast(result.queued.length ? 'ok' : 'bad', result.queued.length ? `${postCode(key, 'Il post')} è in coda` : (result.messages.join(' ') || `${postCode(key, 'Il post')} non è stato messo in coda`));
    });
  }

  async queueMany(keys: string[]): Promise<boolean> {
    return this.act(async () => {
      let queued = 0;
      for (const key of keys) {
        const result = await this.engine.call<{ queued: string[] }>('queue_post', { key });
        queued += result.queued.length;
      }
      this.toast(queued === keys.length ? 'ok' : 'info', `${plural(queued, 'post messo in coda', 'post messi in coda')} su ${keys.length}`);
    });
  }

  async cancelJob(jobId: string, label: string): Promise<boolean> {
    const ok = await this.ask('Annullare l\'invio?',
      `${label} non verrà pubblicato. Resta approvato: potrai rimetterlo in coda quando vuoi.`, 'Annulla l\'invio', true);
    if (!ok) return false;
    return this.act(async () => {
      await this.engine.call('cancel_job', { job_id: jobId });
      this.toast('ok', 'Invio annullato');
    });
  }

  async importCalendar(root: string, postTime: string): Promise<ImportResult | null> {
    this.working.set(true);
    try {
      const result = await this.engine.call<ImportResult>('import_calendar', { root, post_time: postTime });
      this.rememberCalendarDir(root);
      await this.refresh();
      return result;
    } catch (error) {
      this.fail(error);
      return null;
    } finally {
      this.working.set(false);
    }
  }

  // --- comment automations ---------------------------------------------------------------

  /**
   * The automations screen's data. A failure is kept for the screen to show (this runs every minute: no toast each time)
   * and never stops the rest of the app, which has nothing to do with it.
   */
  async loadAutomations(): Promise<void> {
    try {
      this.automations.set(await this.engine.call<AutomationsScreen>('automations'));
      this.automationsProblem.set(null);
      await this.loadAutomationDetail();
    } catch (error) {
      this.automationsProblem.set(error instanceof Error ? error.message : String(error));
    }
  }

  private async loadAutomationDetail(): Promise<void> {
    const ref = this.automationRef();
    if (!ref || ref === 'new') return;
    try {
      const detail = await this.engine.call<AutomationDetail>('automation', { automation_id: ref });
      if (this.automationRef() === ref) this.automationDetail.set(detail);
    } catch (error) {
      if (this.automationRef() === ref) {
        this.closeAutomation();
        this.fail(error);
      }
    }
  }

  async openAutomation(ref: string): Promise<void> {
    this.view.set('automations');
    this.automationDetail.set(null);
    this.automationRef.set(ref);
    await this.loadAutomationDetail();
  }

  closeAutomation(): void {
    this.automationRef.set(null);
    this.automationDetail.set(null);
  }

  private forgetAutomations(): void {
    this.automations.set(null);
    this.automationsProblem.set(null);
    this.closeAutomation();
  }

  /** Save as a draft. A running automation whose content changes goes back to draft: the engine says so and we say it too. */
  async saveAutomation(data: AutomationForm, id: string | null): Promise<AutomationSaved | null> {
    const saved = await this.actOnAutomations(async () => {
      const result = await this.engine.call<AutomationSaved>('automation_save', { data, automation_id: id });
      this.automationRef.set(result.item.id);
      return result;
    });
    if (saved) {
      this.toast('ok', saved.deactivated ? 'Salvata. Era in funzione: l\'ho rimessa in bozza, rivedila e attivala di nuovo.'
        : id ? 'Automazione salvata' : 'Automazione creata come bozza: ora controllala e attivala');
      for (const warning of saved.warnings) this.toast('info', warning);
    }
    return saved;
  }

  /** What the automation would do with a comment. Nothing is saved or sent; a failure is just "no preview now". */
  async simulateAutomation(data: AutomationForm, comment: string, username: string): Promise<AutomationSimulation | null> {
    try {
      return await this.engine.call<AutomationSimulation>('automation_simulate', { data, comment, username });
    } catch {
      return null;
    }
  }

  /** The owner typed the phrase: start exactly the content they were looking at (the digest says which). */
  async activateAutomation(item: Pick<AutomationItem, 'id' | 'name' | 'digest'>, phrase: string): Promise<boolean> {
    const done = await this.actOnAutomations(() => this.engine.call('automation_activate', {
      automation_id: item.id, phrase, seen_digest: item.digest }));
    if (done) this.toast('ok', `«${item.name}» è attiva: risponde ai commenti scritti da ora.`);
    return !!done;
  }

  async pauseAutomation(item: Pick<AutomationItem, 'id' | 'name'>): Promise<boolean> {
    const done = await this.actOnAutomations(() => this.engine.call('automation_pause', { automation_id: item.id }));
    if (done) this.toast('ok', `«${item.name}» è in pausa`);
    return !!done;
  }

  async resumeAutomation(item: Pick<AutomationItem, 'id' | 'name'>): Promise<boolean> {
    const done = await this.actOnAutomations(() => this.engine.call('automation_resume', { automation_id: item.id }));
    if (done) this.toast('ok', `«${item.name}» riparte: risponde ai commenti scritti da ora (quelli della pausa restano senza risposta).`);
    return !!done;
  }

  async deleteAutomation(item: Pick<AutomationItem, 'id' | 'name'>): Promise<boolean> {
    const ok = await this.ask('Eliminare l\'automazione?',
      `«${item.name}» sparisce con la sua storia (chi ha ricevuto cosa). I messaggi già inviati restano su Instagram.`, 'Elimina', true);
    if (!ok) return false;
    const done = await this.actOnAutomations(async () => {
      await this.engine.call('automation_delete', { automation_id: item.id });
      this.closeAutomation();
      return true;
    });
    if (done) this.toast('ok', 'Automazione eliminata');
    return !!done;
  }

  /** Try a message again, or put it aside. A message that may already have arrived is repeated only after a warning. */
  async decideEvent(event: AutomationEvent, action: 'retry' | 'dismiss'): Promise<boolean> {
    const unsure = event.state === 'uncertain' || event.dm_state === 'uncertain' || event.reply_state === 'uncertain';
    if (action === 'retry' && unsure) {
      const ok = await this.ask('Riprovare l\'invio?',
        'Non si sa se è già arrivato. Prima controlla su Instagram: se la persona l\'ha ricevuto, riprovare le scrive due volte. Riprova solo se sei sicuro che non è arrivato.',
        'Riprova comunque', true);
      if (!ok) return false;
    } else if (action === 'dismiss') {
      const ok = await this.ask('Mettere da parte?',
        'Non verrà più riprovato e smette di contare tra le cose da controllare. Su Instagram non cambia nulla.', 'Metti da parte');
      if (!ok) return false;
    }
    const done = await this.actOnAutomations(() => this.engine.call('automation_event', { event_id: event.id, action }));
    if (done) this.toast('ok', action === 'retry' ? 'Rimesso in coda: parte al prossimo controllo, tra pochi minuti.' : 'Messo da parte');
    return !!done;
  }

  /** The switches of all the automations together: general pause, hourly limit, clearing an alert, asking for the post list. */
  async setAutomationEngine(change: { paused?: boolean; max_per_hour?: number; clear_alert?: boolean; refresh_media?: boolean }): Promise<boolean> {
    const done = await this.actOnAutomations(() => this.engine.call<{ engine: AutomationEngine }>('automation_engine', change));
    if (done) {
      if (change.paused === true) this.toast('ok', 'Tutte le automazioni sono in pausa');
      else if (change.paused === false) this.toast('ok', 'Pausa tolta: rispondono solo ai commenti scritti da ora');
      if (change.max_per_hour !== undefined) this.toast('ok', `Limite: ${plural(change.max_per_hour, 'messaggio', 'messaggi')} all'ora`);
      if (change.refresh_media) this.toast('info', 'Ho chiesto a Instagram l\'elenco dei post: arriva entro 5 minuti, con il PC acceso.');
      if (change.clear_alert) this.toast('ok', 'Avviso tolto');
    }
    return !!done;
  }

  private async actOnAutomations<T>(action: () => Promise<T>): Promise<T | null> {
    this.working.set(true);
    try {
      const result = await action();
      await this.loadAutomations();
      return result;
    } catch (error) {
      this.fail(error);
      await this.loadAutomations();
      return null;
    } finally {
      this.working.set(false);
    }
  }

  // --- plumbing --------------------------------------------------------------------------

  /** Run an action, then show what the engine now says. Errors become a message, never a frozen screen. */
  private async act(action: () => Promise<void>): Promise<boolean> {
    this.working.set(true);
    try {
      await action();
      await this.refresh();
      return true;
    } catch (error) {
      this.fail(error);
      await this.refresh(true);
      return false;
    } finally {
      this.working.set(false);
    }
  }

  private reportQueue(queue: QueueOutcome, headline: string): void {
    if (queue.problems.length) {
      this.toast('bad', `${headline}. Ma ${queue.problems.map(p => `${postCode(p.key)}: ${p.reason}`).join('; ')}`);
    } else if (queue.requeued.length) {
      this.toast('ok', `${headline}. L'invio in coda ha seguito la nuova data (${queue.requeued.join(', ')}).`);
    } else {
      this.toast('ok', headline);
    }
  }

  toast(kind: ToastKind, text: string): void {
    const id = ++this.toastId;
    this.toasts.update(list => [...list.slice(-3), { id, kind, text }]);
    setTimeout(() => this.dismiss(id), kind === 'bad' ? 12_000 : 6_000);
  }

  dismiss(id: number): void {
    this.toasts.update(list => list.filter(t => t.id !== id));
  }

  fail(error: unknown): void {
    const message = error instanceof EngineError || error instanceof Error ? error.message : String(error);
    this.toast('bad', message);
  }

  ask(title: string, text: string, ok: string, danger = false): Promise<boolean> {
    return new Promise(resolve => this.confirmation.set({ title, text, ok, danger, resolve }));
  }

  answer(value: boolean): void {
    const pending = this.confirmation();
    this.confirmation.set(null);
    pending?.resolve(value);
  }

  /** Jump to the first post still waiting for the owner's approval. */
  async reviewPending(): Promise<void> {
    this.view.set('schedule');
    this.filter.set('to_approve');
    this.query.set('');
    const first = this.entries().find(i => i.state === 'to_approve');
    if (first?.key) await this.open(first.key);
  }

  async show(item: Pick<PlanItem, 'key' | 'draft_id'>): Promise<void> {
    this.view.set('schedule');
    await this.open(item.key ?? item.draft_id);
  }

  readonly filters = FILTERS;
}

function splitWhen(local: string): { date: string; time: string; weekday: number | null } {
  return { date: local.slice(0, 10), time: local.slice(11, 16), weekday: null };
}
