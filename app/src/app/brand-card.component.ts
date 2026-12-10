import { ChangeDetectionStrategy, Component, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { EngineService, toEngineError } from './engine.service';
import { Store } from './store.service';

interface Brand { name: string; shown_name: string; has_logo: boolean; preview: string }

/** "Il tuo marchio": the name and logo on the slides the program draws. */
@Component({
  selector: 'ri-brand-card',
  standalone: true,
  imports: [FormsModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: [`
    .cols { display: flex; flex-wrap: wrap; gap: 20px; align-items: flex-start; }
    .form { flex: 1; min-width: 240px; display: grid; gap: 10px; }
    img { width: 180px; border: 1px solid var(--line); border-radius: 8px; }
    label { display: grid; gap: 5px; font-size: 13px; font-weight: 600; }
  `],
  template: `
<div class="card">
  <h2>Il tuo marchio</h2>
  <p class="muted">Compare sulle slide con testo che il programma disegna per te (per esempio quelle preparate da un assistente IA). Le tue foto e i tuoi video non vengono mai toccati.</p>
  @if (state(); as s) {
    <div class="cols">
      <div class="form">
        <label>Nome sulle slide
          <input class="input" [(ngModel)]="name" maxlength="40" [placeholder]="s.shown_name || 'Il tuo nome'" />
        </label>
        <div class="actions" style="margin-top:0">
          <button class="btn primary" (click)="save()" [disabled]="busy()">Salva il nome</button>
          <button class="btn" (click)="chooseLogo()" [disabled]="busy()">Scegli il logo…</button>
          @if (s.has_logo) { <button class="btn ghost" (click)="removeLogo()" [disabled]="busy()">Togli il logo</button> }
        </div>
        <p class="muted small">{{ s.has_logo ? 'Il logo prende il posto del nome in alto.' : 'Il logo ideale è un PNG con lo sfondo trasparente.' }}</p>
      </div>
      <img [src]="store.fileUrl(s.preview) + (version() ? cacheBuster() : '')" alt="Anteprima di una slide" />
    </div>
  }
</div>`,
})
export class BrandCardComponent implements OnInit {
  protected readonly store = inject(Store);
  private readonly engine = inject(EngineService);
  protected readonly state = signal<Brand | null>(null);
  protected readonly busy = signal(false);
  protected readonly version = signal(0);
  protected name = '';

  ngOnInit(): void {
    void this.run('brand', {});
  }

  /** The preview keeps the same file name: tell the window it is a new picture. */
  protected cacheBuster(): string {
    const url = this.store.fileUrl(this.state()?.preview);
    return `${url.includes('?') ? '&' : '?'}v=${this.version()}`;
  }

  private async run(method: string, params: Record<string, unknown>, done?: string): Promise<void> {
    this.busy.set(true);
    try {
      const brand = await this.engine.call<Brand>(method, params);
      this.name = brand.name;
      this.state.set(brand);
      if (done) {
        this.version.update(v => v + 1);
        this.store.toast('ok', done);
      }
    } catch (error) {
      this.store.toast('bad', toEngineError(error).message);
    } finally {
      this.busy.set(false);
    }
  }

  protected save(): Promise<void> {
    return this.run('brand_save', { name: this.name }, 'Salvato');
  }

  protected async chooseLogo(): Promise<void> {
    const logo = await this.engine.pickImage('Scegli il tuo logo');
    if (logo) await this.run('brand_save', { name: this.name, logo }, 'Logo salvato');
  }

  protected removeLogo(): Promise<void> {
    return this.run('brand_save', { name: this.name, remove_logo: true }, 'Logo tolto');
  }
}
