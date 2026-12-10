import { ChangeDetectionStrategy, Component, ElementRef, computed, inject, signal, viewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { EngineService, toEngineError } from './engine.service';
import { CAPTION_LIMITS, captionCounts, captionProblem } from './format';
import { ChosenPhoto, ChosenVideo, STORY_SECONDS, addPaths, duration, fillsTheScreen, moved, needsBackground } from './new-post';
import { NewPostState } from './new-post-state';
import { Store } from './store.service';
import { IconComponent } from './ui';

type Prepared = { kind: 'photos'; photos: ChosenPhoto[] } | { kind: 'reel'; video: ChosenVideo };

/** "Nuovo post": the owner's photos or a video, a text and a date. It makes a draft; approving stays a separate step. */
@Component({
  selector: 'ri-new-post',
  standalone: true,
  imports: [FormsModule, IconComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  styles: [`
    .box { max-width: 860px; display: grid; gap: 16px; }
    .start { border: 2px dashed var(--line); border-radius: 14px; padding: 40px 20px; display: grid; gap: 12px; justify-items: center; text-align: center; }
    .photos { display: flex; flex-wrap: wrap; gap: 12px; list-style: none; padding: 0; margin: 0; }
    .photo { width: 132px; display: grid; gap: 6px; justify-items: center; }
    .photo img { width: 132px; height: 165px; object-fit: contain; background: var(--card); border: 1px solid var(--line); border-radius: 8px; }
    .photo .tools { display: flex; gap: 4px; align-items: center; }
    .photo .tools button { padding: 2px 8px; }
    .reel { display: grid; grid-template-columns: minmax(180px, 260px) 1fr; gap: 18px; align-items: start; }
    @media (max-width: 700px) { .reel { grid-template-columns: 1fr; } }
    video { width: 100%; max-height: 460px; background: #000; border-radius: 10px; }
    .cover { width: 110px; border-radius: 8px; border: 1px solid var(--line); }
    label.field { display: grid; gap: 5px; font-size: 13px; font-weight: 600; }
    textarea.input { min-height: 130px; resize: vertical; }
    .when { max-width: 260px; }
    .where { display: inline-flex; border: 1px solid var(--line); border-radius: 9px; overflow: hidden; width: fit-content; }
    .where button { border: 0; background: var(--card); padding: 8px 16px; font: inherit; cursor: pointer; }
    .where button.on { background: var(--pine); color: #fff; font-weight: 600; }
    .where button:disabled { opacity: .5; cursor: default; }
  `],
  template: `
<section class="page">
  <header class="page-head">
    <h1>Nuovo post</h1>
    <p class="muted">Una foto, un carosello di foto, un video per un reel o una storia. Dopo lo ricontrolli e lo approvi.</p>
  </header>

  <div class="box">
    @if (!content()) {
      <div class="start">
        <button class="btn primary big" (click)="choose()" [disabled]="!!busy()">{{ busy() || 'Scegli foto o video…' }}</button>
        <p class="muted small">Foto JPG, PNG o WebP (da 1 a 20). Video MP4 o MOV da 3 secondi a 15 minuti, fino a 300 MB.</p>
      </div>
    }

    @if (canBeStory()) {
      <div class="where" role="group" aria-label="Dove pubblicarlo">
        <button type="button" [class.on]="!story()" (click)="state.story.set(false)">{{ video() ? 'Reel' : 'Post sul profilo' }}</button>
        <button type="button" [class.on]="story()" (click)="state.story.set(true)" [disabled]="tooLongForStory()">Storia</button>
      </div>
      @if (tooLongForStory()) { <p class="muted small">Per una storia il video può durare al massimo 60 secondi.</p> }
      @if (story()) { <p class="muted small">Una storia sta online 24 ore e non ha una descrizione. Da qui non si possono aggiungere adesivi, link o musica.</p> }
    }

    @if (photos().length) {
      <ol class="photos">
        @for (photo of photos(); track photo.path; let i = $index) {
          <li class="photo">
            <img [src]="store.fileUrl(photo.view)" [alt]="photo.name" />
            <div class="tools">
              @if (photos().length > 1) {
                <button class="btn small" (click)="move(i, -1)" [disabled]="i === 0" [attr.aria-label]="'Sposta prima la foto ' + (i + 1)"><ri-icon name="left" [size]="14" /></button>
                <b>{{ i + 1 }}</b>
                <button class="btn small" (click)="move(i, 1)" [disabled]="i === photos().length - 1" [attr.aria-label]="'Sposta dopo la foto ' + (i + 1)"><ri-icon name="right" [size]="14" /></button>
              }
              <button class="btn small" (click)="remove(i)" [attr.aria-label]="'Togli la foto ' + (i + 1)"><ri-icon name="close" [size]="14" /></button>
            </div>
          </li>
        }
      </ol>
      <div class="actions" style="margin-top:0">
        <button class="btn" (click)="addMore()" [disabled]="!!busy() || photos().length >= 20">Aggiungi foto…</button>
        <button class="btn ghost" (click)="state.dropFiles()">Ricomincia</button>
      </div>
      @if (needsColour()) {
        <label class="field when">{{ story() ? 'La foto non riempie tutto lo schermo' : 'Le foto hanno forme diverse' }}. Niente viene ritagliato: lo spazio che resta è
          <select class="input" [ngModel]="background()" (ngModelChange)="state.background.set($event)">
            <option value="paper">color crema</option>
            <option value="white">bianco</option>
            <option value="black">nero</option>
          </select>
        </label>
      }
    }

    @if (video(); as v) {
      <div class="reel">
        <video #player [src]="store.fileUrl(v.view)" controls crossorigin="anonymous" preload="auto" (loadeddata)="firstFrame()" (seeked)="firstFrame()"></video>
        <div class="box">
          <p><b>{{ v.name }}</b><br /><span class="muted">{{ length(v.seconds) }} · {{ v.width }}×{{ v.height }} · {{ v.megabytes }} MB</span></p>
          @if (!story()) {
            <div>
              <h3>Copertina</h3>
              @if (cover(); as c) { <img class="cover" [src]="c" alt="Copertina scelta" /> }
              @else { <p class="muted small">La sceglie Instagram. Se vuoi decidere tu, ferma il video nel punto giusto.</p> }
              <div class="actions">
                <button class="btn" (click)="useThisMoment()">Usa questo momento</button>
                <button class="btn" (click)="chooseCover()">Scegli un'immagine…</button>
                @if (cover()) { <button class="btn ghost" (click)="state.cover.set(null)">Togli</button> }
              </div>
            </div>
          }
          <div><button class="btn ghost" (click)="state.dropFiles()">Scegli un altro file</button></div>
        </div>
      </div>
    }

    @if (content()) {
      @if (!story()) {
        <label class="field">Descrizione
          <textarea class="input" [ngModel]="caption()" (ngModelChange)="state.caption.set($event)" spellcheck="true" placeholder="Racconta l'opera: tecnica, misure, da dove nasce…"></textarea>
          <span class="muted small">{{ counts().length }} / {{ limits.length }} caratteri · # {{ counts().hashtags }} / {{ limits.hashtags }}</span>
        </label>
        @if (problem(); as p) { <p class="alert bad"><ri-icon name="alert" [size]="16" /> {{ p }}</p> }
      }
      <label class="field when">Quando esce (puoi lasciarlo vuoto e decidere dopo)
        <input type="datetime-local" class="input" [ngModel]="when()" (ngModelChange)="state.when.set($event)" />
      </label>
      <div class="actions" style="margin-top:0">
        <button class="btn primary big" (click)="create()" [disabled]="!ready()">{{ busy() || (story() ? 'Crea la storia' : 'Crea il post') }}</button>
        <span class="muted small">Non viene pubblicato: si apre, lo controlli e lo approvi.</span>
      </div>
    }
  </div>
</section>`,
})
export class NewPostComponent {
  protected readonly store = inject(Store);
  protected readonly state = inject(NewPostState);
  private readonly engine = inject(EngineService);
  private readonly player = viewChild<ElementRef<HTMLVideoElement>>('player');
  protected readonly limits = CAPTION_LIMITS;
  protected readonly length = duration;

  protected readonly photos = this.state.photos;
  protected readonly video = this.state.video;
  protected readonly cover = this.state.cover;
  protected readonly caption = this.state.caption;
  protected readonly background = this.state.background;
  protected readonly when = this.state.when;
  protected readonly busy = signal('');

  protected readonly content = computed(() => this.photos().length > 0 || this.video() !== null);
  /** A story is one file. */
  protected readonly canBeStory = computed(() => this.photos().length === 1 || this.video() !== null);
  protected readonly tooLongForStory = computed(() => (this.video()?.seconds ?? 0) > STORY_SECONDS);
  protected readonly story = computed(() => this.state.story() && this.canBeStory() && !this.tooLongForStory());
  protected readonly needsColour = computed(() => (this.story() ? !fillsTheScreen(this.photos()[0]) : needsBackground(this.photos())));
  protected readonly counts = computed(() => captionCounts(this.caption()));
  protected readonly problem = computed(() => (this.caption() ? captionProblem(this.counts(), this.caption()) : null));
  protected readonly ready = computed(() =>
    this.content() && !this.busy() && (this.story() || (!!this.caption().trim() && !this.problem())));

  protected async choose(): Promise<void> {
    const paths = await this.engine.pickMedia();
    if (paths.length) await this.prepare(paths);
  }

  protected async addMore(): Promise<void> {
    const added = await this.engine.pickMedia();
    if (!added.length) return;
    const { paths, dropped } = addPaths(this.photos().map(p => p.path), added);
    if (dropped) this.store.toast('info', `Un post può avere al massimo 20 foto: ne ho lasciate fuori ${dropped}.`);
    await this.prepare(paths);
  }

  protected remove(index: number): void {
    this.photos.update(list => list.filter((_, i) => i !== index));
  }

  protected move(index: number, step: -1 | 1): void {
    this.photos.update(list => moved(list, index, step));
  }

  private async prepare(paths: string[]): Promise<void> {
    this.busy.set('Leggo i file…');
    try {
      const found = await this.engine.call<Prepared>('new_post_prepare', { paths });
      this.cover.set(null);
      this.state.frame = null;
      this.photos.set(found.kind === 'photos' ? found.photos : []);
      this.video.set(found.kind === 'reel' ? found.video : null);
    } catch (error) {
      this.store.toast('bad', toEngineError(error).message);
    } finally {
      this.busy.set('');
    }
  }

  private grab(): string | null {
    const video = this.player()?.nativeElement;
    if (!video?.videoWidth) return null;
    const canvas = document.createElement('canvas');
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext('2d')!.drawImage(video, 0, 0);
    try {
      return canvas.toDataURL('image/jpeg', 0.9);
    } catch {
      return null;                                  // the window is not allowed to read this video's pixels
    }
  }

  /** The very first frame is often black: look one second in, once. */
  protected firstFrame(): void {
    if (this.state.frame) return;
    const video = this.player()?.nativeElement;
    if (!video) return;
    const wanted = Math.min(1, (video.duration || 0) / 2);
    if (video.currentTime < wanted - 0.05) {
      video.currentTime = wanted;                   // "seeked" calls back here
      return;
    }
    this.state.frame = this.grab();
  }

  protected useThisMoment(): void {
    const picture = this.grab();
    if (picture) this.cover.set(picture);
    else this.store.toast('bad', 'Non riesco a prendere questo momento: scegli un\'immagine come copertina.');
  }

  protected async chooseCover(): Promise<void> {
    const path = await this.engine.pickImage('Scegli la copertina');
    if (!path) return;
    try {
      this.cover.set((await this.engine.call<{ data: string }>('new_post_cover', { path })).data);
    } catch (error) {
      this.store.toast('bad', toEngineError(error).message);
    }
  }

  protected async create(): Promise<void> {
    if (!this.ready()) return;
    const video = this.video();
    const story = this.story();
    this.busy.set(video ? 'Preparo il video…' : 'Preparo le foto…');
    try {
      const made = await this.engine.call<{ draft_id: string; key: string | null }>('new_post_create', {
        paths: video ? [video.path] : this.photos().map(p => p.path),
        caption: story ? '' : this.caption(), background: this.background(),
        cover: video && !story ? this.cover() : null, frame: video ? this.state.frame : null,
        when: this.when() || null, story,
      });
      this.state.clear();
      await this.store.refresh();
      this.store.view.set('schedule');
      await this.store.open(made.key ?? made.draft_id);
      this.store.toast('ok', story ? 'Storia creata: controllala e premi Approva.' : 'Post creato: controllalo e premi Approva.');
    } catch (error) {
      this.store.toast('bad', toEngineError(error).message);
    } finally {
      this.busy.set('');
    }
  }
}
