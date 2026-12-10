import { NgTemplateOutlet } from '@angular/common';
import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, computed, effect, inject, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { firstUpcoming, isMovable, plural, whenText, postCode } from './format';
import type { ImportResult, PlanItem } from './models';
import { PostDetailComponent } from './post-detail.component';
import { Store } from './store.service';
import { IconComponent, StateChipComponent } from './ui';

/** The calendar day by day: look at what the AI made, drag posts into another order, open one to work on it. */
@Component({
  selector: 'ri-schedule',
  standalone: true,
  imports: [FormsModule, NgTemplateOutlet, IconComponent, StateChipComponent, PostDetailComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
<section class="schedule" [class.has-detail]="!!store.openRef()">
  <div class="list-pane">
    <header class="list-head">
      <div class="title-row">
        <h1>Programma</h1>
        <span class="muted small">{{ store.entries().length }} post@if (store.refreshedAt(); as at) { · aggiornato alle {{ time(at) }} }</span>
        <span class="grow"></span>
        <button class="btn" (click)="openImport()" title="Leggi di nuovo la cartella del calendario di Studio"><ri-icon name="download" [size]="16" /> Aggiorna dal calendario</button>
        <button class="btn" (click)="openShift()" title="Sposta tutti i post futuri di qualche giorno"><ri-icon name="calendar" [size]="16" /> Sposta tutto…</button>
      </div>
      <div class="filters">
        @for (f of store.filters; track f.id) {
          <button class="filter" [class.on]="store.filter() === f.id" (click)="store.filter.set(f.id)">{{ f.label }} <b>{{ store.counts()[f.id] }}</b></button>
        }
        <label class="search"><ri-icon name="search" [size]="16" />
          <input type="search" placeholder="Cerca per codice, titolo o testo" [ngModel]="store.query()" (ngModelChange)="store.query.set($event)" aria-label="Cerca un post" />
        </label>
      </div>
    </header>

    <div class="rows" #rows (dragend)="endDrag()">
      @for (group of store.groups(); track group.date) {
        <div class="day" [attr.data-date]="group.date"><span>{{ group.label }}</span></div>
        @for (item of group.items; track item.draft_id) {
          <ng-container *ngTemplateOutlet="row; context: { $implicit: item }" />
        }
      } @empty {
        @if (!store.visibleLoose().length) { <p class="empty">Nessun post con questi filtri.</p> }
      }
      @if (store.visibleLoose().length) {
        <div class="day"><span>Fuori calendario ({{ store.visibleLoose().length }})</span></div>
        @for (item of store.visibleLoose(); track item.draft_id) {
          <ng-container *ngTemplateOutlet="row; context: { $implicit: item }" />
        }
      }
    </div>
  </div>

  @if (store.openRef()) { <ri-post-detail class="detail-pane" /> }
</section>

<ng-template #row let-item>
  <article class="row" tabindex="0" role="button" [attr.aria-label]="'Apri ' + code(item.key, item.title)"
    [class.selected]="item.draft_id === store.detail()?.draft_id"
    [class.dragging]="dragKey() === item.key && !!item.key"
    [class.drop-above]="dropKey() === item.key && dropSide() === 'above'"
    [class.drop-below]="dropKey() === item.key && dropSide() === 'below'"
    [class.movable]="movable(item)"
    [attr.draggable]="movable(item) ? 'true' : null"
    (dragstart)="dragStart($event, item)" (dragover)="dragOver($event, item)" (drop)="drop($event, item)"
    (click)="store.open(item.key ?? item.draft_id)" (keydown.enter)="store.open(item.key ?? item.draft_id)">
    <span class="grip" [class.off]="!movable(item)" [attr.title]="movable(item) ? 'Trascina per cambiare l\\'ordine' : 'Questo post non si può spostare'"><ri-icon name="grip" [size]="16" /></span>
    <img class="thumb" [src]="store.fileUrl(item.thumb)" alt="" loading="lazy" draggable="false" />
    <div class="when"><b>{{ item.when.time ?? '—' }}</b><span>{{ code(item.key, item.key ? 'tuo post' : 'bozza') }}</span></div>
    <div class="what"><strong>{{ item.title }}</strong><span class="muted">{{ item.excerpt }}</span></div>
    <div class="flags">
      @if (item.kind === 'reel') { <span class="flag" title="Reel (video)"><ri-icon name="play" [size]="15" /></span> }
      @if (item.kind === 'story') { <span class="flag" title="Storia"><ri-icon name="story" [size]="15" /></span> }
      @if (item.has_notes) { <span class="flag warn" title="Ha una nota da leggere prima di pubblicare"><ri-icon name="note" [size]="15" /></span> }
      @if (item.edited) { <span class="flag" title="Descrizione modificata da te"><ri-icon name="edit" [size]="15" /></span> }
    </div>
    <ri-state [state]="item.state" />
  </article>
</ng-template>

@if (importOpen()) {
  <div class="modal-back" (click)="importOpen.set(false)"></div>
  <div class="modal" role="dialog" aria-modal="true" aria-label="Aggiorna dal calendario">
    <h2>Aggiorna dal calendario</h2>
    <p class="muted">Legge di nuovo le cartelle del calendario di Studio. I post nuovi arrivano «da approvare»; quelli cambiati sostituiscono la vecchia bozza (che torna da approvare); quelli che hai modificato tu non vengono toccati.</p>
    <label>Cartella del calendario
      <span class="field-row"><input class="input grow" [ngModel]="importDir()" (ngModelChange)="importDir.set($event)" spellcheck="false" />
        <button class="btn" (click)="chooseCalendar()">Scegli…</button></span>
    </label>
    <fieldset class="radios">
      <legend>Orario dei post nuovi</legend>
      <label><input type="radio" name="mode" value="calendario" [ngModel]="importMode()" (ngModelChange)="importMode.set($event)" /> Quello scritto nel calendario</label>
      <label><input type="radio" name="mode" value="fixed" [ngModel]="importMode()" (ngModelChange)="importMode.set($event)" /> Sempre alle
        <input class="input small-input" type="time" [ngModel]="importTime()" (ngModelChange)="importTime.set($event)" [disabled]="importMode() !== 'fixed'" /></label>
    </fieldset>
    @if (importResult(); as r) {
      <div class="result">
        <b>Fatto.</b> {{ summaryText(r) }}
        @if (r.summary.notable.length) {
          <ul>@for (n of r.summary.notable; track n.key) { <li><b>{{ n.key }}</b> {{ n.status }}: {{ n.issues.join('; ') }}</li> }</ul>
        }
      </div>
    }
    <div class="actions end">
      <button class="btn" (click)="importOpen.set(false)">{{ importResult() ? 'Chiudi' : 'Annulla' }}</button>
      <button class="btn primary" (click)="runImport()" [disabled]="store.working() || !importDir().trim()">{{ store.working() ? 'Lavoro…' : 'Aggiorna' }}</button>
    </div>
  </div>
}

@if (shiftOpen()) {
  <div class="modal-back" (click)="shiftOpen.set(false)"></div>
  <div class="modal" role="dialog" aria-modal="true" aria-label="Sposta tutto">
    <h2>Sposta tutto di qualche giorno</h2>
    <p class="muted">Sposta i post non ancora pubblicati, mantenendo l'orario. Quelli già in coda seguono la nuova data da soli.</p>
    <label>Di quanti giorni (negativo = indietro)
      <input class="input small-input" type="number" [ngModel]="shiftDays()" (ngModelChange)="shiftDays.set($event); shiftPreview.set(null)" step="1" min="-365" max="365" />
    </label>
    @if (store.detail()?.key; as key) {
      <label class="check"><input type="checkbox" [ngModel]="shiftFromOpen()" (ngModelChange)="shiftFromOpen.set($event); shiftPreview.set(null)" /> Solo dal post aperto ({{ key }}) in poi</label>
    }
    @if (shiftPreview(); as p) {
      <div class="result">
        @if (p.length) { Si sposterebbero <b>{{ plural(p.length, 'post', 'post') }}</b>: da {{ rangeText(p[0].planned_at) }} @if (p.length > 1) { a {{ rangeText(p[p.length - 1].planned_at) }} } (nuove date). }
        @else { Nessun post da spostare. }
      </div>
    }
    <div class="actions end">
      <button class="btn" (click)="shiftOpen.set(false)">Annulla</button>
      <button class="btn" (click)="previewShift()" [disabled]="!validShift()">Anteprima</button>
      <button class="btn primary" (click)="runShift()" [disabled]="!validShift() || !shiftPreview()?.length || store.working()">Sposta</button>
    </div>
  </div>
}`,
})
export class ScheduleComponent implements AfterViewInit {
  protected readonly code = postCode;
  protected readonly store = inject(Store);
  protected readonly plural = plural;
  private readonly rows = viewChild<ElementRef<HTMLElement>>('rows');

  protected readonly dragKey = signal<string | null>(null);
  protected readonly dropKey = signal<string | null>(null);
  protected readonly dropSide = computed<'above' | 'below'>(() => {
    const list = this.store.entries();
    const from = list.findIndex(i => i.key === this.dragKey());
    const to = list.findIndex(i => i.key === this.dropKey());
    return to < from ? 'above' : 'below';
  });

  protected readonly importOpen = signal(false);
  protected readonly importDir = signal('');
  protected readonly importMode = signal<'calendario' | 'fixed'>('calendario');
  protected readonly importTime = signal('09:00');
  protected readonly importResult = signal<ImportResult | null>(null);

  protected readonly shiftOpen = signal(false);
  protected readonly shiftDays = signal<number>(1);
  protected readonly shiftFromOpen = signal(false);
  protected readonly shiftPreview = signal<Array<{ key: string; planned_at: string | null }> | null>(null);
  protected readonly validShift = computed(() => Number.isInteger(this.shiftDays()) && this.shiftDays() !== 0 && Math.abs(this.shiftDays()) <= 365);

  constructor() {
    // Going through the posts one after the other (approve, then the next opens): keep the open row in view.
    effect(() => {
      const id = this.store.detail()?.draft_id ?? '';
      if (id === this.shownId) return;                // a refresh of the same post must not pull the list back
      this.shownId = id;
      if (id) setTimeout(() => this.rows()?.nativeElement.querySelector('.row.selected')?.scrollIntoView({ block: 'nearest' }));
    });
  }

  private shownId = '';

  ngAfterViewInit(): void {
    // Land on today's posts instead of the very first day of a three-month calendar.
    queueMicrotask(() => {
      const day = firstUpcoming(this.store.groups(), this.store.today());
      const rows = this.rows()?.nativeElement;
      const target = day ? rows?.querySelector<HTMLElement>(`[data-date="${day}"]`) : null;
      // Scroll the list only: scrollIntoView would also move the panes around it.
      if (rows && target) rows.scrollTop = target.offsetTop;
    });
  }

  protected movable(item: PlanItem): boolean {
    return isMovable(item);
  }

  protected time(at: Date): string {
    return at.toLocaleTimeString('it-IT', { hour: '2-digit', minute: '2-digit' });
  }

  // --- drag and drop ----------------------------------------------------------------------

  protected dragStart(event: DragEvent, item: PlanItem): void {
    if (!isMovable(item) || !event.dataTransfer) {
      event.preventDefault();
      return;
    }
    event.dataTransfer.effectAllowed = 'move';
    event.dataTransfer.setData('text/plain', item.key ?? '');
    this.dragKey.set(item.key);
  }

  protected dragOver(event: DragEvent, item: PlanItem): void {
    const from = this.dragKey();
    if (!from || !isMovable(item) || item.key === from) return;
    event.preventDefault();
    if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
    this.dropKey.set(item.key);
  }

  protected drop(event: DragEvent, item: PlanItem): void {
    event.preventDefault();
    const from = this.dragKey();
    this.endDrag();
    if (from && item.key && from !== item.key && isMovable(item)) void this.store.move(from, item.key);
  }

  protected endDrag(): void {
    this.dragKey.set(null);
    this.dropKey.set(null);
  }

  // --- importing the calendar -------------------------------------------------------------

  protected openImport(): void {
    this.importDir.set(this.store.calendarDir());
    this.importResult.set(null);
    this.importOpen.set(true);
  }

  protected async chooseCalendar(): Promise<void> {
    const chosen = await this.store.pickFolder('Cartella del calendario di Studio', this.importDir());
    if (chosen) this.importDir.set(chosen);
  }

  protected async runImport(): Promise<void> {
    const time = this.importMode() === 'fixed' ? this.importTime() : 'calendario';
    const result = await this.store.importCalendar(this.importDir().trim(), time);
    if (result) this.importResult.set(result);
  }

  protected summaryText(result: ImportResult): string {
    const c = result.summary.counts;
    const parts = [
      c['imported'] ? plural(c['imported'], 'post nuovo', 'post nuovi') : '',
      c['updated'] ? plural(c['updated'], 'aggiornato', 'aggiornati') : '',
      c['unchanged'] ? plural(c['unchanged'], 'invariato', 'invariati') : '',
      c['locked'] ? plural(c['locked'], 'non toccato', 'non toccati') : '',
      c['invalid'] ? plural(c['invalid'], 'con problemi', 'con problemi') : '',
    ].filter(Boolean);
    return parts.join(', ') + '.';
  }

  // --- moving everything ------------------------------------------------------------------

  protected openShift(): void {
    this.shiftPreview.set(null);
    this.shiftFromOpen.set(false);
    this.shiftOpen.set(true);
  }

  protected async previewShift(): Promise<void> {
    this.shiftPreview.set(await this.store.shift(this.shiftDays(), this.fromKey(), true));
  }

  protected async runShift(): Promise<void> {
    if (await this.store.shift(this.shiftDays(), this.fromKey(), false)) this.shiftOpen.set(false);
  }

  private fromKey(): string | null {
    return this.shiftFromOpen() ? this.store.detail()?.key ?? null : null;
  }

  protected rangeText(planned: string | null): string {
    return planned ? whenText({ date: planned.slice(0, 10), time: planned.slice(11, 16), weekday: null }, this.store.today()) : '';
  }
}
