import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { AutomationEditorComponent } from './automation-editor.component';
import { activeCount, engineAlerts, runLine, sortItems, stamp, statusLook, tallies } from './automations';
import type { AutomationItem } from './models';
import { Store } from './store.service';
import { IconComponent } from './ui';

/** Comment automations: the engine's state at the top, each automation as a card, and the editor when one is opened. */
@Component({
  selector: 'ri-automations',
  standalone: true,
  imports: [FormsModule, IconComponent, AutomationEditorComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
@if (store.automationRef()) {
  <ri-automation-editor />
} @else {
<section class="page">
  <header class="page-head">
    <div class="title-row">
      <h1>Automazioni dei commenti</h1>
      <span class="grow"></span>
      <button class="btn primary big" (click)="store.openAutomation('new')">Nuova automazione</button>
    </div>
    <p class="muted">Quando qualcuno commenta un tuo post o reel con una parola che hai scelto, rispondi in automatico: sotto il commento e con un messaggio privato che porta il link.</p>
  </header>

  @if (store.automationsProblem(); as problem) {
    <p class="alert bad"><ri-icon name="alert" [size]="16" /> Non riesco a leggere le automazioni: {{ problem }}</p>
  }

  @if (screen(); as s) {
    <section class="card engine" aria-label="Stato delle automazioni">
      <div class="engine-head">
        <span class="chip" [class]="'tone-' + engineTone()">{{ engineLabel() }}</span>
        <span class="muted small">Messaggi nell'ultima ora: <b>{{ s.engine.sent_last_hour }}</b> su {{ s.engine.max_per_hour }}</span>
        <span class="grow"></span>
        <button class="btn small" (click)="togglePause()" [disabled]="store.working()">{{ s.engine.paused ? 'Togli la pausa' : 'Pausa generale' }}</button>
      </div>
      @for (alert of alerts(); track alert.text) {
        <p class="alert" [class]="alert.tone"><ri-icon name="alert" [size]="16" /> {{ alert.text }}</p>
      }
      @if (s.engine.blocked || s.engine.throttled) {
        <div class="actions"><button class="btn small" (click)="clearAlert()" [disabled]="store.working()">Togli l'avviso e riprova</button></div>
      }
      @if (run(); as line) { <p class="muted small">{{ line }}</p> }
      <details class="limit">
        <summary>Limite orario: {{ s.engine.max_per_hour }} messaggi</summary>
        <div class="limit-row">
          <input class="input small-input" type="number" min="1" [max]="s.limits.max_per_hour" step="1" [ngModel]="limitValue()" (ngModelChange)="limitDraft.set($event)" aria-label="Messaggi al massimo in un'ora" />
          <button class="btn small" (click)="saveLimit()" [disabled]="!limitOk() || store.working()">Salva il limite</button>
          <span class="muted small">Da 1 a {{ s.limits.max_per_hour }}. Più è basso, più sembra naturale e meno rischia di essere frenato da Instagram.</span>
        </div>
      </details>
    </section>

    @if (s.items.length) {
      <ul class="auto-list">
        @for (item of items(); track item.id) {
          <li class="card auto-card">
            <div class="auto-top">
              <div class="grow what">
                <strong class="auto-name">{{ item.name }}</strong>
                <span class="muted small">{{ postLine(item) }}</span>
              </div>
              <span class="chip" [class]="'tone-' + look(item).tone" [attr.title]="look(item).hint">{{ look(item).label }}</span>
            </div>
            <p class="muted small keywords">Scatta su: @for (word of shown(item); track word) { <span class="tag">{{ word }}</span> } @if (item.keywords.length > 4) { <span>e altre {{ item.keywords.length - 4 }}</span> }</p>
            <div class="tallies">
              @for (t of tallyOf(item); track t.label) { <span class="tally" [class]="'tone-' + (t.tone ?? 'muted')"><b>{{ t.value }}</b> {{ t.label }}</span> }
            </div>
            @if (item.last_poll_error) {
              <p class="alert bad"><ri-icon name="alert" [size]="16" /> Non riesco a leggere i commenti: {{ item.last_poll_error }}</p>
            }
            @if (item.counts.failed + item.counts.uncertain > 0) {
              <p class="alert bad"><ri-icon name="alert" [size]="16" /> {{ item.counts.failed + item.counts.uncertain }} da controllare: aprila e guarda la storia.</p>
            }
            <div class="actions">
              <button class="btn primary" (click)="store.openAutomation(item.id)">{{ item.status === 'draft' ? 'Controlla e attiva' : 'Apri' }}</button>
              @if (item.can_pause) { <button class="btn" (click)="store.pauseAutomation(item)" [disabled]="store.working()">Metti in pausa</button> }
              @if (item.can_resume) { <button class="btn" (click)="store.resumeAutomation(item)" [disabled]="store.working()">Riprendi</button> }
            </div>
          </li>
        }
      </ul>
    } @else {
      <section class="card cta">
        <div class="grow">
          <h2>Nessuna automazione ancora</h2>
          <p>Scegli un post, indica le parole che contano (per esempio «info» o «link») e scrivi il messaggio da inviare. La provi subito qui, senza inviare nulla: parte solo quando la attivi tu.</p>
        </div>
        <button class="btn primary big" (click)="store.openAutomation('new')">Crea la prima</button>
      </section>
    }

    <details class="card how">
      <summary><b>Come funziona e cosa serve</b></summary>
      <ul class="plain-list tidy">
        <li>Il controllo dei commenti lo fa l'attività di Windows <b>ogni 5 minuti</b>, insieme alla pubblicazione: la risposta arriva entro pochi minuti, e solo se il PC è acceso e con la sessione aperta. Se era spento, risponde appena si riaccende (ai commenti non più vecchi di 7 giorni).</li>
        <li>Risponde ai commenti <b>scritti dopo l'attivazione</b>, a meno che tu non scelga di recuperare anche quelli degli ultimi 7 giorni. Quelli scritti mentre è in pausa non ricevono risposta.</li>
        <li>Il messaggio privato è la «risposta privata» di Instagram: <b>uno solo per commento</b>, solo a chi ha commentato, e solo entro 7 giorni. Non si può scrivere a chi non ha commentato.</li>
        <li>Finché l'app Meta è in modalità sviluppo, Instagram consegna i messaggi solo agli account che hanno un ruolo nell'app (per esempio un secondo account di prova). Per scrivere a chiunque servono l'approvazione dei permessi di messaggistica e la verifica dell'azienda.</li>
        <li>Scrivi il messaggio in modo che sia chiaro che è automatico. Se Instagram chiede di rallentare, l'invio si ferma 15 minuti da solo.</li>
        <li>Nulla parte finché non attivi tu, scrivendo la frase di conferma. Gli assistenti collegati (Codex, Claude Code) non possono né creare né attivare automazioni.</li>
        <li>Prima di attivarne una vera, provala con un secondo account: il tuo stesso account viene saltato.</li>
      </ul>
    </details>
  } @else if (!store.automationsProblem()) {
    <p class="muted">Carico le automazioni…</p>
  }
</section>
}`,
})
export class AutomationsComponent {
  protected readonly store = inject(Store);
  protected readonly screen = this.store.automations;
  protected readonly limitDraft = signal<number | null>(null);

  private readonly timezone = computed(() => this.screen()?.timezone ?? 'Europe/Rome');
  protected readonly items = computed(() => sortItems(this.screen()?.items ?? []));
  protected readonly working = computed(() => activeCount(this.screen()?.items ?? []) > 0);
  protected readonly alerts = computed(() => {
    const engine = this.screen()?.engine;
    return engine ? engineAlerts(engine, this.timezone(), this.working()) : [];
  });
  protected readonly run = computed(() => runLine(this.screen()?.engine.last_run, this.timezone()));
  protected readonly engineTone = computed(() => (this.screen()?.engine.paused ? 'warn' : this.working() ? 'ok' : 'muted'));
  protected readonly engineLabel = computed(() => (this.screen()?.engine.paused ? 'In pausa generale' : this.working() ? 'In funzione' : 'Nessuna automazione attiva'));
  protected readonly limitValue = computed(() => this.limitDraft() ?? this.screen()?.engine.max_per_hour ?? 100);
  protected readonly limitOk = computed(() => {
    const value = this.limitDraft();
    const top = this.screen()?.limits.max_per_hour ?? 750;
    return value !== null && Number.isInteger(value) && value >= 1 && value <= top && value !== this.screen()?.engine.max_per_hour;
  });

  protected look(item: AutomationItem) {
    return statusLook(item.status, this.screen()?.engine.paused === true);
  }

  protected tallyOf(item: AutomationItem) {
    return tallies(item);
  }

  protected shown(item: AutomationItem): string[] {
    return item.keywords.slice(0, 4);
  }

  protected postLine(item: AutomationItem): string {
    const since = (item.status === 'active' || item.status === 'paused') && item.activated_at ? ` · attiva dal ${stamp(item.activated_at, this.timezone())}` : '';
    return `${item.media_label || 'Post ' + item.media_id}${since}`;
  }

  protected async togglePause(): Promise<void> {
    const paused = this.screen()?.engine.paused ?? false;
    if (!paused) {
      const ok = await this.store.ask('Mettere tutto in pausa?',
        'Nessuna automazione risponde finché non togli la pausa. I commenti scritti nel frattempo non riceveranno risposta quando riprende.', 'Pausa generale');
      if (!ok) return;
    }
    await this.store.setAutomationEngine({ paused: !paused });
  }

  protected async clearAlert(): Promise<void> {
    await this.store.setAutomationEngine({ clear_alert: true });
  }

  protected async saveLimit(): Promise<void> {
    const value = this.limitDraft();
    if (value !== null && this.limitOk() && await this.store.setAutomationEngine({ max_per_hour: value })) this.limitDraft.set(null);
  }
}
