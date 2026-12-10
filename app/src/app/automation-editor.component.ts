import {
  ChangeDetectionStrategy, Component, DestroyRef, ElementRef, computed, effect, inject, signal, untracked, viewChild,
} from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  EditorModel, blankModel, canActivate, clock, dayOf, dmBytes, eventLook, formOf, insertVariable, isMediaId, mediaFor,
  mediaInUse, mediaTitle, modeHint, modelOf, sameContent, sameModel, sortEvents, stamp, statusLook, stepsLine, unknownVariables,
} from './automations';
import type { AutomationEvent, AutomationSimulation, MediaOption } from './models';
import { Store } from './store.service';
import { IconComponent } from './ui';

const MANUAL = '__manual__';
/** Until the engine has answered: the same numbers it will send (src/repertica_instagram/automations.py). */
const DEFAULT_LIMITS = { name: 80, keyword: 80, keywords: 30, dm_bytes: 1000, reply_chars: 300, variants: 10, echo: 200, max_per_hour: 750 };
const KEYWORDS_EXAMPLE = 'info\nlink\nprezzo';
const DM_EXAMPLE = 'Ciao {{username}}! Ecco il link che mi hai chiesto: {{link}}';
const REPLY_EXAMPLE = 'Ti ho scritto in privato!\nControlla i messaggi, ti ho mandato il link';
const DEDUPE_HINTS: Record<string, string> = {
  ONCE_PER_USER: 'Chi scrive più commenti riceve il messaggio una volta sola.',
  ONCE_PER_COMMENT: 'Ogni commento che scatta riceve il messaggio. Attenzione: scrivere più volte alla stessa persona può sembrare spam.',
};

