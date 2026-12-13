import { ChangeDetectionStrategy, Component, OnDestroy, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { EngineService, toEngineError } from './engine.service';
import { Store } from './store.service';
import { IconComponent } from './ui';

interface SetupState {
  account_id: string;
  instagram: { connected: boolean; username: string | null; expires_at: string | null; no_expiry: boolean };
  hosting: { ready: boolean; bucket: string | null; public_url: string | null };
  scheduler: { installed: boolean | null };
  cloud: { active: boolean; node: boolean };
  windows: boolean;
  job: CloudJob | null;
}
interface CloudJob { kind: 'on' | 'off'; lines: string[]; done: boolean; ok: boolean }

/** "Collegamenti": everything needed to start, with the instructions next to each form. No terminal anywhere. */
@Component({
  selector: 'ri-connections',
  standalone: true,
  imports: [FormsModule, IconComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: [`
    .step { background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 18px 20px; display: grid; gap: 12px; max-width: 820px; }
    .step h2 { display: flex; gap: 10px; align-items: center; margin: 0; font-size: 17px; }
    .num { width: 26px; height: 26px; border-radius: 50%; background: var(--pine); color: #fff; display: grid; place-items: center; font-size: 13px; flex: none; }
    .num.ok { background: var(--ok); }
    .state { margin-left: auto; font-size: 12.5px; font-weight: 600; padding: 3px 10px; border-radius: 20px; background: var(--warn-bg); color: var(--warn); white-space: nowrap; }
    .state.ok { background: var(--ok-bg); color: var(--ok); }
    details { border: 1px solid var(--line); border-radius: 8px; padding: 8px 12px; }
    summary { cursor: pointer; font-weight: 600; }
    ol { padding-left: 20px; display: grid; gap: 7px; line-height: 1.45; }
    .link { display: inline-flex; gap: 6px; align-items: center; flex-wrap: wrap; }
    code { user-select: all; overflow-wrap: anywhere; }
    label.field { display: grid; gap: 5px; font-size: 13px; font-weight: 600; }
    .pair { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
    @media (max-width: 760px) { .pair { grid-template-columns: 1fr; } }
    pre { background: #14252a; color: #e9efe9; border-radius: 8px; padding: 10px 12px; white-space: pre-wrap; max-height: 220px; overflow: auto; font-size: 12.5px; margin: 0; }
  `],
  template: `
<section class="page">
  <header class="page-head">
    <h1>Collegamenti</h1>
    <p class="muted">Quello che serve per usare il programma, in ordine. Chiavi e token restano sul tuo computer e nei tuoi account: nessuno li riceve.</p>
  </header>

  @if (state(); as s) {

  <!-- 1. Instagram -->
  <div class="step">
    <h2><span class="num" [class.ok]="s.instagram.connected">1</span> Instagram
      <span class="state" [class.ok]="s.instagram.connected">{{ s.instagram.connected ? '@' + s.instagram.username : 'da collegare' }}</span></h2>
    <p class="muted">Serve un profilo <b>Creator</b> o <b>Business</b> (si cambia dalle impostazioni di Instagram) e una tua app gratuita su Meta, che ti dà un «token»: la chiave con cui il programma pubblica al posto tuo. Non serve una Pagina Facebook.</p>
    <details [open]="!s.instagram.connected">
      <summary>Come ottenere il token (20–30 minuti, una volta sola)</summary>
      <ol>
        <li>Apri <span class="link"><code>https://developers.facebook.com/apps/</code><button class="btn small" (click)="copy('https://developers.facebook.com/apps/')">Copia</button></span> ed entra con il tuo account Facebook personale (serve solo per accedere, non viene collegato a Instagram).</li>
        <li>Premi <b>Crea un'app</b> e collegala a un <b>portfolio business</b> (se non ne hai uno, lo crei lì, è gratis).</li>
        <li>Come caso d'uso scegli <b>Gestisci i messaggi e i contenuti su Instagram</b>.</li>
        <li>Nell'app apri <b>Casi d'uso → Personalizza → Configurazione API con accesso unificato</b>, poi <b>Crea nuova configurazione</b>.</li>
        <li>Con <b>Modifica permessi</b> lascia attivi: <code>instagram_basic</code>, <code>instagram_content_publish</code>, <code>instagram_manage_insights</code> (statistiche), <code>instagram_manage_comments</code> e <code>instagram_manage_messages</code> (risposte automatiche e chat). Premi <b>Usa questa configurazione</b>. Se chiede un URL di reindirizzamento, va bene un qualsiasi tuo indirizzo https.</li>
        <li>Nell'anteprima scegli la <b>scadenza più lunga</b> del token (se c'è «non scade», scegli quella) e ricordala.</li>
        <li>In <b>Genera token di accesso</b> premi <b>Aggiungi account</b> e invita il tuo profilo come <i>Instagram Tester</i>. Accetta l'invito da instagram.com → Impostazioni → Autorizzazioni sito web → App e siti web → Inviti per tester.</li>
        <li>Premi <b>Genera token</b>, copialo (compare una volta sola) e incollalo qui sotto. L'«ID app» e la «Chiave segreta» non servono.</li>
      </ol>
      <p class="muted small">I nomi nei menu di Meta cambiano ogni tanto. Il token è come una password: non mandarlo a nessuno.</p>
    </details>
    <div class="pair">
      <label class="field">Nome utente Instagram
        <input class="input" [(ngModel)]="igUser" placeholder="@tuonome" autocomplete="off" />
      </label>
      <label class="field">Il token scade tra quanti giorni? (vuoto se non scade)
        <input class="input" [(ngModel)]="igExpires" placeholder="es. 60" inputmode="numeric" autocomplete="off" />
      </label>
    </div>
    <label class="field">Token di Meta
      <input class="input" type="password" [(ngModel)]="igToken" [placeholder]="s.instagram.connected ? 'già salvato: incolla solo se vuoi sostituirlo' : 'incolla qui il token'" autocomplete="off" />
    </label>
    <div class="actions"><button class="btn primary" (click)="connectInstagram()" [disabled]="busy() !== '' || !igUser.trim() || !igToken.trim()">{{ busy() === 'instagram' ? 'Controllo con Instagram…' : s.instagram.connected ? 'Sostituisci il token' : 'Collega Instagram' }}</button></div>
  </div>

  <!-- 2. Hosting -->
  <div class="step">
    <h2><span class="num" [class.ok]="s.hosting.ready">2</span> Immagini online (Cloudflare)
      <span class="state" [class.ok]="s.hosting.ready">{{ s.hosting.ready ? 'collegato' : 'da collegare' }}</span></h2>
    <p class="muted">Instagram scarica le immagini da un indirizzo su internet. Le teniamo in un tuo spazio Cloudflare (R2): il piano gratuito basta.</p>
    <details [open]="!s.hosting.ready && s.instagram.connected">
      <summary>Come creare lo spazio (10 minuti, una volta sola)</summary>
      <ol>
        <li>Crea un account gratuito su <span class="link"><code>https://dash.cloudflare.com/sign-up</code><button class="btn small" (click)="copy('https://dash.cloudflare.com/sign-up')">Copia</button></span></li>
        <li>Nel menu apri <b>R2 Object Storage</b>. La prima volta Cloudflare chiede di attivarlo (può chiedere una carta, il piano gratuito resta gratuito entro i suoi limiti).</li>
        <li><b>Create bucket</b>: dagli un nome, per esempio <code>le-mie-immagini</code>.</li>
        <li>Apri il bucket → <b>Settings</b> → <b>Public Development URL</b> → <b>Enable</b>, scrivi <code>allow</code>. Copia l'indirizzo che compare (<code>https://pub-….r2.dev</code>).</li>
        <li>Torna a R2 → accanto ad <b>API Tokens</b> premi <b>Manage</b> → <b>Create Account API token</b>. Permesso <b>Object Read &amp; Write</b>, solo per il tuo bucket, senza scadenza.</li>
        <li>Copia qui sotto <b>Access Key ID</b>, <b>Secret Access Key</b> (compare una volta sola) e l'indirizzo <b>S3</b> (<code>https://….r2.cloudflarestorage.com</code>).</li>
      </ol>
    </details>
    @if (s.hosting.ready) { <p class="muted small">Bucket <b>{{ s.hosting.bucket }}</b> · {{ s.hosting.public_url }}</p> }
    <details [open]="!s.hosting.ready">
      <summary>{{ s.hosting.ready ? 'Cambia i dati di Cloudflare' : 'Inserisci i dati di Cloudflare' }}</summary>
      <div style="display:grid;gap:10px;margin-top:10px">
        <label class="field">Indirizzo S3<input class="input" [(ngModel)]="r2Address" placeholder="https://xxxxxxxx.r2.cloudflarestorage.com" autocomplete="off" /></label>
        <div class="pair">
          <label class="field">Nome del bucket<input class="input" [(ngModel)]="r2Bucket" placeholder="le-mie-immagini" autocomplete="off" /></label>
          <label class="field">Indirizzo pubblico<input class="input" [(ngModel)]="r2Public" placeholder="https://pub-xxxx.r2.dev" autocomplete="off" /></label>
        </div>
        <div class="pair">
          <label class="field">Access Key ID<input class="input" [(ngModel)]="r2Key" autocomplete="off" /></label>
          <label class="field">Secret Access Key<input class="input" type="password" [(ngModel)]="r2Secret" autocomplete="off" /></label>
        </div>
        <div class="actions" style="margin-top:0"><button class="btn primary" (click)="connectHosting()" [disabled]="busy() !== '' || !r2Address.trim() || !r2Bucket.trim() || !r2Key.trim() || !r2Secret.trim() || !r2Public.trim()">{{ busy() === 'hosting' ? 'Provo a caricare un\\'immagine…' : 'Prova e salva' }}</button></div>
      </div>
    </details>
  </div>

  <!-- 3. Scheduler -->
  <div class="step">
    <h2><span class="num" [class.ok]="s.scheduler.installed">3</span> Pubblicazione automatica
      <span class="state" [class.ok]="s.scheduler.installed">{{ s.scheduler.installed ? 'attiva' : 'non attiva' }}</span></h2>
    <p class="muted">Ogni 5 minuti il computer controlla se c'è un post da pubblicare, anche con questa finestra chiusa.</p>
    <div class="actions">
      @if (s.scheduler.installed) {
        <button class="btn" (click)="scheduler(false)" [disabled]="busy() !== ''">Disattiva</button>
      } @else {
        <button class="btn primary" (click)="scheduler(true)" [disabled]="busy() !== ''">{{ busy() === 'scheduler' ? 'Attivo…' : 'Attiva' }}</button>
      }
    </div>
  </div>

  <!-- 4. Cloud -->
  <div class="step">
    <h2><span class="num" [class.ok]="s.cloud.active">4</span> Pubblica anche a computer spento
      <span class="state" [class.ok]="s.cloud.active">{{ s.cloud.active ? 'attivo' : 'facoltativo' }}</span></h2>
    <p class="muted">Post, risposte ai commenti e statistiche passano al tuo Cloudflare, sul piano gratuito. Il computer serve solo per preparare e approvare i post.</p>
    <details>
      <summary>Prima di attivarlo</summary>
      <ol>
        <li>Fai i passi 1 e 2.</li>
        <li>Installa <b>Node.js</b> da <span class="link"><code>https://nodejs.org</code><button class="btn small" (click)="copy('https://nodejs.org')">Copia</button></span> (versione «LTS»), poi riapri questa app.</li>
        <li>Su Cloudflare apri una volta <b>Workers &amp; Pages</b>: la prima volta ti fa scegliere un nome per il tuo indirizzo <code>workers.dev</code>.</li>
        <li>Premi il tasto qui sotto: si apre il browser, entra in Cloudflare e premi <b>Allow</b>. Ci vogliono alcuni minuti.</li>
      </ol>
    </details>
    @if (!s.cloud.node) { <p class="alert warn"><ri-icon name="alert" [size]="16" /> Su questo computer non trovo Node.js: installalo (vedi «Prima di attivarlo») e riapri l'app.</p> }
    <div class="actions">
      @if (s.cloud.active) {
        <button class="btn" (click)="cloud(false)" [disabled]="running()">Torna a pubblicare dal computer</button>
        <button class="btn" (click)="cloud(true)" [disabled]="running() || !s.cloud.node">Aggiorna il cloud</button>
      } @else {
        <button class="btn primary" (click)="cloud(true)" [disabled]="running() || !s.cloud.node || !s.instagram.connected || !s.hosting.ready">Attiva il cloud</button>
      }
    </div>
    @if (job(); as j) {
      <p class="status-line">@if (!j.done) { <b>In corso… non chiudere l'app.</b> Se si apre il browser, premi «Allow». } @else if (j.ok) { <b>Fatto.</b> } @else { <b>Non è riuscito.</b> }</p>
      <pre aria-live="polite">{{ j.lines.join('\\n') }}</pre>
    }
  </div>

  <!-- 5. More accounts -->
  <div class="step">
    <h2><span class="num">5</span> Altri account Instagram <span class="state ok">facoltativo</span></h2>
    <p class="muted">Ogni account ha post, coda e automazioni separati. Si scelgono in basso a sinistra.</p>
    <details>
      <summary>Prima di aggiungerlo</summary>
      <ol>
        <li>L'account dev'essere Creator o Business.</li>
        <li>Nelle impostazioni di <b>Meta Business</b> aggiungilo tra gli account Instagram e assegnalo allo stesso <b>utente di sistema</b> che usi già: così non devi incollare nessun token.</li>
        <li>Se invece ha un'altra app Meta, genera il suo token come al passo 1 e incollalo.</li>
      </ol>
    </details>
    <div class="pair">
      <label class="field">Nome utente da aggiungere<input class="input" [(ngModel)]="newUser" placeholder="@secondoaccount" autocomplete="off" /></label>
      <label class="field">Token (solo se serve)<input class="input" type="password" [(ngModel)]="newToken" autocomplete="off" /></label>
    </div>
    <div class="actions"><button class="btn" (click)="addAccount()" [disabled]="busy() !== '' || !newUser.trim() || !s.instagram.connected">{{ busy() === 'account' ? 'Controllo…' : 'Aggiungi account' }}</button></div>
  </div>

  } @else {
    <p class="muted">Controllo i collegamenti…</p>
  }
</section>`,
})
export class ConnectionsComponent implements OnInit, OnDestroy {
  private readonly engine = inject(EngineService);
  private readonly store = inject(Store);

  protected readonly state = signal<SetupState | null>(null);
  protected readonly job = signal<CloudJob | null>(null);
  protected readonly busy = signal('');

  protected igUser = '';
  protected igToken = '';
  protected igExpires = '';
  protected r2Address = '';
  protected r2Bucket = '';
  protected r2Key = '';
  protected r2Secret = '';
  protected r2Public = '';
  protected newUser = '';
  protected newToken = '';

  private timer: ReturnType<typeof setInterval> | null = null;

  ngOnInit(): void {
    void this.load().then(() => {
      const s = this.state();
      if (s?.instagram.username) this.igUser = '@' + s.instagram.username;
      if (s?.job && !s.job.done) this.follow();
    });
  }

  ngOnDestroy(): void {
    if (this.timer) clearInterval(this.timer);
  }

  protected running(): boolean {
    const j = this.job();
    return !!j && !j.done;
  }

  private async load(): Promise<void> {
    try {
      const state = await this.engine.call<SetupState>('setup');
      this.state.set(state);
      this.job.set(state.job);
    } catch (error) {
      this.store.toast('bad', toEngineError(error).message);
    }
  }

  protected async copy(text: string): Promise<void> {
    try {
      await navigator.clipboard.writeText(text);
      this.store.toast('ok', 'Indirizzo copiato: incollalo nel browser');
    } catch {
      this.store.toast('info', text);
    }
  }

  private async run(kind: string, work: () => Promise<string>): Promise<void> {
    this.busy.set(kind);
    try {
      this.store.toast('ok', await work());
      await this.load();
      await this.store.reloadHello();
    } catch (error) {
      this.store.toast('bad', toEngineError(error).message);
    } finally {
      this.busy.set('');
    }
  }

  protected connectInstagram(): Promise<void> {
    return this.run('instagram', async () => {
      const result = await this.engine.call<{ username: string }>('connect_instagram',
        { username: this.igUser, token: this.igToken, expires: this.igExpires });
      this.igToken = '';
      return `Collegato @${result.username}`;
    });
  }

  protected connectHosting(): Promise<void> {
    return this.run('hosting', async () => {
      await this.engine.call('connect_hosting', {
        address: this.r2Address, bucket: this.r2Bucket, access_key: this.r2Key, secret_key: this.r2Secret, public_url: this.r2Public });
      this.r2Key = this.r2Secret = '';
      return 'Cloudflare collegato: ho caricato e riletto un\'immagine di prova';
    });
  }

  protected scheduler(install: boolean): Promise<void> {
    return this.run('scheduler', async () => {
      await this.engine.call('scheduler', { install });
      return install ? 'Pubblicazione automatica attivata' : 'Pubblicazione automatica disattivata';
    });
  }

  protected addAccount(): Promise<void> {
    return this.run('account', async () => {
      const result = await this.engine.call<{ account: string }>('add_account', { username: this.newUser, token: this.newToken });
      this.newUser = this.newToken = '';
      await this.store.reloadAccounts();
      return `Aggiunto @${result.account}: sceglilo in basso a sinistra`;
    });
  }

  protected async cloud(on: boolean): Promise<void> {
    if (!on && !await this.store.ask('Spegnere il cloud?', 'Il cloud smette di pubblicare e di rispondere ai commenti. Tornerà a farlo questo computer, che dovrà restare acceso.', 'Spegni il cloud', true)) return;
    try {
      this.job.set(await this.engine.call<CloudJob>('cloud_start', { on }));
      this.follow();
    } catch (error) {
      this.store.toast('bad', toEngineError(error).message);
    }
  }

  /** The cloud takes minutes: ask how it is going until it is done. */
  private follow(): void {
    if (this.timer) clearInterval(this.timer);
    this.timer = setInterval(async () => {
      try {
        const job = await this.engine.call<CloudJob | null>('cloud_job');
        this.job.set(job);
        if (!job || job.done) {
          clearInterval(this.timer!);
          this.timer = null;
          await this.load();
          await this.store.reloadHello();
        }
      } catch {
        // The engine is busy for a moment: the next tick asks again.
      }
    }, 2000);
  }
}
