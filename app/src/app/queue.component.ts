import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { plural, whenText, postCode } from './format';
import type { PlanItem, QueueJob } from './models';
import { Store } from './store.service';
import { IconComponent, StateChipComponent } from './ui';

const JOB_LABELS: Record<string, string> = {
  scheduled: 'In coda', running: 'In invio', published: 'Pubblicato', cancelled: 'Annullato',
  missed: 'Saltato (in ritardo)', failed: 'Non inviato', needs_review: 'Da verificare',
};

/** What will go out and when, what already did, and what is approved but not queued. */
@Component({
  selector: 'ri-queue',
  standalone: true,
  imports: [IconComponent, StateChipComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
<section class="page">
  <header class="page-head">
    <h1>Coda di pubblicazione</h1>
    <p class="muted">Gli invii partono da soli all'orario previsto, anche con questa finestra chiusa{{ store.hello()?.cloud ? ': li pubblica il cloud, anche a PC spento.' : ': serve il PC acceso e con la sessione aperta.' }}</p>
  </header>

  <div class="stat-row">
    <div class="stat ok"><b>{{ count('scheduled') }}</b><span>in coda</span></div>
    <div class="stat done"><b>{{ count('published') }}</b><span>pubblicati</span></div>
    <div class="stat bad"><b>{{ count('missed') + count('failed') }}</b><span>saltati o non inviati</span></div>
    <div class="stat"><b>{{ count('cancelled') }}</b><span>annullati</span></div>
  </div>

  @if (misaligned().length) {
    <div class="card warn-card">
      <h2><ri-icon name="alert" /> Orario cambiato: la coda non è allineata</h2>
      <p>Per questi post la data è cambiata ma l'invio in coda ha ancora la vecchia. Finché non li riallinei usciranno all'orario vecchio.</p>
      <ul class="plain-list">
        @for (item of misaligned(); track item.draft_id) {
          <li><b>{{ code(item.key) }}</b> {{ item.title }} <span class="muted">→ {{ when(item) }}</span></li>
        }
      </ul>
      <div class="actions"><button class="btn primary" (click)="realign()" [disabled]="store.working()">Riallinea la coda</button></div>
    </div>
  }

  @if (waiting().length) {
    <div class="card">
      <h2>Approvati ma non in coda ({{ waiting().length }})</h2>
      <p class="muted">Sono approvati ma non usciranno finché non li metti in coda.</p>
      <ul class="plain-list">
        @for (item of waiting(); track item.draft_id) {
          <li><b>{{ code(item.key) }}</b> {{ item.title }} <span class="muted">· {{ when(item) }}</span>
            <button class="btn small" (click)="store.queuePost(item.key!)" [disabled]="store.working()">Metti in coda</button></li>
        }
      </ul>
      @if (waiting().length > 1) { <div class="actions"><button class="btn" (click)="queueAll()" [disabled]="store.working()">Metti in coda tutti e {{ waiting().length }}</button></div> }
    </div>
  }

  <div class="card">
    <h2>Prossimi invii ({{ upcoming().length }})</h2>
    @if (upcoming().length) {
      <ul class="jobs">
        @for (job of upcoming(); track job.id) {
          <li class="job">
            <img class="thumb small" [src]="store.fileUrl(job.thumb)" alt="" loading="lazy" />
            <div class="when"><b>{{ jobTime(job) }}</b><span>{{ code(job.key) }}</span></div>
            <div class="what"><strong>{{ job.title }}</strong><span class="muted">{{ jobDay(job) }}</span></div>
            <ri-state [state]="job.state ?? 'scheduled'" />
            <button class="btn small" (click)="store.open(job.key ?? job.draft_id); store.view.set('schedule')">Apri</button>
            <button class="btn small danger" (click)="store.cancelJob(job.id, code(job.key, job.title))" [disabled]="store.working()">Annulla</button>
          </li>
        }
      </ul>
    } @else {
      <p class="muted">Nessun invio in coda. Approva i post dalla schermata Programma: dopo l'approvazione vanno in coda da soli.</p>
    }
  </div>

  @if (history().length) {
    <div class="card">
      <h2>Storia</h2>
      <ul class="jobs">
        @for (job of history(); track job.id) {
          <li class="job">
            <img class="thumb small" [src]="store.fileUrl(job.thumb)" alt="" loading="lazy" />
            <div class="when"><b>{{ jobTime(job) }}</b><span>{{ code(job.key) }}</span></div>
            <div class="what"><strong>{{ job.title }}</strong><span class="muted">{{ jobDay(job) }}@if (job.last_error) { · {{ job.last_error }} }</span></div>
            <span class="chip" [class]="'tone-' + jobTone(job.status)">{{ label(job.status) }}</span>
          </li>
        }
      </ul>
    </div>
  }
</section>`,
})
export class QueueComponent {
  protected readonly code = postCode;
  protected readonly store = inject(Store);
  protected readonly plural = plural;

  private readonly byKey = computed(() => new Map(this.store.entries().map(i => [i.key, i] as const)));
  protected readonly misaligned = computed(() => (this.store.queue()?.misaligned ?? []).map(k => this.byKey().get(k)).filter((i): i is PlanItem => !!i));
  protected readonly waiting = computed(() => (this.store.queue()?.approved_not_queued ?? []).map(k => this.byKey().get(k)).filter((i): i is PlanItem => !!i && !!i.key));
  protected readonly upcoming = computed(() => (this.store.queue()?.jobs ?? []).filter(j => j.status === 'scheduled' || j.status === 'running'));
  protected readonly history = computed(() => (this.store.queue()?.jobs ?? []).filter(j => j.status !== 'scheduled' && j.status !== 'running').slice(0, 60));

  protected count(status: string): number {
    return this.store.queue()?.counts[status] ?? 0;
  }

  protected label(status: string): string {
    return JOB_LABELS[status] ?? status;
  }

  protected jobTone(status: string): string {
    return status === 'published' ? 'done' : status === 'cancelled' ? 'info' : status === 'running' ? 'info' : 'bad';
  }

  protected when(item: PlanItem): string {
    return whenText(item.when, this.store.today());
  }

  protected jobTime(job: QueueJob): string {
    return job.publish_at_local ? job.publish_at_local.slice(11, 16) : '';
  }

  protected jobDay(job: QueueJob): string {
    return job.publish_at_local ? whenText({ date: job.publish_at_local.slice(0, 10), time: null, weekday: null }, this.store.today()).replace(/ · $/, '') : '';
  }

  protected async realign(): Promise<void> {
    const keys = this.misaligned().map(i => i.key!).filter(Boolean);
    await this.store.queueMany(keys);
  }

  protected async queueAll(): Promise<void> {
    const keys = this.waiting().map(i => i.key!);
    const ok = await this.store.ask('Mettere in coda tutti?',
      `${plural(keys.length, 'post approvato verrà messo', 'post approvati verranno messi')} in coda alla data che vedi nella lista. Se ne avevi tolto qualcuno dalla coda di proposito, usa invece il pulsante «Metti in coda» sui singoli post.`,
      'Metti in coda');
    if (ok) await this.store.queueMany(keys);
  }
}
