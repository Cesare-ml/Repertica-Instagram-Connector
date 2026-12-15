import { ChangeDetectionStrategy, Component, computed, inject, input, output, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Chat, byteCount, canSend, canWrite, channelName, userName } from './chats';
import { EngineService } from './engine.service';
import { Store } from './store.service';

@Component({
  selector: 'ri-reply-editor',
  standalone: true,
  imports: [FormsModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: [`
    .reply { display: grid; gap: 8px; margin: 14px 0; padding: 14px; border: 1px solid #dfcfda;
      border-radius: 12px; background: #f9f3f7; }
    .reply-line { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
    .reply-line strong { color: var(--pine); }
    .reply textarea { resize: vertical; line-height: 1.5; min-height: 82px; }
    .alert { margin: 0; }
    .over { color: var(--bad); }
  `],
  template: `
    @let c = chat();
    @let d = c.draft;
    @if (d || writable()) {
      <div class="reply">
        <div class="reply-line">
          <strong class="grow">{{ d ? d.author === 'assistant' ? 'Bozza dell’assistente' : 'La tua bozza' : 'Scrivi una risposta' }}</strong>
          @if (d) { <span class="muted small">{{ d.updated_at }}</span> }
        </div>
        @if (d && d.status !== 'pending') {
          <p class="alert warn">Invio da verificare. Controlla la conversazione su {{ channel(c) }} prima di archiviare la bozza. Non verrà reinviata.</p>
        } @else if (!c.reply_window_until) {
          <p class="alert warn">Sono trascorse 24 ore. Puoi copiare il testo e rispondere da {{ channel(c) }}.</p>
        } @else if (d?.stale || conflict()) {
          <p class="alert warn">La conversazione, le istruzioni o la bozza sono cambiate. Rileggi prima di salvare una nuova versione.</p>
        }
        <textarea aria-label="Testo della risposta" class="input" rows="4" placeholder="Scrivi qui o attendi la bozza di ChatGPT…"
          [ngModel]="value()" (ngModelChange)="edit($event)" [readOnly]="busy() || !writable() || conflict()"></textarea>
        <div class="reply-line">
          <span class="muted small grow" [class.over]="bytes() > 1000">{{ bytes() }} / 1000 byte</span>
          @if (value()) { <button class="btn small" (click)="copy()">Copia testo</button> }
          @if (d) {
            <button class="btn small danger" [disabled]="busy()" (click)="discard(false)">{{ d.status === 'pending' ? 'Scarta' : 'Archivia' }}</button>
            @if (d.status === 'pending' && writable() && revision()) {
              <button class="btn small" [disabled]="busy()" (click)="discard(true)">Fai riscrivere</button>
            }
          }
        </div>
        @if (conflict()) {
          <button class="btn" (click)="editing.set(null)">Ricarica il testo salvato</button>
        } @else if (writable()) {
          <div class="reply-line">
            @if (sendable()) {
              <span class="muted small grow">Controlla il testo prima di confermare.</span>
              <button class="btn primary" [disabled]="busy()" (click)="send()">Invia su {{ channel(c) }}…</button>
            } @else {
              <span class="muted small grow">Il salvataggio non invia il messaggio.</span>
              <button class="btn primary" [disabled]="busy() || !bytes() || bytes() > 1000" (click)="save()">Salva bozza</button>
            }
          </div>
        }
      </div>
    }
  `,
})
export class ReplyEditorComponent {
  private readonly engine = inject(EngineService);
  private readonly store = inject(Store);
  readonly chat = input.required<Chat>();
  readonly revision = input.required<string>();
  readonly changed = output<void>();
  protected readonly busy = signal(false);
  protected readonly channel = channelName;
  protected readonly editing = signal<{ source: string; text: string } | null>(null);
  private readonly source = computed(() => JSON.stringify([this.chat().id, this.chat().last_message_id,
    this.chat().draft?.id, this.revision()]));
  protected readonly conflict = computed(() => !!this.editing() && this.editing()?.source !== this.source());
  protected readonly value = computed(() => this.editing()?.text ?? this.chat().draft?.text ?? '');
  protected readonly bytes = computed(() => byteCount(this.value()));
  protected readonly writable = computed(() => canWrite(this.chat()) && (!this.chat().draft || this.chat().draft?.status === 'pending'));
  protected readonly sendable = computed(() => canSend(this.chat(), this.value()) && !this.conflict());

  protected edit(text: string): void {
    this.editing.set({ source: this.source(), text });
  }

  private payload() {
    const chat = this.chat();
    return { chat_id: chat.id, last_message_id: chat.last_message_id, draft_id: chat.draft?.id ?? '',
      revision: this.revision(), text: this.value().trim() };
  }

  private async run(method: string, params: Record<string, unknown>, done: string): Promise<void> {
    if (this.busy()) return;
    this.busy.set(true);
    try {
      await this.engine.call(method, params);
      this.editing.set(null);
      this.store.toast('ok', done);
    } catch (error) {
      this.store.fail(error);
    } finally {
      this.changed.emit();
      this.busy.set(false);
    }
  }

  protected save(): void {
    if (!this.conflict() && this.writable()) void this.run('inbox_draft', this.payload(), 'Bozza salvata');
  }

  protected async send(): Promise<void> {
    if (!this.sendable() || this.busy()) return;
    const chat = this.chat();
    const params = this.payload();
    const ok = await this.store.ask(`Inviare a ${userName(chat)} su ${channelName(chat)}?`, params.text, 'Conferma e invia');
    if (!ok) return;
    if (!this.sendable() || this.chat().draft?.id !== params.draft_id || this.revision() !== params.revision) {
      this.store.toast('bad', 'La bozza è cambiata. Rileggi prima di inviare.');
      return;
    }
    await this.run('inbox_send_draft', params, 'Risposta inviata');
  }

  protected async discard(regenerate: boolean): Promise<void> {
    const chat = this.chat();
    if (!chat.draft) return;
    const ok = await this.store.ask(regenerate ? 'Far riscrivere la bozza?' : 'Togliere la bozza?',
      regenerate ? 'Il testo verrà eliminato. ChatGPT potrà proporne uno nuovo alla prossima esecuzione.'
        : 'Il testo verrà eliminato. ChatGPT non riproporrà una bozza per lo stesso messaggio.',
      regenerate ? 'Fai riscrivere' : 'Togli bozza', true);
    if (ok) await this.run('inbox_discard', { chat_id: chat.id, draft_id: chat.draft.id, regenerate },
      regenerate ? 'La chat è disponibile per una nuova bozza' : 'Bozza rimossa');
  }

  protected async copy(): Promise<void> {
    try {
      await navigator.clipboard.writeText(this.value());
      this.store.toast('ok', 'Testo copiato');
    } catch {
      this.store.toast('bad', 'Seleziona il testo e copialo a mano.');
    }
  }
}
