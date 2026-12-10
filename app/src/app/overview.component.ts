import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { plural, whenText, postCode } from './format';
import type { Brief, Check } from './models';
import { Store } from './store.service';
import { IconComponent, StateChipComponent } from './ui';

/** Is it working, what is waiting for me, what goes out next. */
@Component({
  selector: 'ri-overview',
  standalone: true,
  imports: [IconComponent, StateChipComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
@if (store.overview(); as o) {
<section class="page">
  <header class="page-head">
    <h1>Panoramica</h1>
    <p class="muted">{{ o.local_time }} · ora italiana</p>
  </header>

  <div class="banner" [class.ok]="o.ready" [class.bad]="!o.ready">
    <ri-icon [name]="o.ready ? 'check' : 'alert'" [size]="22" />
    <div>
      @if (o.ready) {
        <strong>Tutto pronto.</strong> Gli invii in coda partono da soli all'orario previsto.
      } @else {
        <strong>Non ancora pronto.</strong> Risolvi le voci rosse qui sotto prima che arrivi il primo orario.
      }
    </div>
  </div>

  @if (pending() > 0) {
    <div class="card cta">
      <div class="grow">
        <h2>{{ plural(pending(), 'post aspetta', 'post aspettano') }} la tua approvazione</h2>
        <p class="muted">Finché non li approvi non vengono pubblicati. Leggi le slide e la descrizione, correggi se serve, poi approva.</p>
      </div>
      <button class="btn primary big" (click)="store.reviewPending()">Rivedi i post da approvare</button>
    </div>
  }

  <div class="stat-row">
    <button class="stat warn" (click)="go('to_approve')"><b>{{ n('to_approve') }}</b><span>da approvare</span></button>
    <button class="stat bad" (click)="go('blocked')"><b>{{ n('blocked') }}</b><span>bloccati</span></button>
    <button class="stat info" (click)="go('approved')"><b>{{ n('approved') }}</b><span>approvati, non in coda</span></button>
    <button class="stat ok" (click)="go('scheduled')"><b>{{ n('scheduled') }}</b><span>in coda</span></button>
    <button class="stat done" (click)="go('published')"><b>{{ n('published') }}</b><span>pubblicati</span></button>
  </div>

  <div class="two-col">
    <div class="card">
      <h2>Prossimi invii</h2>
      @if (o.next_posts.length) {
        <ul class="plain-list">
          @for (p of o.next_posts; track p.key) {
            <li><button class="link" (click)="open(p)"><b>{{ when(p) }}</b> · {{ code(p.key) }} · {{ p.title }}</button></li>
          }
        </ul>
        @if (o.scheduled_total > o.next_posts.length) { <p class="muted small">… e altri {{ o.scheduled_total - o.next_posts.length }} in coda.</p> }
      } @else {
        <p class="muted">Nessun post in coda.</p>
      }
    </div>

    <div class="card">
      <h2>Da guardare</h2>
      @if (o.needs_attention.length) {
        <ul class="plain-list">
          @for (p of o.needs_attention; track p.key) {
            <li><button class="link" (click)="open(p)"><ri-state [state]="p.state" /> {{ code(p.key) }} · {{ p.title }}</button></li>
          }
        </ul>
      } @else {
        <p class="muted">Niente che richieda attenzione.</p>
      }
    </div>
  </div>

  <div class="card">
    <h2>Controlli</h2>
    <ul class="checks">
      @for (c of o.checks; track c.id) {
        <li [class]="'check-' + c.status">
          <span class="mark">{{ mark(c) }}</span>
          <div><span>{{ c.detail }}</span>@if (c.status !== 'ok') {
            @if (connectable(c.id)) { <div class="action-line"><button class="btn small" (click)="store.view.set('connections')">Vai a Collegamenti</button></div> }
            @else if (c.action) { <div class="action-line">{{ c.action }}</div> }
          }</div>
        </li>
      }
    </ul>
  </div>

  @if (o.last_published.length) {
    <div class="card">
      <h2>Ultimi pubblicati</h2>
      <ul class="plain-list">
        @for (p of o.last_published; track p.key) { <li><button class="link" (click)="open(p)">{{ when(p) }} · {{ code(p.key) }} · {{ p.title }}</button></li> }
      </ul>
    </div>
  }
</section>
}`,
})
export class OverviewComponent {
  protected readonly code = postCode;
  protected readonly store = inject(Store);
  protected readonly plural = plural;
  protected readonly pending = computed(() => this.store.overview()?.calendar['to_approve'] ?? 0);

  protected n(state: string): number {
    return this.store.overview()?.calendar[state] ?? 0;
  }

  protected go(filter: string): void {
    this.store.filter.set(filter);
    this.store.query.set('');
    this.store.view.set('schedule');
  }

  protected open(brief: Brief): void {
    const entry = brief.key ? this.store.entries().find(i => i.key === brief.key) : null;
    if (entry) void this.store.show(entry);
  }

  protected when(brief: Brief): string {
    const p = brief.planned_at;
    return p ? whenText({ date: p.slice(0, 10), time: p.slice(11, 16), weekday: null }, this.store.today()) : 'Senza data';
  }

  /** Problems the Collegamenti screen can fix: no terminal instructions for those. */
  protected connectable(id: string): boolean {
    return ['instagram', 'token', 'hosting', 'scheduler', 'cloud'].includes(id);
  }

  protected mark(check: Check): string {
    return check.status === 'ok' ? '✓' : check.status === 'warn' ? '!' : '✕';
  }
}
