import { ChangeDetectionStrategy, Component, ElementRef, computed, effect, inject, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  CAPTION_LIMITS, captionCounts, captionProblem, contentName, stateInfo, toInputValue, whenText, postCode } from './format';
import { Store } from './store.service';
import { IconComponent, StateChipComponent } from './ui';

/** The open post: slides, the caption to reword, its date, and the owner's approval. */
@Component({
  selector: 'ri-post-detail',
  standalone: true,
  imports: [FormsModule, IconComponent, StateChipComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
@if (d(); as d) {
<aside class="detail" aria-label="Dettaglio del post">
  <header class="detail-head">
    <div class="grow">
      <div class="kicker">{{ d.key ? code(d.key, 'Creato da te') : 'Fuori calendario' }}@if (d.planned_at) { · {{ whenLabel() }} }</div>
      <h2>{{ d.title }}</h2>
    </div>
    <ri-state [state]="d.state" />
    <button class="icon-btn" (click)="store.close()" aria-label="Chiudi il dettaglio"><ri-icon name="close" /></button>
  </header>

  <div class="detail-body">
    <div class="detail-top">
      <section class="viewer" tabindex="0" (keydown.arrowLeft)="step(-1)" (keydown.arrowRight)="step(1)" aria-label="Slide del carosello">
        <div class="slide-frame">
          @if (d.video) {
            <video class="slide reel-video" [src]="store.fileUrl(d.video)" [poster]="store.fileUrl(d.slides[0])" controls preload="metadata"></video>
          } @else if (d.slides.length) {
            <img class="slide" [src]="store.fileUrl(d.slides[slide()])" [alt]="'Slide ' + (slide() + 1)" />
            @if (d.slides.length > 1) {
              <button class="nav-btn prev" (click)="step(-1)" [disabled]="slide() === 0" aria-label="Slide precedente"><ri-icon name="left" /></button>
              <button class="nav-btn next" (click)="step(1)" [disabled]="slide() === d.slides.length - 1" aria-label="Slide successiva"><ri-icon name="right" /></button>
              <span class="counter">{{ slide() + 1 }} / {{ d.slides.length }}</span>
            }
          } @else {
            <div class="slide missing">Nessuna slide</div>
          }
        </div>
        @if (d.slides.length > 1) {
          <div class="strip">
            @for (path of d.slides; track path; let i = $index) {
              <button class="strip-item" [class.on]="i === slide()" (click)="slide.set(i)" [attr.aria-label]="'Vai alla slide ' + (i + 1)">
                <img [src]="store.fileUrl(path)" alt="" loading="lazy" />
              </button>
            }
          </div>
        }
      </section>

      @if (d.kind === 'story') {
        <section class="caption-box">
          <h3>Storia</h3>
          <p>Esce come storia: sta online 24 ore e non ha una descrizione.</p>
        </section>
      } @else {
      <section class="caption-box">
        <div class="section-head">
          <h3>Descrizione</h3>
          @if (d.edited) { <span class="tag-edited"><ri-icon name="edit" [size]="13" /> modificata da te</span> }
        </div>
        <textarea class="caption" [ngModel]="draft()" (ngModelChange)="draft.set($event)" [readOnly]="!d.can_edit"
          rows="13" spellcheck="true" aria-label="Descrizione del post"></textarea>
        <div class="counters">
          <span [class.over]="counts().length > limits.length">{{ counts().length }} / {{ limits.length }} caratteri</span>
          <span [class.over]="counts().hashtags > limits.hashtags"># {{ counts().hashtags }} / {{ limits.hashtags }}</span>
          <span [class.over]="counts().mentions > limits.mentions">&#64; {{ counts().mentions }} / {{ limits.mentions }}</span>
        </div>
        @if (counts().placeholders.length) {
          <p class="alert bad"><ri-icon name="alert" [size]="16" /> Da completare prima di approvare: <b>{{ counts().placeholders.join(', ') }}</b></p>
        }
        @if (problem(); as problem) { <p class="alert bad"><ri-icon name="alert" [size]="16" /> {{ problem }}</p> }
        @if (d.can_edit) {
          <div class="actions">
            <button class="btn primary" (click)="saveCaption()" [disabled]="!dirty() || !!problem() || store.working()">Salva descrizione</button>
            <button class="btn" (click)="draft.set(d.caption)" [disabled]="!dirty()"><ri-icon name="undo" [size]="15" /> Annulla modifiche</button>
            @if (d.edited) { <button class="btn ghost" (click)="restoreCaption()" [disabled]="store.working()">Ripristina l'originale</button> }
          </div>
        } @else {
          <p class="muted small"><ri-icon name="lock" [size]="14" /> Il post è già uscito o è in invio: il testo non si cambia più.</p>
        }
        @if (d.edited && d.caption_original) {
          <details class="original">
            <summary>Mostra il testo originale</summary>
            <pre>{{ d.caption_original }}</pre>
          </details>
        }
      </section>
      }
    </div>

    @if (d.notes) {
      <section class="note-box"><h3><ri-icon name="note" [size]="16" /> Nota da leggere prima di pubblicare</h3><p>{{ d.notes }}</p></section>
    }

    @if (d.user_tags?.length) {
      <section class="block"><h3>Artisti taggati nelle slide</h3><p>
        @for (tag of d.user_tags ?? []; track $index) { <span class="tag">Slide {{ tag.slide }} · &#64;{{ tag.username }}</span> }
      </p></section>
    }

    @if (d.can_set_date || d.planned_at) {
      <section class="block">
        <div class="section-head"><h3>Quando esce</h3><span class="muted small">Ora italiana ({{ store.plan()?.timezone }})</span></div>
        @if (d.can_set_date) {
          <div class="when-row">
            <input type="datetime-local" class="input" [ngModel]="dateInput()" (ngModelChange)="dateInput.set($event)" aria-label="Data e ora di pubblicazione" />
            <button class="btn" (click)="saveDate()" [disabled]="!dateChanged() || store.working()">Cambia data e ora</button>
            @if (d.can_move) {
              <span class="grow"></span>
              <button class="btn" (click)="store.nudge(d.key!, -1)" [disabled]="store.working()" title="Scambia il posto con il post che esce prima"><ri-icon name="up" [size]="15" /> Anticipa di un posto</button>
              <button class="btn" (click)="store.nudge(d.key!, 1)" [disabled]="store.working()" title="Scambia il posto con il post che esce dopo"><ri-icon name="down" [size]="15" /> Posticipa di un posto</button>
            }
          </div>
          @if (d.state === 'scheduled' && d.past) {
            <p class="muted small">Sta per uscire: tra poco lo vedrai come pubblicato (premi Aggiorna).</p>
          } @else if (d.past) {
            <p class="alert warn"><ri-icon name="alert" [size]="16" /> L'orario previsto è già passato: scegli una nuova data e ora, altrimenti il post non può uscire.</p>
          } @else {
            <p class="muted small">Puoi anche trascinare il post nell'elenco: i giorni e gli orari restano dove sono, cambia quale post esce in ognuno.</p>
          }
        } @else {
          <p>{{ whenLabel() }}@if (d.past) { <span class="muted"> · orario già passato</span> }</p>
        }
      </section>
    }

    <section class="block status-block" [class]="'status-' + info().tone">
      <div class="section-head"><h3>Approvazione e invio</h3></div>
      <p class="status-line"><ri-state [state]="d.state" /> {{ info().hint }}</p>
      @switch (d.state) {
        @case ('blocked') {
          <ul class="blockers">@for (b of d.blockers; track b) { <li>{{ b }}</li> }</ul>
          <p class="muted small">Correggi la descrizione (o i file) e il post tornerà approvabile.</p>
        }
        @case ('to_approve') {
          <p>Approvando confermi di aver guardato {{ what(d) }}@if (d.kind !== 'story') { e letto la descrizione <b>così com'è ora</b>}. Se cambi qualcosa dopo, l'approvazione si ritira.</p>
          @if (d.key) {
            <label class="check"><input type="checkbox" [ngModel]="fixedDate()" (ngModelChange)="fixedDate.set($event)" /> Mantieni la data indicata (per esempio Natale)</label>
            <p class="muted small">{{ fixedDate() ? 'Il post resta nella data indicata sopra.' : 'Il post andrà nel primo orario libero dopo quelli già in coda.' }}</p>
          }
          <div class="approve-row"><button class="btn primary big" (click)="approve()" [disabled]="!canApprove()">Approva</button></div>
          @if (dirty()) { <p class="alert warn"><ri-icon name="alert" [size]="16" /> Hai modifiche non salvate alla descrizione: salvale prima, così approvi il testo giusto.</p> }
          @if (dateChanged()) { <p class="alert warn"><ri-icon name="alert" [size]="16" /> Hai cambiato la data: salvala prima di approvare.</p> }
          <label class="check"><input type="checkbox" [ngModel]="store.autoNext()" (ngModelChange)="store.setAutoNext($event)" /> Dopo l'approvazione apri il prossimo da approvare</label>
        }
        @case ('approved') {
          <div class="actions"><button class="btn primary" (click)="store.queuePost(d.key!)" [disabled]="!d.key || store.working()"><ri-icon name="send" [size]="15" /> Metti in coda</button></div>
        }
        @case ('scheduled') {
          <p>Esce <b>{{ whenLabel() }}</b>. {{ store.hello()?.cloud ? 'Lo pubblica il cloud, anche a PC spento.' : 'Il PC deve essere acceso e con la sessione aperta.' }}</p>
          <div class="actions"><button class="btn danger" (click)="cancelQueued()" [disabled]="store.working()">Annulla l'invio</button></div>
        }
        @case ('reschedule_needed') {
          <div class="actions"><button class="btn primary" (click)="store.queuePost(d.key!)" [disabled]="!d.key || store.working()">Riallinea la coda</button></div>
        }
        @case ('missed') {
          <p class="muted small">Scegli una nuova data qui sopra, poi mettilo di nuovo in coda.</p>
          @if (d.key) { <div class="actions"><button class="btn primary" (click)="store.queuePost(d.key)" [disabled]="store.working()">Rimetti in coda</button></div> }
        }
        @case ('failed') {
          @if (d.last_error) { <p class="alert bad"><ri-icon name="alert" [size]="16" /> {{ d.last_error }}</p> }
        }
        @case ('needs_review') {
          <p class="alert bad"><ri-icon name="alert" [size]="16" /> Non è certo che sia uscito. Guarda il profilo Instagram, poi dimmi cosa vedi.</p>
          <div class="actions">
            <button class="btn" (click)="store.resolve(true)" [disabled]="store.working()">C'è sul profilo</button>
            <button class="btn" (click)="store.resolve(false)" [disabled]="store.working()">Non c'è</button>
          </div>
        }
        @case ('published') {
          <p>Pubblicato@if (d.published_at) { il {{ publishedAt() }} }. @if (d.media_id) { <span class="muted small">Codice Instagram {{ d.media_id }}</span> }</p>
        }
      }
      @if (d.can_publish_now) {
        <div class="actions">
          <button class="btn" (click)="publishNow()" [disabled]="dirty() || dateChanged() || store.working()"><ri-icon name="send" [size]="15" /> Pubblica subito</button>
        </div>
        @if (dirty() || dateChanged()) { <p class="muted small">Salva le modifiche per poter pubblicare subito.</p> }
      }
    </section>

    @if (d.jobs.length) {
      <section class="block">
        <h3>Storia degli invii</h3>
        <ul class="history">
          @for (job of d.jobs; track job.id) {
            <li><b>{{ jobWhen(job.publish_at_local) }}</b> · {{ jobLabel(job.status) }}@if (job.last_error) { <span class="muted"> — {{ job.last_error }}</span> }</li>
          }
        </ul>
      </section>
    }

    @if (d.can_delete) {
      <section class="block">
        <div><button class="btn danger" (click)="store.deletePost()" [disabled]="store.working()">Elimina post</button></div>
      </section>
    }

    @if (tagList().length || d.folder) {
      <section class="block meta">
        @for (tag of tagList(); track tag[0]) { <span class="tag"><i>{{ tag[0] }}</i> {{ tag[1] }}</span> }
        @if (d.folder) { <span class="muted small"><ri-icon name="folder" [size]="13" /> {{ d.folder }}</span> }
      </section>
    }
  </div>
</aside>
}`,
})
export class PostDetailComponent {
  protected readonly code = postCode;
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);
  protected readonly store = inject(Store);
  protected readonly limits = CAPTION_LIMITS;
  protected readonly what = contentName;

  protected readonly d = this.store.detail;
  protected readonly slide = signal(0);
  protected readonly draft = signal('');
  protected readonly fixedDate = signal(false);
  protected readonly dateInput = signal('');

  protected readonly counts = computed(() => captionCounts(this.draft()));
  protected readonly problem = computed(() => captionProblem(this.counts(), this.draft()));
  protected readonly dirty = computed(() => this.draft() !== (this.d()?.caption ?? ''));
  protected readonly dateChanged = computed(() => this.dateInput() !== toInputValue(this.d()?.planned_at ?? null));
  protected readonly info = computed(() => stateInfo(this.d()?.state ?? ''));
  protected readonly canApprove = computed(() => {
    const d = this.d();
    return !!d && d.can_approve && !this.dirty() && !this.dateChanged() && !this.store.working();
  });
  protected readonly tagList = computed(() => Object.entries(this.d()?.tags ?? {}).filter(([k]) => k !== 'title'));

  private lastId = '';
  private syncedCaption = '';   // what the text box was last in step with: tells "typed something" from "engine has a newer text"
  private syncedDate = '';

  constructor() {
    effect(() => {
      const d = this.d();
      untracked(() => {
        if (!d) { this.lastId = ''; return; }
        const planned = toInputValue(d.planned_at);
        if (d.draft_id !== this.lastId) {          // another post: start clean
          this.lastId = d.draft_id;
          this.draft.set(d.caption);
          this.dateInput.set(planned);
          this.slide.set(0);
          this.fixedDate.set(d.fixed_date);
          this.host.nativeElement.scrollTop = 0;      // the host is the scrolling pane: start at the top of the next post
        } else {
          // The engine re-read the post (a refresh, a save, a restore). Take its text and date unless the owner is in the
          // middle of changing them: what they typed since the last sync stays.
          if (this.draft() === this.syncedCaption) this.draft.set(d.caption);
          if (this.dateInput() === this.syncedDate) this.dateInput.set(planned);
        }
        this.syncedCaption = d.caption;
        this.syncedDate = planned;
      });
    });
  }

  protected whenLabel(): string {
    const d = this.d();
    return d ? whenText(d.when, this.store.today()) : '';
  }

  protected publishedAt(): string {
    const d = this.d();
    return d?.published_at ? d.published_at.slice(0, 16).replace('T', ' ') : '';
  }

  protected jobWhen(local: string | null): string {
    return local ? whenText({ date: local.slice(0, 10), time: local.slice(11, 16), weekday: null }, this.store.today()) : '';
  }

  protected jobLabel(status: string): string {
    const labels: Record<string, string> = {
      scheduled: 'in coda', running: 'in invio', published: 'pubblicato', cancelled: 'annullato',
      missed: 'saltato (in ritardo)', failed: 'non inviato', needs_review: 'da verificare',
    };
    return labels[status] ?? status;
  }

  protected step(direction: -1 | 1): void {
    const count = this.d()?.slides.length ?? 0;
    this.slide.update(i => Math.max(0, Math.min(count - 1, i + direction)));
  }

  protected async saveCaption(): Promise<void> {
    await this.store.saveCaption(this.draft());
  }

  protected async restoreCaption(): Promise<void> {
    // Whatever was typed and not saved goes too: the original is what the owner asked for.
    if (await this.store.restoreCaption()) this.draft.set(this.d()?.caption ?? '');
  }

  protected async saveDate(): Promise<void> {
    const d = this.d();
    if (d && this.dateInput()) {
      const saved = d.key ? await this.store.setDate(d.key, this.dateInput())
        : await this.store.setLooseDate(d.draft_id, this.dateInput());
      if (saved) this.fixedDate.set(true);
    }
  }

  protected async approve(): Promise<void> {
    if (this.canApprove()) {
      await this.store.approve(this.fixedDate());
    }
  }

  protected async publishNow(): Promise<void> {
    const d = this.d();
    if (d?.can_publish_now && !this.dirty() && !this.dateChanged()) await this.store.publishNow();
  }

  protected async cancelQueued(): Promise<void> {
    const d = this.d();
    const job = d?.jobs.find(j => j.status === 'scheduled');
    if (d && job) await this.store.cancelJob(job.id, postCode(d.key, d.title));
  }
}
