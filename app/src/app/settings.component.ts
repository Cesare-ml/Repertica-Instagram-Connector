import { ChangeDetectionStrategy, Component, inject, input } from '@angular/core';
import { BackupCardComponent } from './backup-card.component';
import { BrandCardComponent } from './brand-card.component';
import { Store } from './store.service';
import { IconComponent } from './ui';

/** Where the engine is, which folder holds the data, and how this window fits with the scheduled task. */
@Component({
  selector: 'ri-settings',
  standalone: true,
  imports: [IconComponent, BackupCardComponent, BrandCardComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
<section class="page" [class.setup]="setup()">
  <header class="page-head">
    <h1>{{ setup() ? 'Manca il motore' : 'Impostazioni' }}</h1>
    @if (!setup()) { <p class="muted">Copia di sicurezza, il tuo marchio, cartelle e collegamenti.</p> }
  </header>

  @if (setup()) {
    <div class="card warn-card">
      <h2><ri-icon name="alert" /> {{ store.problem() }}</h2>
      <p>Questa app non pubblica da sola: legge e modifica i dati del motore Python <b>Repertica Instagram Connector</b>, lo stesso che usa l'attività di Windows. Indica la cartella in cui lo hai installato (quella che contiene <code>.venv</code> e <code>src</code>).</p>
      <div class="actions">
        <button class="btn primary big" (click)="chooseEngine()">Scegli la cartella del motore…</button>
        <button class="btn" (click)="store.start()">Riprova</button>
      </div>
    </div>
  } @else {
    <ri-backup-card />
    <ri-brand-card />

    <div class="card">
      <h2>Motore</h2>
      <dl class="facts">
        <dt>Versione</dt><dd>{{ store.hello()?.version }}</dd>
        <dt>Cartella del motore</dt><dd><code>{{ store.engineStatus()?.project_dir }}</code></dd>
        <dt>Cartella dei dati</dt><dd><code>{{ store.hello()?.data_dir }}</code></dd>
        <dt>Account Instagram</dt><dd>@if (store.hello()?.account; as a) { &#64;{{ a }} } @else { <span class="muted">non collegato</span> }
          <br /><button class="btn small" (click)="store.view.set('connections')">Collegamenti e altri account</button></dd>
        <dt>Fuso orario</dt><dd>{{ store.hello()?.timezone }}</dd>
      </dl>
      <div class="actions">
        <button class="btn" (click)="chooseEngine()"><ri-icon name="folder" [size]="15" /> Cambia cartella del motore…</button>
        <button class="btn" (click)="store.restartEngine()"><ri-icon name="refresh" [size]="15" /> Riavvia il motore</button>
      </div>
    </div>

    <div class="card">
      <h2>Come lavorano insieme app e attività di Windows</h2>
      <ul class="plain-list tidy">
        <li>La <b>pubblicazione</b> la fa l'attività di Windows (ogni 5 minuti): con questa finestra chiusa gli invii in coda partono lo stesso.</li>
        <li>Questa finestra serve a <b>vedere, correggere e approvare</b>. Tutto ciò che cambi qui lo vede subito anche l'attività.</li>
        <li>Se cambi la descrizione di un post già approvato, l'approvazione si ritira: devi rileggerlo e approvarlo di nuovo.</li>
        <li>Se cambi la data di un post già in coda, la coda lo segue da sola.</li>
        <li>Gli assistenti collegati (Codex, Claude Code) non hanno uno strumento per approvare: l'approvazione si scrive a mano, post per post, solo qui o nel terminale.</li>
      </ul>
    </div>

    @if ((store.engineStatus()?.log?.length ?? 0) > 0) {
      <div class="card">
        <h2>Messaggi del motore</h2>
        <pre class="log">{{ store.engineStatus()?.log?.join('\\n') }}</pre>
      </div>
    }
  }
</section>`,
})
export class SettingsComponent {
  protected readonly store = inject(Store);
  readonly setup = input(false);

  protected async chooseEngine(): Promise<void> {
    const chosen = await this.store.pickFolder('Cartella del motore (Repertica-Instagram-Connector)', this.store.engineStatus()?.project_dir);
    if (chosen) await this.store.chooseProject(chosen);
  }
}
