import { ChangeDetectionStrategy, Component, OnInit, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { whenText } from './format';
import type { ResultGroup, ResultHead, ResultPost, ResultWaiting } from './models';
import { PostDetailComponent } from './post-detail.component';
import {
  MILESTONE_CHOICES, MIN_COMPARE, SORT_CHOICES, ageText, barScale, comparableDimensions, countText, dimensionName,
  expectedText, followerCaption, followerSummary, groupScore, hintFor, indexLevel, indexText, nextToArrive, sortPosts,
  validSort, valueName, waitingText, type SortKey,
} from './results';
import { Store } from './store.service';
import { IconComponent } from './ui';

const PREF_SORT = 'repertica.resultsSort';
/** Hints and waiting posts shown at once: the most useful ones, not a wall of text. */
const HINTS_SHOWN = 5;
const WAITING_SHOWN = 6;

function remembered(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

/** How the published posts are doing and which kind does best, from the numbers the scheduled task reads on Instagram. */
@Component({
  selector: 'ri-results',
  standalone: true,
  imports: [FormsModule, IconComponent, PostDetailComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
<section class="schedule" [class.has-detail]="!!store.openRef()">
  <div class="list-pane">
    <header class="list-head">
      <div class="title-row">
        <h1>Risultati</h1>
        <span class="muted small results-legend">Come vanno i post pubblicati. Contano condivisioni, salvataggi e nuovi follower, non i like.</span>
      </div>
      <div class="filters results-controls">
        <label class="ctl">Confronta i post dopo
          <select class="input select" [ngModel]="store.milestone()" (ngModelChange)="store.setMilestone($event)">
            @for (choice of milestones; track choice.value) { <option [ngValue]="choice.value">{{ choice.label }}</option> }
          </select>
        </label>
        @if (posts().length > 1) {
          <label class="ctl">Ordina per
            <select class="input select" [ngModel]="sort()" (ngModelChange)="setSort($event)">
              @for (choice of sorts; track choice.value) { <option [ngValue]="choice.value">{{ choice.label }}</option> }
            </select>
          </label>
        }
      </div>
    </header>

    <div class="rows results-rows">
      @if (store.resultsProblem(); as problem) {
        <div class="alert bad"><ri-icon name="alert" [size]="16" /><span>{{ problem }}</span></div>
      }
      @if (store.results(); as d) {
        @if (!d.instagram_ready) {
          <div class="alert warn"><ri-icon name="alert" [size]="16" /><span>Instagram non è collegato, quindi i numeri non possono arrivare. Vedi Impostazioni.</span></div>
        }
        @if (d.sync && !d.sync.ok) {
          <div class="alert warn"><ri-icon name="alert" [size]="16" /><span>L'ultima lettura dei numeri da Instagram non è riuscita: {{ d.sync.error }}. Se parla di permessi, il token deve includere <code>instagram_manage_insights</code>.</span></div>
        }

        @if (!d.published) {
          <div class="card">
            <h2>Ancora nessun post pubblicato</h2>
            <p class="muted">I primi numeri compaiono qui un giorno dopo la prima pubblicazione.</p>
          </div>
        } @else {
          <div class="stat-row">
            <div class="stat done"><b>{{ d.published }}</b><span>{{ d.published === 1 ? 'post pubblicato' : 'post pubblicati' }}</span></div>
            <div class="stat info"><b>{{ d.posts.length }}</b><span>{{ d.posts.length ? 'con i numeri a ' + age(d.milestone_hours) : 'con i numeri' }}</span></div>
            <div class="stat ok"><b>{{ count(d.medians.median_reach) }}</b><span>persone raggiunte da un post tipico</span></div>
            @if (followers(); as f) { <div class="stat warn"><b>{{ count(f.now) }}</b><span>{{ followerCaption(f) }}</span></div> }
          </div>

          @if (!d.posts.length) {
            <div class="card">
              @if (d.requested !== 'auto' && hasEarlierNumbers()) {
                <h2>Nessun post ha ancora {{ age(d.milestone_hours) }}</h2>
                <p class="muted">Dei numeri ci sono già: scegli «Automatico» in alto per vederli.</p>
              } @else if (next(); as n) {
                <h2>I primi numeri stanno arrivando</h2>
                <p>«{{ n.title }}»: <b>{{ expected(n.first_at) }}</b>.</p>
                <p class="muted small">Ogni post si misura dopo 1, 3, 7, 14 e 30 giorni. Il programma legge i numeri da solo.</p>
              } @else {
                <h2>Non ci sono ancora numeri</h2>
                <p class="muted">Instagram non li ha dati per i post pubblicati finora.</p>
              }
            </div>
          }

          @if (d.provisional) {
            <div class="alert info"><ri-icon name="note" [size]="16" /><span>Confronto provvisorio a {{ age(d.milestone_hours) }}: i post sono giovani e la classifica può cambiare. Il giudizio vero è a 7 giorni.</span></div>
          }
          @if (d.posts.length && !canCompare()) {
            <p class="muted small">Con meno di {{ minCompare }} post un confronto non dice ancora nulla: per ora ci sono solo i numeri.</p>
          }

          @if (canCompare()) {
            <div class="card">
              <h2>Cosa funziona</h2>
              @if (hints().length) {
                <ul class="hints">
                  @for (hint of hints(); track hint.text) { <li><span class="chip" [class]="'tone-' + hint.tone">{{ hint.verb }}</span><span>{{ hint.text }}</span></li> }
                </ul>
                <p class="muted small">Sono indizi da provare, non certezze: più post escono, più contano.</p>
              } @else {
                <p class="muted">Per ora nessun tipo di post si stacca dagli altri.</p>
              }
              @if (dimension(); as current) {
                <div class="dim-tabs" role="group" aria-label="Confronta per">
                  @for (dim of dimensions(); track dim) {
                    <button class="filter" [class.on]="dim === current" [attr.aria-pressed]="dim === current" (click)="chosen.set(dim)">{{ dimensionName(dim) }}</button>
                  }
                </div>
                <ul class="bars">
                  @for (g of groups(); track g.value) {
                    <li>
                      <span class="bar-name" [attr.title]="valueName(g.dimension, g.value)">{{ valueName(g.dimension, g.value) }}</span>
                      <span class="bar-track">
                        <span class="bar-fill" [class.high]="score(g) >= 1.25" [class.low]="score(g) <= 0.75" [style.width.%]="share(score(g))"></span>
                        <span class="bar-mid" [style.left.%]="share(1)"></span>
                      </span>
                      <span class="bar-value">{{ times(score(g)) }}</span>
                      <span class="muted small bar-n">{{ g.n }} post{{ g.n < 3 ? ' · pochi' : '' }}</span>
                    </li>
                  }
                </ul>
                <p class="muted small">La linetta segna un post tipico (1,0×).</p>
              }
            </div>
          }

          @if (posts().length) {
            <div class="card">
              <h2>I tuoi post</h2>
              <ul class="rposts">
                @for (p of posts(); track p.draft_id) {
                  <li>
                    <button class="rpost" [class.selected]="p.draft_id === store.detail()?.draft_id" (click)="open(p)">
                      <img class="thumb small" [src]="store.fileUrl(p.thumb)" alt="" loading="lazy" />
                      <span class="rpost-what">
                        <strong>{{ p.title }}</strong>
                        <span class="muted small">{{ meta(p) }}</span>
                      </span>
                      <span class="rpost-numbers">
                        <span><b>{{ count(p.reach) }}</b><small>{{ p.basis === 'views' ? 'visualizz.' : 'raggiunti' }}</small></span>
                        <span><b>{{ count(p.metrics['shares']) }}</b><small>condivisi</small></span>
                        <span><b>{{ count(p.metrics['saved']) }}</b><small>salvati</small></span>
                        <span class="extra"><b>{{ count(p.metrics['comments']) }}</b><small>commenti</small></span>
                        <span title="Persone che hanno iniziato a seguirti da questo post"><b>{{ count(p.metrics['follows']) }}</b><small>+ follower</small></span>
                        <span class="extra" title="I like non contano nel confronto"><b>{{ count(p.metrics['likes']) }}</b><small>like</small></span>
                      </span>
                      <span class="rpost-index">
                        @if (canCompare() && level(p.viral_index); as lv) {
                          <b>{{ times(p.viral_index) }}</b><span class="chip" [class]="'tone-' + lv.tone">{{ lv.label }}</span>
                        }
                      </span>
                    </button>
                  </li>
                }
              </ul>
            </div>
          }

          @if (d.waiting.length) {
            <div class="card">
              <h2>In attesa dei numeri ({{ d.waiting_total }})</h2>
              <ul class="plain-list">
                @for (w of d.waiting.slice(0, waitingShown); track w.draft_id) {
                  <li><button class="link" (click)="open(w)">{{ w.title }}</button><span class="muted small">{{ waiting(w, d.milestone_hours) }}</span></li>
                }
              </ul>
              @if (d.waiting_total > waitingShown) { <p class="muted small">… e altri {{ d.waiting_total - waitingShown }}.</p> }
            </div>
          }

          <details class="card how">
            <summary><b>Come leggere questi numeri</b></summary>
            <ul class="plain-list tidy">
              <li><b>L'indice</b> confronta un post con un tuo post tipico: 1,0× è la norma, 2,0× vuol dire che si è diffuso circa il doppio. Pesano chi lo manda a qualcuno, chi lo salva e chi inizia a seguirti; i like no.</li>
              <li><b>Si confrontano post della stessa età</b>, perché i numeri crescono con il tempo. Il giudizio vero è a 7 giorni.</li>
              <li><b>Con pochi post è un indizio, non una prova.</b> Sotto i 5 post per gruppo la classifica può cambiare in fretta.</li>
              <li><b>I numeri sono quelli di Instagram:</b> arrivano anche con 48 ore di ritardo e le persone raggiunte sono una sua stima.</li>
            </ul>
          </details>
        }
      } @else if (!store.resultsProblem()) {
        <p class="empty">Carico i numeri…</p>
      }
    </div>
  </div>

  @if (store.openRef()) { <ri-post-detail class="detail-pane" /> }
</section>`,
})
export class ResultsComponent implements OnInit {
  protected readonly store = inject(Store);
  protected readonly milestones = MILESTONE_CHOICES;
  protected readonly sorts = SORT_CHOICES;
  protected readonly minCompare = MIN_COMPARE;
  protected readonly waitingShown = WAITING_SHOWN;
  protected readonly age = ageText;
  protected readonly count = countText;
  protected readonly times = indexText;
  protected readonly level = indexLevel;
  protected readonly dimensionName = dimensionName;
  protected readonly valueName = valueName;
  protected readonly score = groupScore;
  protected readonly followerCaption = followerCaption;

  protected readonly sort = signal<SortKey>(validSort(remembered(PREF_SORT)));
  protected readonly chosen = signal<string | null>(null);

  protected readonly posts = computed(() => sortPosts(this.store.results()?.posts ?? [], this.sort()));
  protected readonly canCompare = computed(() => this.posts().length >= MIN_COMPARE);
  protected readonly followers = computed(() => followerSummary(this.store.results()?.followers ?? []));
  protected readonly hints = computed(() => (this.store.results()?.signals ?? []).slice(0, HINTS_SHOWN).map(hintFor));
  protected readonly next = computed(() => nextToArrive(this.store.results()?.waiting ?? []));
  protected readonly hasEarlierNumbers = computed(() => !!this.store.results()?.waiting.some(w => w.has_numbers));
  protected readonly dimensions = computed(() => comparableDimensions(this.store.results()?.groups ?? {}));
  protected readonly dimension = computed(() => {
    const list = this.dimensions();
    const chosen = this.chosen();
    return chosen && list.includes(chosen) ? chosen : list[0] ?? null;
  });
  protected readonly groups = computed<ResultGroup[]>(() => {
    const dimension = this.dimension();
    return dimension ? this.store.results()?.groups[dimension] ?? [] : [];
  });
  private readonly scale = computed(() => barScale(this.groups()));

  ngOnInit(): void {
    void this.store.loadResults();
  }

  /** Where a value falls on the bars' scale, in per cent. */
  protected share(value: number): number {
    return Math.min(100, (value / this.scale()) * 100);
  }

  protected setSort(value: unknown): void {
    const sort = validSort(value);
    this.sort.set(sort);
    try {
      localStorage.setItem(PREF_SORT, sort);
    } catch {
      // A display preference is not worth an error.
    }
  }

  protected meta(post: ResultPost): string {
    return [whenText(post.when, this.store.today()), post.format, post.late ? 'numeri letti in ritardo' : null].filter(Boolean).join(' · ');
  }

  protected expected(at: string): string {
    return expectedText(at, new Date(), this.store.today());
  }

  protected waiting(post: ResultWaiting, hours: number): string {
    return waitingText(post, hours, new Date(), this.store.today());
  }

  protected open(post: ResultHead): void {
    void this.store.open(post.key ?? post.draft_id);
  }
}
