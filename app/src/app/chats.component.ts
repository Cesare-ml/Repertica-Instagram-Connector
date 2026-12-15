import {
  ChangeDetectionStrategy, Component, ElementRef, OnDestroy, afterRenderEffect, effect, inject, signal, untracked, viewChild,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  CHAT_FILTERS, EMPTY_TEXT, LABEL_NAMES, TASK_PROMPT, Channel, Chat, ChatFilter, ChatLabel, ChatsJob, ChatsScreen,
  ReplySettings, channelName, messageText, previewLine, shortWhen, userName, waitingText,
} from './chats';
import { ReplyEditorComponent } from './reply-editor.component';
import { EngineService, toEngineError } from './engine.service';
import { Store } from './store.service';
import { IconComponent } from './ui';

interface Access { address: string; code: string; assistants: number }

const RELOAD_MS = 120_000;

/** The owner reviews replies here. Settings and conversations belong to the currently selected account. */
@Component({
  selector: 'ri-chats',
  standalone: true,
  imports: [FormsModule, IconComponent, ReplyEditorComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: [`
    .head-row { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
    .head-row h1 { flex: 1; }
    .cols { display: grid; grid-template-columns: minmax(240px, 360px) minmax(0, 1fr); gap: 16px; align-items: start; }
    .cols > .card { position: sticky; top: 0; min-width: 0; overflow-wrap: anywhere; }
    .settings { display: grid; gap: 10px; }
    .settings textarea { line-height: 1.5; resize: vertical; }
    .settings .actions { margin: 0; }
    .settings label { display: grid; gap: 4px; }
    .settings .check { display: flex; gap: 6px; align-items: center; }
    .channel { color: var(--pine); font-weight: 600; }
    .channel.fb { color: #245690; }
    .sub { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    select.input { width: auto; }
    .list li, .list { min-width: 0; }
    .list .item { grid-template-columns: minmax(0, 1fr); }
    @media (max-width: 860px) { .cols { grid-template-columns: 1fr; } .cols > .card { position: static; } }
    .list { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
    .item { width: 100%; text-align: left; background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 9px 12px; cursor: pointer; display: grid; gap: 2px; }
    .item:hover { border-color: #cdbfa5; }
    .item.on { border-color: var(--terracotta); box-shadow: 0 0 0 2px rgba(168, 94, 73, .22); }
    .top { display: flex; gap: 8px; align-items: center; }
    .top strong { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .line { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .talk { display: grid; gap: 8px; max-height: 32vh; overflow: auto; padding: 4px 2px; }
    .bubble { max-width: 82%; padding: 8px 12px; border-radius: 14px; background: #efe8da; justify-self: start; white-space: pre-wrap; overflow-wrap: anywhere; }
    .bubble.me { justify-self: end; background: #efe2ec; }
    .bubble.quiet { font-style: italic; color: var(--muted); }
    .bubble time { display: block; font-size: 11px; color: var(--muted); font-style: normal; }
    .marks { display: flex; gap: 6px; flex-wrap: wrap; }
    .note { display: flex; gap: 8px; margin-top: 10px; }
    details { border: 1px solid var(--line); border-radius: 10px; padding: 10px 14px; background: var(--card); max-width: 820px; }
    summary { cursor: pointer; font-weight: 600; }
    details ol { padding-left: 20px; display: grid; gap: 6px; }
    .copy-row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 8px; }
    code { user-select: all; overflow-wrap: anywhere; }
    pre { background: #14252a; color: #e9efe9; border-radius: 8px; padding: 10px 12px; white-space: pre-wrap; max-height: 220px; overflow: auto; font-size: 12.5px; margin: 0; }
  `],
  template: `
<section class="page">
  <header class="page-head">
    <div class="head-row">
      <h1>Chat</h1>
      @if (screen()?.active) {
        <span class="muted small">Instagram · {{ when(screen()?.updated_at) || 'in attesa' }}</span>
        @if (screen()?.messenger; as fb) {
          <span class="muted small">Messenger · {{ when(fb.updated_at) || 'in attesa' }}</span>
        }
        <button class="btn" (click)="refresh()" [disabled]="busy()"><ri-icon name="refresh" [size]="15" /> {{ busy() ? 'Leggo…' : 'Aggiorna' }}</button>
      }
    </div>
    <p class="muted">Leggi Instagram e Messenger, rivedi le bozze di ChatGPT e scegli quali risposte inviare.</p>
  </header>

  @if (screen(); as s) {
    @if (!s.active) {
      <div class="card">
        <h2>Vedi le chat qui e falle leggere al tuo assistente IA</h2>
        <ul class="plain-list tidy">
          <li>Un servizio nel <b>tuo Cloudflare</b> (piano gratuito) copia le chat ogni 5 minuti, anche a PC spento. Le tiene 90 giorni.</li>
          <li>ChatGPT, Claude o un altro assistente possono leggerle ed etichettarle, solo dopo che inserisci il tuo codice. <b>Non inviano messaggi</b>, a meno che tu accenda l'invio dal terminale.</li>
          <li>Sono messaggi di altre persone: quando colleghi un assistente, li legge anche il servizio che lo gestisce.</li>
        </ul>
        @if (!s.ready) { <p class="alert warn"><ri-icon name="alert" [size]="16" /> Prima collega Instagram, in Collegamenti.</p> }
        @if (!s.node) { <p class="alert warn"><ri-icon name="alert" [size]="16" /> Su questo computer non trovo Node.js (nodejs.org): installalo e riapri l'app.</p> }
        <div class="actions"><button class="btn primary" (click)="start(true)" [disabled]="running() || !s.ready || !s.node">Attiva le chat</button></div>
      </div>
    } @else {
      @if (s.problem) { <p class="alert bad"><ri-icon name="alert" [size]="16" /> {{ s.problem }}</p> }
      @if (s.error) { <p class="alert warn"><ri-icon name="alert" [size]="16" /> L'ultima lettura di Instagram non è riuscita: {{ s.error }}</p> }
      @if (s.messenger?.error) { <p class="alert warn">Messenger · {{ s.messenger?.error }}</p> }
      @if ((!s.error && s.complete === false) || (!s.messenger?.error && s.messenger?.complete === false)) {
        <p class="alert info">Sto ancora copiando le chat. Le altre arriveranno nei prossimi minuti.</p>
      }

      @if (s.settings; as cfg) {
        <div class="sub">
          <button class="btn" [class.primary]="panel() === 'ai'" (click)="toggle('ai')" [attr.aria-expanded]="panel() === 'ai'">
            <ri-icon name="settings" [size]="15" /> Istruzioni IA
          </button>
          <button class="btn" [class.primary]="panel() === 'fb'" (click)="toggle('fb')" [attr.aria-expanded]="panel() === 'fb'">
            <ri-icon name="link" [size]="15" /> {{ s.messenger ? 'Messenger · ' + (s.messenger.name || s.messenger.page_id) : 'Collega Messenger' }}
          </button>
          <span class="muted small">{{ !cfg.revision ? 'Salva le istruzioni per attivare le bozze di ChatGPT.' :
            cfg.review_only ? 'Solo bozze · decidi tu quando inviare' : 'Invio diretto Instagram abilitato per gli assistenti autorizzati' }}</span>
        </div>
        @if (panel() === 'ai') {
          <div class="card settings">
            <h2>Come deve rispondere ChatGPT?</h2>
            <p class="muted">Scrivi tono, lingua, informazioni da usare e casi da lasciare a te. Gli assistenti collegati leggono queste indicazioni per entrambi i canali. Non inserire password o token.</p>
            <textarea class="input" rows="5" maxlength="6000" aria-label="Istruzioni per ChatGPT"
              placeholder="Es. Rispondi nella lingua di chi scrive. Per i preventivi chiedi formato e tecnica. Non promettere date di consegna."
              [ngModel]="instructions()" (ngModelChange)="instructions.set($event)"></textarea>
            @if (cfg.direct_configured) {
              <label class="check"><input type="checkbox" [ngModel]="reviewOnly()" (ngModelChange)="reviewOnly.set($event)" />
                Solo bozze per gli assistenti. Blocca anche l’invio diretto di Instagram.</label>
              @if (!reviewOnly()) { <p class="alert warn">Per le automazioni scegli «Solo bozze». Altrimenti gli assistenti già autorizzati possono inviare su Instagram.</p> }
            }
            <div class="actions">
              <button class="btn primary" [disabled]="saving() || (cfg.revision && cfg.instructions === instructions().trim() && cfg.review_only === reviewOnly())"
                (click)="saveSettings()">Salva istruzioni</button>
              <span class="small muted">{{ instructions().length }} / 6000</span>
              <button class="btn" (click)="copy(prompt, 'Istruzione per l’automazione copiata')">Copia istruzione per ChatGPT</button>
            </div>
            <p class="small muted">Collega ChatGPT qui sotto e incolla l’istruzione in un’attività programmata. Scegli tu la frequenza. Verifica che l’attività abbia accesso al connettore e il permesso di salvare bozze.</p>
          </div>
        }
        @if (panel() === 'fb') {
          <div class="card settings">
            <h2>Messenger della Pagina Facebook</h2>
            <p>Serve il token della Pagina con i permessi <code>pages_messaging</code>, <code>pages_manage_metadata</code> e <code>pages_read_engagement</code>. Il token resta nei segreti del tuo Cloudflare.</p>
            <p class="small muted">Le conversazioni saranno visibili anche agli assistenti collegati. Puoi scollegarli qui sotto prima di procedere.</p>
            <label>ID della Pagina<input class="input" inputmode="numeric" maxlength="32" [readOnly]="!!s.messenger" [ngModel]="pageId()" (ngModelChange)="pageId.set($event)" /></label>
            <label>Token della Pagina<input class="input" type="password" maxlength="4096" autocomplete="off" [ngModel]="pageToken()" (ngModelChange)="pageToken.set($event)" /></label>
            <div class="actions">
              <button class="btn primary" [disabled]="!s.node || running() || !pageId().trim() || !pageToken().trim()" (click)="connectPage(false)">
                {{ s.messenger ? 'Aggiorna token' : 'Verifica e collega' }}
              </button>
              @if (s.messenger) { <button class="btn danger" [disabled]="running() || !s.node" (click)="connectPage(true)">Scollega Messenger</button> }
            </div>
          </div>
        }
      } @else if (!s.problem) {
        <div class="alert info">Aggiorna il servizio delle chat per usare Messenger, le istruzioni IA e le bozze.
          <button class="btn small" (click)="start(true)" [disabled]="running() || !s.node">Aggiorna il servizio</button></div>
      }

      <div class="filters" role="group" aria-label="Elenco">
        @if (s.messenger) {
          <select class="input" aria-label="Canale" [ngModel]="channel()" (ngModelChange)="channel.set($event); show(filter())">
            <option value="all">Tutti i canali</option><option value="instagram">Instagram</option><option value="messenger">Messenger</option>
          </select>
        }
        @for (f of filters; track f[0]) {
          @if (f[0] !== 'drafts' || s.settings) {
          <button class="filter" [class.on]="filter() === f[0]" [attr.aria-pressed]="filter() === f[0]" (click)="show(f[0])">{{ f[1] }}@if (s.counts) {<b>{{ s.counts[f[0]] }}</b>}</button>
          }
        }
      </div>

      <div class="cols">
        <ul class="list">
          @for (c of s.chats ?? []; track c.id) {
            <li>
              <button class="item" [class.on]="open()?.id === c.id" (click)="pick(c)">
                <span class="top small"><span class="channel" [class.fb]="c.channel === 'messenger'">{{ platform(c) }}</span>
                  @if (c.draft) { <span class="chip" [class]="c.draft.stale || c.draft.status !== 'pending' ? 'tone-warn' : 'tone-ok'">
                    {{ c.draft.status !== 'pending' ? 'Da verificare' : c.draft.stale ? 'Da rivedere' : 'Bozza' }}</span> }
                </span>
                <span class="top"><strong>{{ name(c) }}</strong>
                  @if (c.label !== 'none') { <span class="chip" [class]="c.label === 'quote' ? 'tone-warn' : c.label === 'client' ? 'tone-ok' : 'tone-muted'">{{ labels[c.label] }}</span> }
                  <span class="muted small">{{ when(c.last_message_at) }}</span></span>
                <span class="line small">{{ filter() === 'drafts' ? c.draft?.text : preview(c) }}</span>
                @if (c.waiting) { <span class="muted small">Aspetta {{ waiting(c.waiting_hours) }}</span> }
              </button>
            </li>
          } @empty {
            <li class="empty">{{ emptyText[filter()] }}</li>
          }
          @if (offset() || (s.total ?? 0) > (s.chats?.length ?? 0)) {
            <li class="sub">
              <button class="btn small" [disabled]="!offset()" (click)="show(filter(), offset() - 30)">Precedenti</button>
              <span class="muted small">{{ offset() + 1 }}–{{ offset() + (s.chats?.length ?? 0) }} di {{ s.total }}</span>
              <button class="btn small" [disabled]="offset() + 30 >= (s.total ?? 0)" (click)="show(filter(), offset() + 30)">Altre</button>
            </li>
          }
        </ul>

        @if (open(); as c) {
          <div class="card">
            <h2>{{ name(c) }} <span class="channel small" [class.fb]="c.channel === 'messenger'">{{ platform(c) }}</span>
              @if (c.profile_url) { <button class="btn small" (click)="copy(c.profile_url, 'Indirizzo del profilo copiato')">Copia il link al profilo</button> }</h2>
            @if (c.unreadable) {
              <p class="alert info">Apri questa conversazione direttamente su {{ platform(c) }}.</p>
            }
            <div class="talk" #talk>
              @for (m of c.messages; track $index) {
                <div class="bubble" [class.me]="m.from === 'me'" [class.quiet]="m.kind !== 'text' && m.kind !== 'reaction'">{{ text(m, c.channel) }}<time>{{ when(m.at) }}</time></div>
              }
            </div>
            @if (c.reply_window_until) { <p class="muted small">Puoi rispondere qui fino a {{ when(c.reply_window_until) }}.</p> }
            @if (s.settings) {
              @for (thread of [c]; track thread.id) {
                <ri-reply-editor [chat]="thread" [revision]="s.settings.revision" (changed)="reload()" />
              }
            }
            <div class="actions marks">
              <button class="btn" [class.primary]="c.label === 'client'" [attr.aria-pressed]="c.label === 'client'" (click)="label(c, 'client')">Cliente</button>
              <button class="btn" [class.primary]="c.label === 'quote'" [attr.aria-pressed]="c.label === 'quote'" (click)="label(c, 'quote')">Preventivo</button>
              <button class="btn" [class.primary]="c.label === 'ignore'" [attr.aria-pressed]="c.label === 'ignore'" (click)="label(c, 'ignore')">Ignora</button>
              <button class="btn" (click)="handled(c, !c.handled)"><ri-icon [name]="c.handled ? 'undo' : 'check'" [size]="15" /> {{ c.handled ? 'Riapri' : 'Gestita' }}</button>
            </div>
            <div class="note">
              <input class="input" maxlength="500" placeholder="Promemoria (es. mandare il prezzo della tela blu)" aria-label="Promemoria" [ngModel]="note()" (ngModelChange)="note.set($event)" (keydown.enter)="saveNote(c)" />
              <button class="btn" (click)="saveNote(c)" [disabled]="note().trim() === c.note">Salva</button>
            </div>
          </div>
        } @else {
          <div class="empty">Scegli una chat per leggerla.</div>
        }
      </div>

      <details (toggle)="loadAccess($event)">
        <summary>Collega un assistente IA</summary>
        @if (access(); as a) {
          <div class="copy-row">Indirizzo: <code>{{ a.address }}</code><button class="btn small" (click)="copy(a.address, 'Indirizzo copiato')">Copia</button></div>
          <div class="copy-row">Codice di accesso: <code>{{ reveal() ? a.code : '••••••••••••' }}</code>
            <button class="btn small" (click)="reveal.set(!reveal())">{{ reveal() ? 'Nascondi' : 'Mostra' }}</button>
            <button class="btn small" (click)="copy(a.code, 'Codice copiato')">Copia</button></div>
          <ol>
            <li><b>ChatGPT</b> (dal sito): Plugin → «+» → «Add custom MCP server». Incolla l'indirizzo, accesso <b>OAuth</b>. Se il tuo piano non mostra questa voce, non è disponibile.</li>
            <li><b>Claude</b>: Impostazioni → Connettori → Aggiungi connettore personalizzato. Incolla l'indirizzo.</li>
            <li>Si apre una pagina del tuo servizio: inserisci il codice e premi «Consenti».</li>
          </ol>
          <p class="muted small">Il codice è come una password: scrivilo solo in quella pagina, mai in una chat. Assistenti collegati: {{ a.assistants }}.</p>
          <div class="actions"><button class="btn danger" (click)="disconnect()" [disabled]="!a.assistants">Scollega tutti gli assistenti</button></div>
        }
      </details>

      <div class="actions">
        <button class="btn" (click)="start(true)" [disabled]="running() || !s.node">Aggiorna il servizio</button>
        <button class="btn danger" (click)="start(false)" [disabled]="running() || !s.node">Spegni le chat</button>
      </div>
    }

    @if (job(); as j) {
      <pre aria-live="polite">{{ j.lines.join('\\n') }}</pre>
      @if (!j.done) { <p class="muted small">Ci vuole qualche minuto. Se si apre il browser, premi «Allow».</p> }
    }
  } @else {
    <p class="muted">Carico le chat…</p>
  }
</section>`,
})
export class ChatsComponent implements OnDestroy {
  private readonly engine = inject(EngineService);
  private readonly store = inject(Store);

  protected readonly filters = CHAT_FILTERS;
  protected readonly labels = LABEL_NAMES;
  protected readonly emptyText = EMPTY_TEXT;
  protected readonly name = userName;
  protected readonly preview = previewLine;
  protected readonly waiting = waitingText;
  protected readonly text = messageText;
  protected readonly platform = channelName;
  protected readonly prompt = TASK_PROMPT;
  protected readonly offset = signal(0);
  protected readonly channel = signal<Channel | 'all'>('all');
  protected readonly panel = signal<'ai' | 'fb' | null>(null);
  protected readonly pageId = signal('');
  protected readonly pageToken = signal('');
  protected readonly instructions = signal('');
  protected readonly reviewOnly = signal(true);
  protected readonly saving = signal(false);
  private editingRevision = '';
  private generation = 0;
  private request = 0;

  protected readonly screen = signal<ChatsScreen | null>(null);
  protected readonly filter = signal<ChatFilter>('to_reply');
  protected readonly open = signal<Chat | null>(null);
  protected readonly note = signal('');
  protected readonly access = signal<Access | null>(null);
  protected readonly reveal = signal(false);
  protected readonly job = signal<ChatsJob | null>(null);
  protected readonly busy = signal(false);

  private readonly talk = viewChild<ElementRef<HTMLElement>>('talk');
  private following: ReturnType<typeof setInterval> | null = null;
  private readonly reloading = setInterval(() => {
    if (document.visibilityState === 'visible' && !this.running()) void this.reload();
  }, RELOAD_MS);

  constructor() {
    // Each account has its own chats.
    effect(() => {
      this.store.hello()?.account_id;
      untracked(() => {
        this.generation++;
        this.panel.set(null);
        this.pageToken.set('');
        this.pageId.set('');
        this.instructions.set('');
        this.reveal.set(false);
        this.filter.set('to_reply');
        this.offset.set(0);
        this.channel.set('all');
        this.screen.set(null);
        this.open.set(null);
        this.access.set(null);
        void this.load();
      });
    });
    // A conversation opens on its latest message.
    afterRenderEffect(() => {
      this.open();
      const talk = this.talk()?.nativeElement;
      if (talk) talk.scrollTop = talk.scrollHeight;
    });
  }

  ngOnDestroy(): void {
    clearInterval(this.reloading);
    if (this.following) clearInterval(this.following);
  }

  protected running(): boolean {
    const job = this.job();
    return !!job && !job.done;
  }

  protected when(stamp: string | null | undefined): string {
    return shortWhen(stamp, this.screen()?.now);
  }

  protected toggle(which: 'ai' | 'fb'): void {
    this.pageToken.set('');
    if (this.panel() === which) {
      this.panel.set(null);
      return;
    }
    const cfg = this.screen()?.settings;
    this.editingRevision = cfg?.revision || '';
    this.instructions.set(cfg?.instructions || '');
    this.reviewOnly.set(cfg?.revision ? cfg.review_only : true);
    this.pageId.set(this.screen()?.messenger?.page_id || '');
    this.panel.set(which);
  }

  protected async saveSettings(): Promise<void> {
    const generation = this.generation;
    this.saving.set(true);
    try {
      const saved = await this.engine.call<ReplySettings>('inbox_reply_settings', {
        instructions: this.instructions(), revision: this.editingRevision, review_only: this.reviewOnly(),
      });
      if (generation !== this.generation) return;
      this.editingRevision = saved.revision;
      this.instructions.set(saved.instructions);
      this.store.toast('ok', 'Istruzioni salvate per le prossime bozze');
      await this.reload();
    } catch (error) {
      this.fail(error);
    } finally {
      this.saving.set(false);
    }
  }

  protected async connectPage(disconnect: boolean): Promise<void> {
    const generation = this.generation;
    const messenger = disconnect ? { disconnect: true } : { page_id: this.pageId().trim(), token: this.pageToken().trim() };
    const ok = disconnect
      ? await this.store.ask('Scollegare Messenger?', 'Verranno cancellate le copie delle chat della Pagina, le relative bozze, le note e le etichette.', 'Scollega', true)
      : await this.store.ask('Collegare la Pagina a Messenger?', 'Le chat della Pagina saranno visibili in Repertica e a tutti gli assistenti collegati a questo account.', 'Collega');
    if (!ok || generation !== this.generation) return;
    this.pageToken.set('');
    this.panel.set(null);
    await this.start(true, messenger);
  }

  protected show(filter: ChatFilter, offset = 0): void {
    this.offset.set(Math.max(offset, 0));
    this.filter.set(filter);
    this.open.set(null);
    void this.load();
  }

  private async load(): Promise<void> {
    const asked = this.filter();
    const id = ++this.request;
    try {
      const found = await this.engine.call<ChatsScreen>('inbox', { filter_name: asked, offset: this.offset(), channel: this.channel() });
      if (id !== this.request) return;
      if (found.total !== undefined && this.offset() && this.offset() >= found.total) {
        this.show(asked, this.offset() - 30);
        return;
      }
      this.screen.set(found);
      if (found.job) {
        this.job.set(found.job);
        if (!found.job.done && !this.following) this.follow();
      }
    } catch (error) {
      this.fail(error);
    }
  }

  /** The list and the open conversation together. */
  protected async reload(): Promise<void> {
    await this.load();
    const current = this.open();
    if (current) await this.read(current.id);
  }

  protected async refresh(): Promise<void> {
    this.busy.set(true);
    try {
      await this.engine.call('inbox_refresh');
      await this.reload();
    } catch (error) {
      this.fail(error);
    } finally {
      this.busy.set(false);
    }
  }

  protected pick(chat: Chat): void {
    this.open.set(chat);
    this.note.set(chat.note);
    void this.read(chat.id);
  }

  /** The list carries only the last line: the whole conversation is asked for when it is opened. */
  private async read(id: string): Promise<void> {
    const generation = this.generation;
    try {
      const { chat } = await this.engine.call<{ chat: Chat }>('inbox_chat', { chat_id: id });
      const before = this.open();
      if (before?.id !== id || generation !== this.generation) return;
      const typing = this.note() !== before.note;         // never overwrite a reminder being written
      this.open.set(chat);
      if (!typing) this.note.set(chat.note);
    } catch (error) {
      this.fail(error);
    }
  }

  protected label(chat: Chat, label: ChatLabel): void {
    void this.mark(chat, { label: chat.label === label ? 'none' : label });
  }

  protected handled(chat: Chat, handled: boolean): void {
    void this.mark(chat, { handled });
  }

  protected saveNote(chat: Chat): void {
    void this.mark(chat, { note: this.note().trim() });
  }

  private async mark(chat: Chat, changes: Record<string, unknown>): Promise<void> {
    try {
      await this.engine.call('inbox_mark', { chat_id: chat.id, ...changes });
      await this.load();
      await this.read(chat.id);
    } catch (error) {
      this.fail(error);
    }
  }

  protected async loadAccess(event: Event): Promise<void> {
    if (!(event.target as HTMLDetailsElement).open) {
      this.reveal.set(false);
      return;
    }
    try {
      this.access.set(await this.engine.call<Access>('inbox_access'));
    } catch (error) {
      this.fail(error);
    }
  }

  protected async disconnect(): Promise<void> {
    if (!await this.store.ask('Scollegare gli assistenti?', 'Nessun assistente potrà più leggere le chat finché non lo ricolleghi con il codice.', 'Scollega', true)) return;
    try {
      const { assistants } = await this.engine.call<{ assistants: number }>('inbox_disconnect');
      this.access.update(a => a && { ...a, assistants });
      this.store.toast('ok', 'Assistenti scollegati');
    } catch (error) {
      this.fail(error);
    }
  }

  protected async start(on: boolean, messenger?: object): Promise<void> {
    if (!on && !await this.store.ask('Spegnere le chat?', 'La copia delle chat, le bozze, le istruzioni, le etichette e le note vengono cancellate e gli assistenti scollegati. Su Meta non cambia nulla.', 'Spegni le chat', true)) return;
    try {
      this.job.set(await this.engine.call<ChatsJob>('inbox_start', { on, messenger }));
      this.follow();
    } catch (error) {
      this.fail(error);
    }
  }

  private follow(): void {
    if (this.following) clearInterval(this.following);
    this.following = setInterval(async () => {
      try {
        const job = await this.engine.call<ChatsJob | null>('inbox_job');
        this.job.set(job);
        if (!job || job.done) {
          clearInterval(this.following!);
          this.following = null;
          this.open.set(null);
          this.access.set(null);
          this.panel.set(null);
          this.pageToken.set('');
          this.channel.set('all');
          this.offset.set(0);
          this.filter.set('to_reply');
          await this.load();
        }
      } catch {
        // The engine is busy for a moment: the next tick asks again.
      }
    }, 2000);
  }

  protected async copy(value: string, done: string): Promise<void> {
    try {
      await navigator.clipboard.writeText(value);
      this.store.toast('ok', done);
    } catch {
      this.store.toast('bad', 'Non sono riuscito a copiare: selezionalo e copialo a mano');
    }
  }

  private fail(error: unknown): void {
    this.store.toast('bad', toEngineError(error).message);
  }
}
