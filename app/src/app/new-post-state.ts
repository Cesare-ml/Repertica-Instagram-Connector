import { Injectable, signal } from '@angular/core';
import { ChosenPhoto, ChosenVideo, suggestedWhen } from './new-post';

/** The post being prepared. It lives outside the screen, so looking at something else does not lose it. */
@Injectable({ providedIn: 'root' })
export class NewPostState {
  readonly photos = signal<ChosenPhoto[]>([]);
  readonly video = signal<ChosenVideo | null>(null);
  readonly cover = signal<string | null>(null);
  readonly caption = signal('');
  readonly background = signal('paper');
  readonly when = signal(suggestedWhen(new Date()));
  /** The owner chose to publish it as a story. */
  readonly story = signal(false);
  /** A frame of the video, only so the post can be recognised in the app's lists. */
  frame: string | null = null;

  /** Take the files away; what was written stays. */
  dropFiles(): void {
    this.photos.set([]);
    this.video.set(null);
    this.cover.set(null);
    this.story.set(false);
    this.frame = null;
  }

  /** The post has been made: start from a blank one. */
  clear(): void {
    this.dropFiles();
    this.caption.set('');
    this.background.set('paper');
    this.when.set(suggestedWhen(new Date()));
  }
}
