import {
  ChangeDetectionStrategy, Component, ElementRef, OnDestroy, afterRenderEffect, effect, inject, signal, untracked, viewChild,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  CHAT_FILTERS, EMPTY_TEXT, LABEL_NAMES, Chat, ChatFilter, ChatLabel, ChatsJob, ChatsScreen,
  messageText, previewLine, shortWhen, userName, waitingText,
} from './chats';
import { EngineService, toEngineError } from './engine.service';
import { Store } from './store.service';
import { IconComponent } from './ui';

interface Access { address: string; code: string; assistants: number }

const RELOAD_MS = 120_000;

/** "Chat": who wrote on Instagram and is waiting. It reads and marks; nothing can be sent from here. */
@Component({
  selector: 'ri-chats',
  standalone: true,
  imports: [FormsModule, IconComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: [`
    .head-row { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
    .head-row h1 { flex: 1; }
    .cols { display: grid; grid-template-columns: minmax(240px, 360px) minmax(0, 1fr); gap: 16px; align-items: start; }
    .cols > .card { position: sticky; top: 0; }
    @media (max-width: 860px) { .cols { grid-template-columns: 1fr; } .cols > .card { position: static; } }
    .list { list-style: none; margin: 0; padding: 0; display: grid; gap: 6px; }
    .item { width: 100%; text-align: left; background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 9px 12px; cursor: pointer; display: grid; gap: 2px; }
    .item:hover { border-color: #cdbfa5; }
    .item.on { border-color: var(--terracotta); box-shadow: 0 0 0 2px rgba(168, 94, 73, .22); }
    .top { display: flex; gap: 8px; align-items: center; }
    .top strong { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .line { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .talk { display: grid; gap: 8px; max-height: 52vh; overflow: auto; padding: 4px 2px; }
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
        <span class="muted small">{{ screen()?.updated_at ? 'Lette ' + when(screen()?.updated_at) : 'Non ancora lette' }}</span>
        <button class="btn" (click)="refresh()" [disabled]="busy()"><ri-icon name="refresh" [size]="15" /> {{ busy() ? 'Leggo…' : 'Aggiorna' }}</button>
      }
    </div>
    <p class="muted">Chi ti ha scritto su Instagram e sta aspettando. Da qui non si invia nulla: rispondi da Instagram.</p>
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
      @if (s.complete === false) { <p class="alert info">Sto ancora copiando le chat: le altre arrivano nei prossimi minuti.</p> }

      <div class="filters" role="group" aria-label="Elenco">
        @for (f of filters; track f[0]) {
          <button class="filter" [class.on]="filter() === f[0]" [attr.aria-pressed]="filter() === f[0]" (click)="show(f[0])">{{ f[1] }}@if (s.counts) {<b>{{ s.counts[f[0]] }}</b>}</button>
        }
      </div>

      <div class="cols">
        <ul class="list">
          @for (c of s.chats ?? []; track c.id) {
            <li>
              <button class="item" [class.on]="open()?.id === c.id" (click)="pick(c)">
                <span class="top"><strong>{{ name(c) }}</strong>
                  @if (c.label !== 'none') { <span class="chip" [class]="c.label === 'quote' ? 'tone-warn' : c.label === 'client' ? 'tone-ok' : 'tone-muted'">{{ labels[c.label] }}</span> }
                  <span class="muted small">{{ when(c.last_message_at) }}</span></span>
                <span class="line small">{{ preview(c) }}</span>
                @if (c.waiting) { <span class="muted small">Aspetta {{ waiting(c.waiting_hours) }}</span> }
              </button>
            </li>
          } @empty {
            <li class="empty">{{ emptyText[filter()] }}</li>
          }
          @if ((s.total ?? 0) > (s.chats?.length ?? 0)) {
            <li class="muted small">Ne vedi {{ s.chats?.length }} di {{ s.total }}: segna come gestite quelle concluse per vedere le altre.</li>
          }
        </ul>

        @if (open(); as c) {
          <div class="card">
            <h2>{{ name(c) }}
              @if (c.profile_url) { <button class="btn small" (click)="copy(c.profile_url, 'Indirizzo del profilo copiato')">Copia il link al profilo</button> }</h2>
            @if (c.unreadable) {
              <p class="alert info">Instagram non permette di leggere questa conversazione da fuori: aprila nell'app di Instagram.</p>
            }
            <div class="talk" #talk>
              @for (m of c.messages; track $index) {
                <div class="bubble" [class.me]="m.from === 'me'" [class.quiet]="m.kind !== 'text' && m.kind !== 'reaction'">{{ text(m) }}<time>{{ when(m.at) }}</time></div>
              }
            </div>
            @if (c.reply_window_until) { <p class="muted small">Instagram lascia rispondere liberamente fino a {{ when(c.reply_window_until) }}.</p> }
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

  protected show(filter: ChatFilter): void {
    this.filter.set(filter);
    this.open.set(null);
    void this.load();
  }

  private async load(): Promise<void> {
    const asked = this.filter();
    try {
      const found = await this.engine.call<ChatsScreen>('inbox', { filter_name: asked });
      if (asked !== this.filter()) return;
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
  private async reload(): Promise<void> {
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
    try {
      const { chat } = await this.engine.call<{ chat: Chat }>('inbox_chat', { chat_id: id });
      const before = this.open();
      if (before?.id !== id) return;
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

  protected async start(on: boolean): Promise<void> {
    if (!on && !await this.store.ask('Spegnere le chat?', 'Le chat copiate, le etichette e le note vengono cancellate e gli assistenti scollegati. Su Instagram non cambia nulla.', 'Spegni le chat', true)) return;
    try {
      this.job.set(await this.engine.call<ChatsJob>('inbox_start', { on }));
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
