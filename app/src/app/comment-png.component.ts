import { ChangeDetectionStrategy, Component, ElementRef, OnInit, computed, effect, inject, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import {
  CardStyle, FORMATS, FormatKey, MAX_CHARACTERS, THEMES, ThemeKey, cleanStyle, drawCommentCard,
} from './comment-card';
import { EngineService, inTauri, toEngineError } from './engine.service';
import { Store } from './store.service';
import { IconComponent } from './ui';

const STYLE_KEY = 'ri.commentPng.style';

interface SourcePost { media_id: string; label: string; posted_at: string | null }
interface SourceComment { id: string; username: string | null; text: string }

/** "PNG commenti": a picture of a comment, to put in a story, a reel or a carousel. */
@Component({
  selector: 'ri-comment-png',
  standalone: true,
  imports: [FormsModule, IconComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: [`
    .cols { display: grid; grid-template-columns: minmax(300px, 420px) minmax(0, 1fr); gap: 24px; align-items: start; }
    @media (max-width: 900px) { .cols { grid-template-columns: 1fr; } }
    .form { display: grid; gap: 14px; }
    label.field { display: grid; gap: 5px; font-size: 13px; font-weight: 600; }
    .pair { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
    textarea.input { resize: vertical; min-height: 84px; }
    .swatches { display: flex; gap: 8px; }
    .swatch { width: 34px; height: 34px; border-radius: 50%; border: 2px solid var(--line); cursor: pointer; }
    .swatch.on { outline: 3px solid var(--pine); outline-offset: 1px; }
    .preview { position: sticky; top: 0; display: grid; gap: 10px; justify-items: center; }
    canvas { max-width: 100%; max-height: 68vh; border-radius: 10px;
      background: repeating-conic-gradient(#e6e0d3 0 25%, #f4efe6 0 50%) 0 0 / 22px 22px; }
    .comments { list-style: none; margin: 0; padding: 0; max-height: 260px; overflow: auto; display: grid; gap: 4px; }
    .comments li { display: flex; gap: 8px; align-items: start; }
    .comments button { flex: 1; text-align: left; background: var(--card); border: 1px solid var(--line); border-radius: 8px;
      padding: 6px 9px; cursor: pointer; font: inherit; overflow-wrap: anywhere; }
    .comments input { margin-top: 9px; }
  `],
  template: `
<section class="page">
  <header class="page-head">
    <h1>PNG commenti</h1>
    <p class="muted">Trasforma un commento in un'immagine da mettere in una storia, un reel o un carosello. Lo sfondo attorno alla scheda è trasparente.</p>
  </header>

  <div class="cols">
    <div class="form">
      <div class="block">
        <h3>Prendi un commento da un post</h3>
        <div class="actions" style="margin-top:0">
          <select class="input" style="flex:1" [ngModel]="mediaId()" (ngModelChange)="mediaId.set($event)" aria-label="Post">
            <option value="">Scegli un post…</option>
            @for (post of posts(); track post.media_id) { <option [value]="post.media_id">{{ post.label }}</option> }
          </select>
          <button class="btn" (click)="loadComments()" [disabled]="!mediaId() || loading()">{{ loading() ? 'Leggo…' : 'Mostra i commenti' }}</button>
        </div>
        @if (comments(); as list) {
          @if (!list.length) { <p class="muted small">Questo post non ha commenti.</p> }
          <ul class="comments">
            @for (c of list; track c.id) {
              <li>
                <input type="checkbox" [checked]="chosen().has(c.id)" (change)="toggle(c.id)" [attr.aria-label]="'Seleziona il commento di ' + c.username" />
                <button type="button" (click)="use(c)"><b>{{ c.username || 'utente' }}</b> {{ c.text }}</button>
              </li>
            }
          </ul>
        }
      </div>

      <label class="field">Nome utente
        <input class="input" [ngModel]="username()" (ngModelChange)="username.set($event)" maxlength="100" placeholder="nome.utente" />
      </label>
      <label class="field">Commento
        <textarea class="input" [ngModel]="text()" (ngModelChange)="text.set($event)" placeholder="Scrivi o incolla qui il commento"></textarea>
      </label>
      @if (cut()) { <p class="alert warn"><ri-icon name="alert" [size]="16" /> Il commento è troppo lungo per questa immagine e viene troncato con «…». Aumenta le righe o rimpicciolisci il testo (massimo {{ maxCharacters }} caratteri).</p> }

      <div class="pair">
        <label class="field">Formato
          <select class="input" [ngModel]="style().format" (ngModelChange)="set('format', $event)">
            @for (f of formats; track f[0]) { <option [value]="f[0]">{{ f[1].label }}</option> }
          </select>
        </label>
        <label class="field">Nome nell'immagine
          <select class="input" [ngModel]="style().privacy" (ngModelChange)="set('privacy', $event)">
            <option value="DISCREET">Oscurato in parte</option>
            <option value="ORIGINAL">Intero</option>
            <option value="ANONYMOUS">Anonimo</option>
          </select>
        </label>
      </div>

      <label class="field">Colore
        <span class="swatches">
          @for (t of themes; track t[0]) {
            <button type="button" class="swatch" [class.on]="style().theme === t[0]" [style.background]="t[1].card" (click)="set('theme', t[0])" [attr.aria-label]="t[1].label" [title]="t[1].label"></button>
          }
        </span>
      </label>

      <div class="pair">
        <label class="field">Grandezza del testo: {{ style().fontSize }}
          <input type="range" min="32" max="64" step="2" [ngModel]="style().fontSize" (ngModelChange)="set('fontSize', +$event)" />
        </label>
        <label class="field">Righe al massimo
          <select class="input" [ngModel]="style().maxLines" (ngModelChange)="set('maxLines', +$event)">
            @for (n of [1, 2, 3, 4, 5]; track n) { <option [ngValue]="n">{{ n }}</option> }
          </select>
        </label>
      </div>

      <label class="field">Foto profilo (facoltativa)
        <input type="file" accept="image/png,image/jpeg,image/webp" (change)="pickPhoto($event)" />
      </label>
      @if (photo()) { <div><button class="btn small" (click)="photo.set(null)">Togli la foto</button></div> }
    </div>

    <div class="preview">
      <canvas #canvas aria-label="Anteprima dell'immagine"></canvas>
      <div class="actions">
        <button class="btn primary big" (click)="save()" [disabled]="!text().trim() || saving()"><ri-icon name="download" [size]="16" /> Salva PNG</button>
        @if (chosen().size) {
          <button class="btn big" (click)="saveChosen()" [disabled]="saving()">Salva i {{ chosen().size }} selezionati</button>
        }
      </div>
    </div>
  </div>
</section>`,
})
export class CommentPngComponent implements OnInit {
  private readonly engine = inject(EngineService);
  private readonly store = inject(Store);
  private readonly canvas = viewChild.required<ElementRef<HTMLCanvasElement>>('canvas');

  protected readonly formats = Object.entries(FORMATS) as [FormatKey, (typeof FORMATS)[FormatKey]][];
  protected readonly themes = Object.entries(THEMES) as [ThemeKey, (typeof THEMES)[ThemeKey]][];
  protected readonly maxCharacters = MAX_CHARACTERS;

  protected readonly username = signal('nome.utente');
  protected readonly text = signal('Bellissima! Quanto costa?');
  protected readonly style = signal<CardStyle>(cleanStyle(readSaved()));
  protected readonly photo = signal<HTMLImageElement | null>(null);
  protected readonly posts = signal<SourcePost[]>([]);
  protected readonly mediaId = signal('');
  protected readonly comments = signal<SourceComment[] | null>(null);
  protected readonly chosen = signal<Set<string>>(new Set());
  protected readonly loading = signal(false);
  protected readonly saving = signal(false);
  protected readonly cut = signal(false);

  private readonly current = computed(() => ({ username: this.username(), text: this.text() }));

  constructor() {
    effect(() => {
      const result = drawCommentCard(this.canvas().nativeElement, this.current(), this.style(), this.photo());
      this.cut.set(result.truncated);
    });
  }

  async ngOnInit(): Promise<void> {
    try {
      this.posts.set((await this.engine.call<{ posts: SourcePost[] }>('comment_posts')).posts);
    } catch (error) {
      this.store.toast('bad', toEngineError(error).message);
    }
  }

  protected set<K extends keyof CardStyle>(key: K, value: CardStyle[K]): void {
    this.style.update(style => cleanStyle({ ...style, [key]: value }));
    localStorage.setItem(STYLE_KEY, JSON.stringify(this.style()));
  }

  protected async loadComments(): Promise<void> {
    this.loading.set(true);
    this.chosen.set(new Set());
    try {
      this.comments.set((await this.engine.call<{ comments: SourceComment[] }>('post_comments', { media_id: this.mediaId() })).comments);
    } catch (error) {
      this.comments.set(null);
      this.store.toast('bad', toEngineError(error).message);
    } finally {
      this.loading.set(false);
    }
  }

  protected use(comment: SourceComment): void {
    this.username.set(comment.username ?? 'utente');
    this.text.set(comment.text);
  }

  protected toggle(id: string): void {
    this.chosen.update(set => {
      const next = new Set(set);
      if (!next.delete(id)) next.add(id);
      return next;
    });
  }

  protected pickPhoto(event: Event): void {
    const file = (event.target as HTMLInputElement).files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const image = new Image();
      image.onload = () => this.photo.set(image);
      image.onerror = () => this.store.toast('bad', 'Non riesco a leggere questa immagine');
      image.src = String(reader.result);
    };
    reader.readAsDataURL(file);
  }

  protected async save(): Promise<void> {
    const name = fileName(this.style().format);
    const data = this.canvas().nativeElement.toDataURL('image/png');
    if (!inTauri()) {                              // development in a plain browser
      const link = Object.assign(document.createElement('a'), { href: data, download: name });
      link.click();
      return;
    }
    const path = await this.engine.pickSaveFile(name);
    if (path) await this.write([{ path, data }], false);
  }

  /** One picture for each ticked comment, all with the look chosen on screen. */
  protected async saveChosen(): Promise<void> {
    const list = (this.comments() ?? []).filter(c => this.chosen().has(c.id));
    const folder = await this.engine.pickFolder('Dove salvo le immagini?');
    if (!folder || !list.length) return;
    const canvas = document.createElement('canvas');
    const files = list.map((c, index) => {
      drawCommentCard(canvas, { username: c.username ?? 'utente', text: c.text }, this.style());
      return { path: `${folder}/${fileName(this.style().format, index + 1)}`, data: canvas.toDataURL('image/png') };
    });
    await this.write(files, true);
  }

  private async write(files: { path: string; data: string }[], keepExisting: boolean): Promise<void> {
    this.saving.set(true);
    try {
      let last = '';
      for (const file of files) {
        last = (await this.engine.call<{ path: string }>('save_png', {
          path: file.path, data: file.data.slice(file.data.indexOf(',') + 1), keep_existing: keepExisting })).path;
      }
      this.store.toast('ok', files.length === 1 ? `Salvata: ${last}` : `Salvate ${files.length} immagini`);
    } catch (error) {
      this.store.toast('bad', toEngineError(error).message);
    } finally {
      this.saving.set(false);
    }
  }
}

function readSaved(): unknown {
  try {
    return JSON.parse(localStorage.getItem(STYLE_KEY) ?? '{}');
  } catch {
    return {};
  }
}

/** No user name in the file name: the file may travel further than the picture's privacy setting. */
function fileName(format: FormatKey, number = 0): string {
  const stamp = new Date().toISOString().slice(0, 19).replace(/[-:]/g, '').replace('T', '-');
  return `commento-${FORMATS[format].suffix}-${stamp}${number ? `-${number}` : ''}.png`;
}
