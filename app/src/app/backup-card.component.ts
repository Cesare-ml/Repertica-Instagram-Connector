import { ChangeDetectionStrategy, Component, OnInit, inject, signal } from '@angular/core';
import { EngineService, toEngineError } from './engine.service';
import { Store } from './store.service';
import { IconComponent } from './ui';

interface Backup { enabled: boolean; folder: string; last: string | null; error: string | null; default_folder: string; new_files?: number }

/** "Copia di sicurezza": where the daily copy goes, when it was last made, and how to bring it back. */
@Component({
  selector: 'ri-backup-card',
  standalone: true,
  imports: [IconComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
<div class="card">
  <h2>Copia di sicurezza</h2>
  @if (state(); as s) {
    <p>Ogni giorno copio post, immagini, video e cronologia in un'altra cartella. Chiavi e token non vengono copiati.</p>
    <dl class="facts">
      <dt>Copia automatica</dt><dd>{{ s.enabled ? 'attiva' : 'spenta' }}</dd>
      <dt>Cartella</dt><dd><code>{{ s.folder }}</code></dd>
      <dt>Ultima copia</dt><dd>{{ s.last ? when(s.last) : 'non ancora fatta' }}</dd>
    </dl>
    @if (s.error) { <p class="alert bad"><ri-icon name="alert" [size]="16" /> {{ s.error }}</p> }
    @if (s.folder === s.default_folder) {
      <p class="muted small">È sullo stesso computer: per proteggerti anche da un guasto, scegli un disco esterno o una cartella di OneDrive, Google Drive o iCloud.</p>
    }
    <div class="actions">
      <button class="btn primary" (click)="now()" [disabled]="busy()">{{ busy() ? 'Copio…' : 'Fai una copia adesso' }}</button>
      <button class="btn" (click)="choose()" [disabled]="busy()"><ri-icon name="folder" [size]="15" /> Cambia cartella…</button>
      <button class="btn" (click)="toggle(!s.enabled)" [disabled]="busy()">{{ s.enabled ? 'Spegni la copia automatica' : 'Riattiva la copia automatica' }}</button>
      <button class="btn ghost" (click)="restore()" [disabled]="busy()">Ripristina da una copia…</button>
    </div>
  } @else {
    <p class="muted">Controllo…</p>
  }
</div>`,
})
export class BackupCardComponent implements OnInit {
  private readonly engine = inject(EngineService);
  private readonly store = inject(Store);
  protected readonly state = signal<Backup | null>(null);
  protected readonly busy = signal(false);

  ngOnInit(): void {
    void this.run(() => this.engine.call<Backup>('backup'));
  }

  protected when(iso: string): string {
    return new Date(iso).toLocaleString('it-IT', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' });
  }

  private async run(work: () => Promise<Backup>, done?: string): Promise<void> {
    this.busy.set(true);
    try {
      this.state.set(await work());
      if (done) this.store.toast('ok', done);
    } catch (error) {
      this.store.toast('bad', toEngineError(error).message);
    } finally {
      this.busy.set(false);
    }
  }

  protected now(): Promise<void> {
    return this.run(() => this.engine.call<Backup>('backup_now'), 'Copia fatta');
  }

  protected toggle(enabled: boolean): Promise<void> {
    return this.run(() => this.engine.call<Backup>('backup_set', { enabled }));
  }

  protected async choose(): Promise<void> {
    const folder = await this.engine.pickFolder('Dove metto la copia di sicurezza?', this.state()?.folder);
    if (folder) await this.run(() => this.engine.call<Backup>('backup_set', { folder }), 'Cartella cambiata: premi «Fai una copia adesso»');
  }

  protected async restore(): Promise<void> {
    const folder = await this.engine.pickFolder('Scegli la cartella della copia di sicurezza', this.state()?.folder);
    if (!folder) return;
    const ok = await this.store.ask('Ripristinare da questa copia?',
      'Post e cronologia tornano come al momento della copia. Quello che hai fatto dopo non ci sarà (ne tengo da parte una versione). '
      + 'Nessun post resterà in coda: controlla il profilo e rimettili in coda tu.', 'Ripristina', true);
    if (!ok) return;
    this.busy.set(true);
    try {
      const result = await this.engine.call<{ posts: number; taken_out_of_queue: number }>('backup_restore', { folder });
      this.store.toast('ok', `Ripristinati ${result.posts} post. Tolti dalla coda: ${result.taken_out_of_queue}.`);
      await this.store.refresh();
    } catch (error) {
      this.store.toast('bad', toEngineError(error).message);
    } finally {
      this.busy.set(false);
    }
  }
}
