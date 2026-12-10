import { Injectable, inject, signal } from '@angular/core';
import { getVersion } from '@tauri-apps/api/app';
import { invoke } from '@tauri-apps/api/core';
import { EngineService, inTauri, toEngineError } from './engine.service';
import { Store } from './store.service';

const EVERY_MS = 6 * 60 * 60 * 1000;

interface UpdateInfo { available: boolean; version: string | null; notes: string; download: boolean }

/** Looks for a newer release on GitHub and says so; installs it only when the owner presses the button. */
@Injectable({ providedIn: 'root' })
export class UpdateService {
  private readonly store = inject(Store);
  private readonly engine = inject(EngineService);

  readonly current = signal<string | null>(null);
  readonly available = signal<UpdateInfo | null>(null);
  readonly installing = signal(false);

  async start(): Promise<void> {
    if (inTauri()) this.current.set(await getVersion());
    await this.check(true);
    setInterval(() => void this.check(false), EVERY_MS);
  }

  private version(): string | null {
    return this.current() ?? this.store.hello()?.version ?? null;
  }

  private async check(announce: boolean): Promise<void> {
    const current = this.version();
    if (!current) return;
    try {
      const info = await this.engine.call<UpdateInfo>('update_check', { current });
      this.available.set(info.available ? info : null);
      if (info.available && announce) this.store.toast('info', `È disponibile la versione ${info.version}: trovi il tasto in basso a sinistra.`);
    } catch {
      // No connection: looking for updates must never get in the way of the app.
    }
  }

  async install(): Promise<void> {
    const info = this.available();
    const current = this.version();
    if (!info || !current || this.installing()) return;
    if (!info.download) {
      this.store.toast('info', 'Questa versione non ha ancora un installer per il tuo computer: riprova più tardi.');
      return;
    }
    const mac = navigator.userAgent.includes('Mac');
    const ok = await this.store.ask(`Aggiornare alla versione ${info.version}?`,
      mac ? 'Scarico il file da GitHub e lo apro: trascina l\'app nella cartella Applicazioni, sostituendo quella vecchia. Questa finestra si chiude.'
        : 'Scarico l\'installer da GitHub e lo apro. L\'app si chiude per farsi sostituire: segui l\'installazione e riaprila. I tuoi post non si toccano.',
      'Scarica e installa');
    if (!ok) return;
    this.installing.set(true);
    try {
      await this.engine.call('update_install', { current });
      if (inTauri()) await invoke('app_quit');
    } catch (error) {
      this.installing.set(false);
      this.store.toast('bad', toEngineError(error).message);
    }
  }
}