/** One automation: what it listens to, what it answers, a try-out, the owner's go-ahead, and what it has done. */
@Component({
  selector: 'ri-automation-editor',
  standalone: true,
  imports: [FormsModule, IconComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
<section class="page auto-edit">
  <header class="page-head">
    <button class="link back" (click)="store.closeAutomation()"><ri-icon name="left" [size]="16" /> Tutte le automazioni</button>
    <div class="title-row">
      <h1>{{ saved()?.name || 'Nuova automazione' }}</h1>
      @if (saved()) { <span class="chip" [class]="'tone-' + look().tone" [attr.title]="look().hint">{{ look().label }}</span> }
    </div>
    @if (saved()) { <p class="muted">{{ look().hint }}</p> }
    @else { <p class="muted">Si salva come bozza: non risponde a nessuno finché non la attivi tu, scrivendo la frase di conferma.</p> }
  </header>

  @if (attention() > 0) {
    <p class="alert bad"><ri-icon name="alert" [size]="16" />
      {{ attention() === 1 ? '1 messaggio da controllare' : attention() + ' messaggi da controllare' }}.
      <button class="link" (click)="toHistory()">Vai alla storia</button></p>
  }

  @if (store.automationRef() !== 'new' && !saved()) {
    <p class="muted">Carico l'automazione…</p>
  } @else {
  <div class="auto-grid">
    <div class="auto-form">

      <section class="card">
        <h2>1. Cosa ascolta</h2>
        <label class="field">Nome <span class="muted small">(lo vedi solo tu)</span>
          <input class="input" [ngModel]="model().name" (ngModelChange)="set('name', $event)" maxlength="80" placeholder="Es. Link all'asta" aria-label="Nome dell'automazione" />
        </label>
        <label class="field">Post o reel
          <select class="input" [ngModel]="mediaChoice()" (ngModelChange)="chooseMedia($event)" aria-label="Post o reel a cui rispondere">
            <option value="">Scegli il post o il reel…</option>
            @for (option of mediaOptions(); track option.media_id) {
              <option [value]="option.media_id">{{ title(option) }}</option>
            }
            <option [value]="manual">Un altro post (scrivo il codice)…</option>
          </select>
        </label>
        @if (showManual()) {
          <label class="field">Codice numerico del post
            <input class="input" [ngModel]="model().media_id" (ngModelChange)="set('media_id', $event); set('media_label', ''); set('media_permalink', '')" inputmode="numeric" placeholder="17900000000000000" aria-label="Codice del post" />
            @if (model().media_id && !validMedia()) { <span class="small bad-text">Il codice è fatto solo di cifre (almeno 5).</span> }
          </label>
        }
        @if (chosenInUse(); as other) {
          <p class="alert warn"><ri-icon name="alert" [size]="16" /> Su questo post lavora già «{{ other }}»: ne può funzionare una sola. Per attivare questa dovrai prima metterla in pausa o eliminarla.</p>
        }
        <p class="muted small">
          L'elenco arriva da Instagram, ogni ora circa, e dai post pubblicati da qui.
          @if (engine(); as e) {
            @if (e.catalog_requested) { Elenco richiesto: arriva entro 5 minuti. }
            @else if (e.catalog_at) { Ultimo aggiornamento: {{ clock(e.catalog_at) }}. }
          }
          <button class="link" (click)="refreshMedia()" [disabled]="store.working()">Aggiorna l'elenco</button>
        </p>
      </section>

      <section class="card">
        <h2>2. Quando risponde</h2>
        <label class="field">Come confrontare i commenti
          <select class="input" [ngModel]="model().match_mode" (ngModelChange)="set('match_mode', $event)" aria-label="Come confrontare i commenti">
            @for (mode of screen()?.modes ?? []; track mode.value) { <option [value]="mode.value">{{ mode.label }}</option> }
          </select>
        </label>
        <p class="muted small">{{ modeText() }}</p>
        <label class="field">Parole o frasi <span class="muted small">(una per riga)</span>
          <textarea class="input area" rows="4" [ngModel]="model().keywords" (ngModelChange)="set('keywords', $event)" [placeholder]="keywordsExample" spellcheck="false" aria-label="Parole che fanno partire la risposta"></textarea>
        </label>
        <div class="counters"><span [class.over]="keywordCount() > (limits().keywords)">{{ keywordCount() }} / {{ limits().keywords }} parole</span></div>
      </section>

      <section class="card">
        <h2>3. Messaggio privato (DM)</h2>
        <p class="muted small">Parte come risposta privata al commento: la persona lo trova nei messaggi di Instagram. Una sola volta per commento.</p>
        <label class="field">Testo
          <textarea #dmBox class="input area" rows="6" [ngModel]="model().dm_text" (ngModelChange)="set('dm_text', $event)" [placeholder]="dmExample" aria-label="Testo del messaggio privato"></textarea>
        </label>
        <div class="vars" role="group" aria-label="Inserisci una variabile nel messaggio">
          <span class="muted small">Inserisci:</span>
          @for (name of dmNames(); track name) {
            <button class="var" type="button" (click)="insert('dm_text', name)" [title]="varHint(name)">{{ token(name) }}</button>
          }
        </div>
        <div class="counters">
          <span [class.over]="dmSize() > dmLimit()">{{ dmSize() }} / {{ dmLimit() }} byte</span>
          <span class="muted">Le variabili (nome, commento…) si riempiono al momento: la prova qui accanto mostra il testo vero.</span>
        </div>
        @if (unknownDm().length) { <p class="alert bad"><ri-icon name="alert" [size]="16" /> Variabili che non esistono: {{ unknownDm().join(', ') }}</p> }
        <div class="two-fields">
          <label class="field">Link da inviare <span class="muted small">(facoltativo)</span>
            <input class="input" [ngModel]="model().destination_url" (ngModelChange)="set('destination_url', $event)" placeholder="https://repertica.com/asta" inputmode="url" spellcheck="false" aria-label="Link da inviare" />
          </label>
          <label class="field">Titolo del link <span class="muted small">(facoltativo)</span>
            <input class="input" [ngModel]="model().destination_title" (ngModelChange)="set('destination_title', $event)" maxlength="100" placeholder="Asta di dicembre" aria-label="Titolo del link" />
          </label>
        </div>
      </section>

      <section class="card">
        <h2>4. Risposta pubblica</h2>
        <label class="check"><input type="checkbox" [ngModel]="model().reply_enabled" (ngModelChange)="set('reply_enabled', $event)" />
          Rispondi anche sotto il commento (dopo che il messaggio privato è partito)</label>
        @if (model().reply_enabled) {
          <label class="field">Risposte <span class="muted small">(una per riga: le usa a rotazione)</span>
            <textarea #replyBox class="input area" rows="4" [ngModel]="model().reply_variants" (ngModelChange)="set('reply_variants', $event)" [placeholder]="replyExample" aria-label="Risposte pubbliche"></textarea>
          </label>
          <div class="vars" role="group" aria-label="Inserisci una variabile nella risposta">
            <span class="muted small">Inserisci:</span>
            @for (name of replyNames(); track name) {
              <button class="var" type="button" (click)="insert('reply_variants', name)" [title]="varHint(name)">{{ token(name) }}</button>
            }
          </div>
          <p class="muted small">Con più risposte non ripete la stessa finché ne ha altre da usare, così non sembra un robot. Al massimo {{ limits().reply_chars }} caratteri ciascuna.</p>
          @if (unknownReply().length) { <p class="alert bad"><ri-icon name="alert" [size]="16" /> Nelle risposte pubbliche non si possono usare: {{ unknownReply().join(', ') }}</p> }
        }
      </section>

      <section class="card">
        <h2>5. Regole</h2>
        <label class="field">A chi risponde
          <select class="input" [ngModel]="model().dedupe_mode" (ngModelChange)="set('dedupe_mode', $event)" aria-label="A chi risponde">
            @for (mode of screen()?.dedupe_modes ?? []; track mode.value) { <option [value]="mode.value">{{ mode.label }}</option> }
          </select>
        </label>
        <p class="muted small">{{ dedupeText() }}</p>
        <div class="two-fields">
          <label class="field">Da quando <span class="muted small">(vuoto: subito)</span>
            <input class="input" type="datetime-local" [ngModel]="model().starts_at" (ngModelChange)="set('starts_at', $event)" aria-label="Data e ora di inizio" />
          </label>
          <label class="field">Fino a quando <span class="muted small">(vuoto: finché non la fermi)</span>
            <input class="input" type="datetime-local" [ngModel]="model().ends_at" (ngModelChange)="set('ends_at', $event)" aria-label="Data e ora di fine" />
          </label>
        </div>
        <p class="muted small">Orari nel fuso {{ screen()?.timezone }}.</p>
        <label class="check"><input type="checkbox" [ngModel]="model().include_existing" (ngModelChange)="set('include_existing', $event)" />
          Rispondi anche ai commenti già scritti negli ultimi 7 giorni</label>
        @if (model().include_existing) {
          <p class="alert warn"><ri-icon name="alert" [size]="16" /> Chi ha già commentato con quelle parole riceverà il messaggio appena attivi l'automazione. Di norma conviene lasciare spento: risponde solo ai commenti nuovi.</p>
        } @else {
          <p class="muted small">Di norma risponde solo ai commenti scritti dopo l'attivazione.</p>
        }
      </section>

      @if (showProblems() && problems().length) {
        <div class="alert warn stack"><ri-icon name="alert" [size]="16" />
          <div><b>Per salvare manca:</b>
            <ul class="blockers soft">@for (p of problems(); track p) { <li>{{ p }}</li> }</ul></div>
        </div>
      }
      @for (w of simulation()?.warnings ?? []; track w) { <p class="alert info"><ri-icon name="alert" [size]="16" /> {{ w }}</p> }

      @if (stopsWhenSaved()) {
        <p class="alert warn"><ri-icon name="alert" [size]="16" /> Salvando questi cambiamenti l'automazione torna in <b>bozza</b> e smette di rispondere finché non la riattivi. I messaggi che aspettavano di partire vengono scartati.</p>
      }
      <div class="actions">
        <button class="btn primary big" (click)="save()" [disabled]="!canSave()">{{ saved() ? 'Salva le modifiche' : 'Salva come bozza' }}</button>
        @if (saved() && dirty()) { <button class="btn" (click)="discard()" [disabled]="store.working()">Annulla le modifiche</button> }
        @if (saved()?.can_delete) { <button class="btn danger" (click)="remove()" [disabled]="store.working()">Elimina</button> }
        @if (saved()?.can_pause) { <button class="btn" (click)="pause()" [disabled]="store.working() || dirty()">Metti in pausa</button> }
        @if (saved()?.can_resume) { <button class="btn primary" (click)="resume()" [disabled]="store.working() || dirty()">Riprendi</button> }
      </div>
    </div>

    <aside class="auto-side">
      <section class="card sim">
        <h2>Prova</h2>
        <p class="muted small">Scrivi un commento d'esempio per vedere cosa succederebbe. Non invia nulla a nessuno.</p>
        <label class="field">Commento
          <input class="input" [ngModel]="testComment()" (ngModelChange)="testComment.set($event)" [placeholder]="samplePlaceholder()" aria-label="Commento d'esempio" />
        </label>
        <label class="field">Nome utente
          <input class="input" [ngModel]="testUser()" (ngModelChange)="testUser.set($event)" placeholder="mario.rossi" aria-label="Nome utente d'esempio" />
        </label>
        @if (simulation(); as sim) {
          <p class="verdict">
            @if (sim.match.matched) { <span class="chip tone-ok">Scatta</span> per «{{ sim.match.keyword }}» }
            @else { <span class="chip tone-muted">Non scatta</span>
              @if (sim.match.missing_keywords.length) { mancano: {{ sim.match.missing_keywords.join(', ') }} } }
          </p>
          @if (sim.dm) {
            <h3>Messaggio privato</h3>
            @if (dmText(sim); as text) {
              <div class="bubble dm">{{ text }}</div>
              <p class="muted small">{{ dmBytesOf(sim) }} / {{ dmLimit() }} byte</p>
            } @else {
              <p class="alert bad"><ri-icon name="alert" [size]="16" /> {{ dmProblem(sim) }}</p>
            }
          }
          @if (sim.replies.length) {
            <h3>Risposte pubbliche</h3>
            @for (reply of sim.replies; track $index) {
              @if (reply) { <div class="bubble pub"><b>&#64;{{ account() }}</b> {{ reply }}</div> }
              @else { <p class="alert bad"><ri-icon name="alert" [size]="16" /> Questa risposta non si può comporre con i dati del commento: non verrebbe inviata.</p> }
            }
          }
        } @else {
          <p class="muted small">Compila i campi: qui compare l'anteprima.</p>
        }
      </section>

      @if (saved(); as s) {
        @if (s.status === 'draft') {
          <section class="card activate">
            <h2>Attiva</h2>
            @if (dirty()) {
              <p class="alert warn"><ri-icon name="alert" [size]="16" /> Hai modifiche non salvate: salvale prima, così attivi esattamente ciò che vedi.</p>
            } @else if (s.problems.length) {
              <p><b>Non si può ancora attivare:</b></p>
              <ul class="blockers">@for (p of s.problems; track p) { <li>{{ p }}</li> }</ul>
            } @else {
              <p>Attivandola, controllo regolarmente i commenti di <b>{{ s.media_label || 'questo post' }}</b>.</p>
              <ul class="plain-list tidy">
                <li>A chi scrive {{ keywordSummary() }} mando il messaggio privato@if (s.reply_enabled) { e rispondo sotto il commento}.</li>
                <li>Rispondo ai commenti scritti da ora@if (s.include_existing) { <b>e anche a quelli degli ultimi 7 giorni</b>}.</li>
                <li>Al massimo {{ engine()?.max_per_hour ?? 100 }} messaggi all'ora in tutto.</li>
              </ul>
              @if (!engine()?.meta_ready) { <p class="alert bad"><ri-icon name="alert" [size]="16" /> Instagram non risulta collegato: non si può attivare.</p> }
              <div class="approve-row">
                <label class="grow">Per attivare scrivi <code>{{ s.phrase }}</code>
                  <input class="input" [ngModel]="phrase()" (ngModelChange)="phrase.set($event)" (keydown.enter)="activate()" autocomplete="off" spellcheck="false" [placeholder]="s.phrase" aria-label="Frase di attivazione" />
                </label>
                <button class="btn primary big" (click)="activate()" [disabled]="!activatable()">Attiva</button>
              </div>
            }
          </section>
        } @else {
          <section class="card">
            <h2>Stato</h2>
            <p class="status-line"><span class="chip" [class]="'tone-' + look().tone">{{ look().label }}</span> {{ look().hint }}</p>
            @if (s.activated_at) { <p class="muted small">Attivata: {{ stampOf(s.activated_at) }}</p> }
            @if (s.last_polled_at) { <p class="muted small">Ultima lettura dei commenti: {{ stampOf(s.last_polled_at) }}</p> }
            @if (s.last_poll_error) { <p class="alert bad"><ri-icon name="alert" [size]="16" /> Non riesco a leggere i commenti: {{ s.last_poll_error }}</p> }
          </section>
        }
      }
    </aside>
  </div>

  @if (saved()) {
    <section class="card" id="storia">
      <h2>Storia @if (events().length) { <span class="muted small">{{ events().length === 1 ? 'un commento gestito' : 'gli ultimi ' + events().length + ' commenti gestiti' }}</span> }</h2>
      @if (events().length) {
        <ul class="events">
          @for (event of events(); track event.id) {
            <li class="event">
              <div class="when"><b>{{ clock(event.comment_at ?? event.created_at) }}</b><span>{{ day(event.comment_at ?? event.created_at) }}</span></div>
              <div class="what">
                <strong>&#64;{{ event.username || 'sconosciuto' }}</strong>
                <span class="muted" [attr.title]="event.comment_text">{{ event.comment_text || '(testo cancellato dopo 90 giorni)' }}</span>
              </div>
              <div class="outcome">
                <span class="chip" [class]="'tone-' + eventLook(event).tone" [attr.title]="eventLook(event).hint">{{ eventLook(event).label }}</span>
                @if (steps(event); as line) { <span class="muted small">{{ line }}</span> }
                @if (event.reason_text) { <span class="small">{{ event.reason_text }}</span> }
                @if (event.detail) { <span class="muted small">{{ event.detail }}</span> }
                @if (event.state === 'queued' && event.next_attempt_at) { <span class="muted small">Riprova alle {{ clock(event.next_attempt_at) }}</span> }
              </div>
              <div class="row-actions">
                @if (event.can_retry) { <button class="btn small" (click)="store.decideEvent(event, 'retry')" [disabled]="store.working()">Riprova</button> }
                @if (event.can_dismiss) { <button class="btn small ghost" (click)="store.decideEvent(event, 'dismiss')" [disabled]="store.working()">Metti da parte</button> }
              </div>
            </li>
          }
        </ul>
      } @else {
        <p class="muted">Ancora nessun commento gestito.</p>
      }
    </section>
  }
  }
</section>`,
})
export class AutomationEditorComponent {
  private readonly destroyRef = inject(DestroyRef);
  protected readonly store = inject(Store);
  protected readonly screen = this.store.automations;
  protected readonly engine = computed(() => this.screen()?.engine ?? null);
  protected readonly dmBox = viewChild<ElementRef<HTMLTextAreaElement>>('dmBox');
  protected readonly replyBox = viewChild<ElementRef<HTMLTextAreaElement>>('replyBox');

  protected readonly manual = MANUAL;
  protected readonly keywordsExample = KEYWORDS_EXAMPLE;
  protected readonly dmExample = DM_EXAMPLE;
  protected readonly replyExample = REPLY_EXAMPLE;
  protected readonly eventLook = eventLook;

  protected readonly model = signal<EditorModel>(blankModel());
  protected readonly phrase = signal('');
  protected readonly testComment = signal('');
  protected readonly testUser = signal('');
  protected readonly simulation = signal<AutomationSimulation | null>(null);
  protected readonly manualMedia = signal(false);

  protected readonly saved = computed(() => this.store.automationDetail()?.item ?? null);
  protected readonly events = computed<AutomationEvent[]>(() => sortEvents(this.store.automationDetail()?.events ?? []));
  protected readonly look = computed(() => statusLook(this.saved()?.status ?? 'draft', this.engine()?.paused === true));
  protected readonly attention = computed(() => {
    const counts = this.saved()?.counts;
    return counts ? counts.failed + counts.uncertain : 0;
  });
  protected readonly account = computed(() => this.screen()?.account ?? 'tuoaccount');
  protected readonly timezone = computed(() => this.screen()?.timezone ?? 'Europe/Rome');
  protected readonly limits = computed(() => this.screen()?.limits ?? DEFAULT_LIMITS);
  protected readonly dmLimit = computed(() => this.limits().dm_bytes);
  protected readonly dmNames = computed(() => this.screen()?.placeholders.dm ?? []);
  protected readonly replyNames = computed(() => this.screen()?.placeholders.reply ?? []);

  /** What the owner changed since the engine last said: for a new automation, anything at all. */
  protected readonly dirty = computed(() => {
    const saved = this.saved();
    return saved ? !sameModel(this.model(), modelOf(saved)) : !sameModel(this.model(), blankModel());
  });
  /** A running automation whose confirmed content is being changed goes back to draft when saved. */
  protected readonly stopsWhenSaved = computed(() => {
    const saved = this.saved();
    return !!saved && ['active', 'scheduled', 'paused'].includes(saved.status) && !sameContent(this.model(), modelOf(saved));
  });
  protected readonly problems = computed(() => this.simulation()?.problems ?? []);
  protected readonly showProblems = computed(() => !!this.saved() || this.dirty());
  protected readonly canSave = computed(() =>
    !this.store.working() && this.dirty() && !!this.model().name.trim() && !(this.simulation()?.problems.length));
  protected readonly activatable = computed(() => {
    const saved = this.saved();
    return !!saved && !!this.engine()?.meta_ready && canActivate(saved, this.phrase(), this.dirty(), this.store.working());
  });

  protected readonly mediaOptions = computed<MediaOption[]>(() => {
    const options = this.screen()?.media ?? [];
    const current = this.model();
    const extra = current.media_id && !this.manualMedia() ? mediaFor(options, current.media_id, current.media_label, current.media_permalink) : null;
    return extra && !options.some(option => option.media_id === extra.media_id) ? [extra, ...options] : options;
  });
  protected readonly inUse = computed(() => mediaInUse(this.screen()?.items ?? [], this.saved()?.id ?? null));
  protected readonly chosenInUse = computed<string | null>(() => this.inUse()[this.model().media_id] ?? null);
  protected readonly mediaChoice = computed(() => (this.manualMedia() ? MANUAL : this.model().media_id));
  protected readonly showManual = computed(() => this.manualMedia());
  protected readonly validMedia = computed(() => isMediaId(this.model().media_id));
  protected readonly keywordCount = computed(() => formOf(this.model()).keywords.length);
  protected readonly dmSize = computed(() => dmBytes(this.model().dm_text));
  protected readonly unknownDm = computed(() => unknownVariables(this.model().dm_text, this.dmNames()));
  protected readonly unknownReply = computed(() => unknownVariables(this.model().reply_variants, this.replyNames()));
  protected readonly modeText = computed(() => modeHint(this.model().match_mode));
  protected readonly dedupeText = computed(() => DEDUPE_HINTS[this.model().dedupe_mode] ?? '');
  protected readonly samplePlaceholder = computed(() => formOf(this.model()).keywords[0] ?? 'info');

  private lastId = '';
  private synced: EditorModel = blankModel();
  private simTimer: ReturnType<typeof setTimeout> | null = null;
  private simSeq = 0;

  constructor() {
    effect(() => {
      const ref = this.store.automationRef();
      const item = this.store.automationDetail()?.item ?? null;
      untracked(() => {
        if (ref === 'new') {
          if (this.lastId !== 'new') {
            this.lastId = 'new';
            this.reset(blankModel());
          }
          return;
        }
        if (!item) {
          if (!ref) this.lastId = '';
          return;
        }
        const fresh = modelOf(item);
        if (item.id !== this.lastId) {
          this.lastId = item.id;
          this.reset(fresh);
        } else if (sameModel(this.model(), this.synced)) {
          this.model.set(fresh);                    // the engine re-read it and the owner has typed nothing since: take it
        }
        this.synced = fresh;
      });
    });
    effect(() => {
      const model = this.model();
      const comment = this.testComment();
      const user = this.testUser();
      untracked(() => this.scheduleSimulation(model, comment, user));
    });
    this.destroyRef.onDestroy(() => {
      if (this.simTimer) clearTimeout(this.simTimer);
      this.simSeq += 1;
    });
  }

  private reset(model: EditorModel): void {
    this.model.set(model);
    this.synced = model;
    this.phrase.set('');
    this.simulation.set(null);
    const options = this.screen()?.media ?? [];
    this.manualMedia.set(!!model.media_id && !options.some(option => option.media_id === model.media_id) && !model.media_label);
  }

  private scheduleSimulation(model: EditorModel, comment: string, user: string): void {
    if (this.simTimer) clearTimeout(this.simTimer);
    this.simTimer = setTimeout(() => void this.simulate(model, comment, user), 350);
  }

  private async simulate(model: EditorModel, comment: string, user: string): Promise<void> {
    const seq = ++this.simSeq;
    const result = await this.store.simulateAutomation(formOf(model), comment, user);
    if (seq === this.simSeq) this.simulation.set(result);
  }

  protected set<K extends keyof EditorModel>(key: K, value: EditorModel[K]): void {
    this.model.update(model => ({ ...model, [key]: value }));
  }

  protected token(name: string): string {
    return '{{' + name + '}}';
  }

  protected varHint(name: string): string {
    const hints: Record<string, string> = {
      username: 'Il nome utente di chi ha commentato', commento: 'Il testo del suo commento (accorciato se lungo)',
      data: 'La data di oggi', ora: 'L\'ora di adesso', link: 'Il link indicato qui sotto', titolo: 'Il titolo del link',
    };
    return hints[name] ?? name;
  }

  protected title(option: MediaOption): string {
    const base = mediaTitle(option, this.timezone());
    const user = this.inUse()[option.media_id];
    return user ? `${base} · in uso da «${user}»` : base;
  }

  protected clock(iso: string | null): string {
    return clock(iso, this.timezone());
  }

  protected day(iso: string | null): string {
    return dayOf(iso, this.timezone());
  }

  protected toHistory(): void {
    document.getElementById('storia')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  protected stampOf(iso: string | null): string {
    return stamp(iso, this.timezone());
  }

  protected steps(event: AutomationEvent): string {
    return stepsLine(event);
  }

  protected dmText(sim: AutomationSimulation): string | null {
    return sim.dm && 'text' in sim.dm ? sim.dm.text : null;
  }

  protected dmBytesOf(sim: AutomationSimulation): number {
    return sim.dm && 'bytes' in sim.dm ? sim.dm.bytes : 0;
  }

  protected dmProblem(sim: AutomationSimulation): string {
    return sim.dm && 'problem' in sim.dm ? sim.dm.problem : '';
  }

  protected keywordSummary(): string {
    const words = this.saved()?.keywords ?? [];
    const shown = words.slice(0, 3).map(word => `«${word}»`).join(', ');
    return words.length > 3 ? `${shown} e altre ${words.length - 3}` : shown;
  }

  protected chooseMedia(value: string): void {
    if (value === MANUAL) {
      this.manualMedia.set(true);
      this.model.update(model => ({ ...model, media_id: '', media_label: '', media_permalink: '' }));
      return;
    }
    this.manualMedia.set(false);
    const option = (this.screen()?.media ?? []).find(candidate => candidate.media_id === value);
    this.model.update(model => ({
      ...model, media_id: value, media_label: option?.label ?? model.media_label, media_permalink: option?.permalink ?? '',
    }));
  }

  /** Put ``{{name}}`` at the cursor of the message or of the public replies. */
  protected insert(field: 'dm_text' | 'reply_variants', name: string): void {
    const box = (field === 'dm_text' ? this.dmBox() : this.replyBox())?.nativeElement;
    const text = this.model()[field];
    const next = insertVariable(text, name, box?.selectionStart ?? text.length, box?.selectionEnd ?? text.length);
    if (box) {
      box.value = next.text;               // so the caret can be placed before Angular writes the same text back
      box.focus();
      box.setSelectionRange(next.caret, next.caret);
    }
    this.set(field, next.text);
  }

  protected async refreshMedia(): Promise<void> {
    await this.store.setAutomationEngine({ refresh_media: true });
  }

  protected async save(): Promise<void> {
    if (!this.canSave()) return;
    const saved = await this.store.saveAutomation(formOf(this.model()), this.saved()?.id ?? null);
    if (saved) {
      this.synced = modelOf(saved.item);
      this.model.set(this.synced);
      this.lastId = saved.item.id;
    }
  }

  protected discard(): void {
    const saved = this.saved();
    if (saved) this.reset(modelOf(saved));
  }

  protected async activate(): Promise<void> {
    const saved = this.saved();
    if (!saved || !this.activatable()) return;
    const typed = this.phrase();
    this.phrase.set('');
    await this.store.activateAutomation(saved, typed);
  }

  protected async pause(): Promise<void> {
    const saved = this.saved();
    if (saved) await this.store.pauseAutomation(saved);
  }

  protected async resume(): Promise<void> {
    const saved = this.saved();
    if (saved) await this.store.resumeAutomation(saved);
  }

  protected async remove(): Promise<void> {
    const saved = this.saved();
    if (saved) await this.store.deleteAutomation(saved);
  }
}
