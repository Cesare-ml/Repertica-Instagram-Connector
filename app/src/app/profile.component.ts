import { ChangeDetectionStrategy, Component, computed, effect, inject, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { isMovable, plural, stateInfo, postCode } from './format';
import type { PlanItem } from './models';
import { PostDetailComponent } from './post-detail.component';
import {
  AHEAD_CHOICES, CUT_PER_SIDE, aheadLabel, pillText, profilePreview, validAhead, type Tile,
} from './profile';
import { Store } from './store.service';
import { IconComponent } from './ui';

const PREF_AHEAD = 'repertica.profileAhead';
const PREF_CROP = 'repertica.profileCrop';
const PREF_SIZE = 'repertica.profileSize';
const PREF_LABELS = 'repertica.profileLabels';

function remembered(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function remember(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    // A display preference is not worth an error.
  }
}

/**
 * The Instagram profile as it will look: the carousel covers in the grid, newest first, the way the page lists them.
 * Posts still to come sit in the grid with their date, so the owner sees the page after the next ones are out, and
 * can drag a cover to another place to change the order (the same move as in the calendar).
 */
@Component({
  selector: 'ri-profile',
  standalone: true,
  imports: [FormsModule, IconComponent, PostDetailComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
<section class="schedule" [class.has-detail]="!!store.openRef()">
  <div class="list-pane">
    <header class="list-head">
      <div class="title-row">
        <h1>Pagina Instagram</h1>
        <span class="muted small profile-legend">
          Come diventa il profilo con le copertine dei caroselli: il più recente è in alto a sinistra, come su Instagram.
          @if (labels()) { Le copertine con la data sono ancora da pubblicare; trascinale per cambiare l'ordine. }
          @if (crop() === 'full') { Le fasce scure ai lati sono la parte che la griglia taglia. }
        </span>
      </div>
      <div class="filters profile-controls">
        <label class="ctl">Mostra la pagina
          <select class="input select" [ngModel]="ahead()" (ngModelChange)="setAhead($event)" aria-label="Quanti post in programma mostrare">
            @for (choice of choices; track choice) { <option [ngValue]="choice">{{ aheadLabel(choice) }}</option> }
          </select>
        </label>
        <div class="seg" role="group" aria-label="Come sono ritagliate le copertine">
          <button class="seg-btn" [class.on]="crop() === 'profile'" (click)="setCrop('profile')"
            title="La griglia del profilo mostra ogni copertina in 3:4: i lati vengono tagliati">Come sul profilo</button>
          <button class="seg-btn" [class.on]="crop() === 'full'" (click)="setCrop('full')"
            title="La copertina intera (4:5), con la parte che il profilo taglia in ombra">Copertina intera</button>
        </div>
        <div class="seg" role="group" aria-label="Dimensione della pagina">
          <button class="seg-btn" [class.on]="size() === 'computer'" (click)="setSize('computer')" title="Come si vede da un computer">Computer</button>
          <button class="seg-btn" [class.on]="size() === 'phone'" (click)="setSize('phone')" title="Come si vede da un telefono: le copertine sono piccole, il testo deve restare leggibile">Telefono</button>
        </div>
        <label class="check"><input type="checkbox" [ngModel]="labels()" (ngModelChange)="setLabels($event)" /> Date e stati</label>
      </div>
    </header>

    <div class="rows profile-rows" (dragend)="endDrag()">
      @if (!store.entries().length) {
        <p class="empty">Il calendario è vuoto: importalo da Programma, con «Aggiorna dal calendario».</p>
      } @else {
        <article class="ig" [class.phone]="size() === 'phone'" aria-label="Anteprima del profilo Instagram">
          <header class="ig-head">
            <img class="ig-avatar" src="assets/mark.png" alt="" />
            <div class="ig-who">
              <div class="ig-name">{{ account() }}</div>
              <ul class="ig-stats"><li><b>{{ preview().tiles.length }}</b> post</li></ul>
              @if (labels()) {
                <p class="ig-sub">{{ preview().live }} già pubblicati@if (preview().planned) { · {{ preview().planned }} da pubblicare }</p>
              }
            </div>
          </header>
          <nav class="ig-tabs" aria-label="Schede del profilo"><span class="ig-tab"><ri-icon name="grid" [size]="14" /> Post</span></nav>

          @if (preview().tiles.length) {
            <div class="ig-grid" [class.full]="crop() === 'full'" [style.--cut]="cut">
              @for (tile of preview().tiles; track tile.item.draft_id) {
                <div class="tile" tabindex="0" role="button" [attr.aria-label]="'Apri ' + code(tile.item.key, tile.item.title)"
                  [class.planned]="!tile.live" [class.movable]="movable(tile)"
                  [class.selected]="tile.item.draft_id === store.detail()?.draft_id"
                  [class.dragging]="!!tile.item.key && dragKey() === tile.item.key"
                  [class.drop]="!!tile.item.key && dropKey() === tile.item.key"
                  [attr.draggable]="movable(tile) ? 'true' : null"
                  [attr.title]="hint(tile)"
                  (dragstart)="dragStart($event, tile)" (dragover)="dragOver($event, tile)" (drop)="drop($event, tile)"
                  (click)="open(tile)" (keydown.enter)="open(tile)">
                  <img [src]="cover(tile.item)" alt="" loading="lazy" decoding="async" draggable="false" />
                  <span class="ring" aria-hidden="true"></span>
                  @if (tile.item.kind !== 'photo') {
                    <span class="carousel" aria-hidden="true"><ri-icon [name]="tile.item.kind === 'reel' ? 'play' : 'carousel'" [size]="18" /></span>
                  }
                  @if (labels()) {
                    <span class="hover" aria-hidden="true"><b>{{ code(tile.item.key) }}</b> {{ tile.item.title }}</span>
                    @if (!tile.live) {
                      <span class="pill" aria-hidden="true">{{ pill(tile.item).day }}<span class="t"> · {{ pill(tile.item).time }}</span></span>
                      <span [class]="'state-dot tone-dot-' + tone(tile.item)" aria-hidden="true"></span>
                    }
                  }
                </div>
              }
            </div>
          } @else {
            <p class="ig-empty">Il profilo è ancora vuoto. Scegli «Dopo i prossimi…» in alto per vedere come diventa.</p>
          }
        </article>

        <div class="profile-notes small muted">
          @if (preview().later) {
            <p>{{ plural(preview().later, 'altro post in programma non è mostrato', 'altri post in programma non sono mostrati') }}: scegli «A calendario completato» per vederli tutti.</p>
          }
          @if (preview().undated) {
            <p>{{ plural(preview().undated, 'post senza data non ha ancora un posto nella griglia', 'post senza data non hanno ancora un posto nella griglia') }}.</p>
          }
          <p>Foto del profilo e numeri sono segnaposto: l'app non legge il profilo da Instagram, conta la griglia delle copertine.</p>
        </div>
      }
    </div>
  </div>

  @if (store.openRef()) { <ri-post-detail class="detail-pane" /> }
</section>`,
})
export class ProfileComponent {
  protected readonly code = postCode;
  protected readonly store = inject(Store);
  protected readonly choices = AHEAD_CHOICES;
  protected readonly aheadLabel = aheadLabel;
  protected readonly plural = plural;
  /** What the grid cuts off on each side of a cover, for the shaded strips of the whole-cover view. */
  protected readonly cut = `${CUT_PER_SIDE * 100}%`;

  protected readonly ahead = signal(validAhead(remembered(PREF_AHEAD)));
  protected readonly crop = signal<'profile' | 'full'>(remembered(PREF_CROP) === 'full' ? 'full' : 'profile');
  protected readonly size = signal<'computer' | 'phone'>(remembered(PREF_SIZE) === 'phone' ? 'phone' : 'computer');
  protected readonly labels = signal(remembered(PREF_LABELS) !== '0');

  protected readonly preview = computed(() => profilePreview(this.store.entries(), this.ahead()));
  protected readonly account = computed(() => this.store.hello()?.account || 'repertica');

  protected readonly dragKey = signal<string | null>(null);
  protected readonly dropKey = signal<string | null>(null);

  constructor() {
    // The page shows sharper covers than the lists: asked when it opens or its covers change, in the order shown.
    effect(() => {
      const ids = this.preview().tiles.map(tile => tile.item.draft_id);
      untracked(() => void this.store.loadGridThumbs(ids));
    });
  }

  protected setAhead(value: unknown): void {
    const ahead = validAhead(value);
    this.ahead.set(ahead);
    remember(PREF_AHEAD, String(ahead));
  }

  protected setCrop(value: 'profile' | 'full'): void {
    this.crop.set(value);
    remember(PREF_CROP, value);
  }

  protected setSize(value: 'computer' | 'phone'): void {
    this.size.set(value);
    remember(PREF_SIZE, value);
  }

  protected setLabels(on: boolean): void {
    this.labels.set(!!on);
    remember(PREF_LABELS, on ? '1' : '0');
  }

  protected cover(item: PlanItem): string {
    return this.store.fileUrl(this.store.gridThumbs()[item.draft_id] ?? item.thumb);
  }

  protected pill(item: PlanItem): { day: string; time: string } {
    return pillText(item, this.store.today());
  }

  protected tone(item: PlanItem): string {
    return stateInfo(item.state).tone;
  }

  protected movable(tile: Tile): boolean {
    return !tile.live && isMovable(tile.item);
  }

  protected hint(tile: Tile): string {
    const { item } = tile;
    const head = `${postCode(item.key, 'Tuo post')} · ${item.title}`;
    if (tile.live) return `${head} — già pubblicato`;
    const pill = this.pill(item);
    return `${head} — ${stateInfo(item.state).label}, ${pill.day} ${pill.time}${this.movable(tile) ? ' · trascina per spostarlo' : ''}`;
  }

  protected open(tile: Tile): void {
    void this.store.open(tile.item.key ?? tile.item.draft_id);
  }

  // --- drag and drop: a cover dropped on another takes its place, like a row in the calendar -----------------

  protected dragStart(event: DragEvent, tile: Tile): void {
    if (!this.movable(tile) || !event.dataTransfer) {
      event.preventDefault();
      return;
    }
    event.dataTransfer.effectAllowed = 'move';
    event.dataTransfer.setData('text/plain', tile.item.key ?? '');
    this.dragKey.set(tile.item.key);
  }

  protected dragOver(event: DragEvent, tile: Tile): void {
    const from = this.dragKey();
    if (!from || !this.movable(tile) || tile.item.key === from) return;
    event.preventDefault();
    if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
    this.dropKey.set(tile.item.key);
  }

  protected drop(event: DragEvent, tile: Tile): void {
    event.preventDefault();
    const from = this.dragKey();
    this.endDrag();
    if (from && tile.item.key && from !== tile.item.key && this.movable(tile)) void this.store.move(from, tile.item.key);
  }

  protected endDrag(): void {
    this.dragKey.set(null);
    this.dropKey.set(null);
  }
}
