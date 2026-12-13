import { ChangeDetectionStrategy, Component, OnInit, inject } from '@angular/core';
import { AutomationsComponent } from './automations.component';
import { ChatsComponent } from './chats.component';
import { CommentPngComponent } from './comment-png.component';
import { ConnectionsComponent } from './connections.component';
import { NewPostComponent } from './new-post.component';
import { OverviewComponent } from './overview.component';
import { ProfileComponent } from './profile.component';
import { QueueComponent } from './queue.component';
import { ResultsComponent } from './results.component';
import { ScheduleComponent } from './schedule.component';
import { SettingsComponent } from './settings.component';
import { Store } from './store.service';
import { IconComponent } from './ui';
import { UpdateService } from './update.service';

@Component({
  selector: 'ri-root',
  standalone: true,
  imports: [IconComponent, NewPostComponent, OverviewComponent, ScheduleComponent, ProfileComponent, QueueComponent, ResultsComponent, AutomationsComponent, ChatsComponent, CommentPngComponent, ConnectionsComponent, SettingsComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { '(window:dragover)': 'refuseFiles($event)', '(window:drop)': 'refuseFiles($event)' },
  template: `
@if (store.problem()) {
  <ri-settings [setup]="true" />
} @else if (store.loading() && !store.plan()) {
  <div class="splash"><img src="assets/mark.png" alt="" /><p>Carico il calendario…</p></div>
} @else {
  <div class="shell">
    <nav class="side" aria-label="Sezioni">
      <div class="brand"><img src="assets/mark.png" alt="" /><div><strong>Repertica</strong><span>Instagram</span></div></div>
      <button class="new-btn" [class.on]="store.view() === 'new-post'" (click)="store.view.set('new-post')"><ri-icon name="plus" /> Nuovo post</button>
      <button class="nav" [class.on]="store.view() === 'overview'" (click)="store.view.set('overview')"><ri-icon name="overview" /> Panoramica</button>
      <button class="nav" [class.on]="store.view() === 'schedule'" (click)="store.view.set('schedule')"><ri-icon name="calendar" /> Programma
        @if (store.counts()['to_approve']) { <span class="badge warn" title="Da approvare">{{ store.counts()['to_approve'] }}</span> }</button>
      <button class="nav" [class.on]="store.view() === 'profile'" (click)="store.view.set('profile')"><ri-icon name="instagram" /> Pagina Instagram</button>
      <button class="nav" [class.on]="store.view() === 'queue'" (click)="store.view.set('queue')"><ri-icon name="queue" /> Coda
        @if (store.counts()['scheduled']) { <span class="badge ok" title="In coda">{{ store.counts()['scheduled'] }}</span> }</button>
      <button class="nav" [class.on]="store.view() === 'results'" (click)="store.view.set('results')"><ri-icon name="results" /> Risultati</button>
      <button class="nav" [class.on]="store.view() === 'automations'" (click)="store.view.set('automations')"><ri-icon name="automation" /> Automazioni
        @if (store.automationBadge(); as badge) { <span class="badge" [class]="badge.tone" [attr.title]="badge.title">{{ badge.count }}</span> }</button>
      <button class="nav" [class.on]="store.view() === 'chats'" (click)="store.view.set('chats')"><ri-icon name="chat" /> Chat</button>
      <button class="nav" [class.on]="store.view() === 'comment-png'" (click)="store.view.set('comment-png')"><ri-icon name="picture" /> PNG commenti</button>
      <button class="nav" [class.on]="store.view() === 'connections'" (click)="store.view.set('connections')"><ri-icon name="link" /> Collegamenti
        @if (store.hello(); as h) { @if (!h.instagram_ready || !h.hosting_ready) { <span class="badge warn" title="Da collegare">!</span> } }</button>
      <button class="nav" [class.on]="store.view() === 'settings'" (click)="store.view.set('settings')"><ri-icon name="settings" /> Impostazioni</button>
      <div class="side-foot">
        <button class="refresh" (click)="store.refresh()" [disabled]="store.working()" title="Rileggi tutto dal motore"><ri-icon name="refresh" [size]="15" /> Aggiorna</button>
        <div class="who">
          @if (store.hello(); as h) {
            <span [class.dot-ok]="h.instagram_ready && h.hosting_ready" [class.dot-bad]="!(h.instagram_ready && h.hosting_ready)" class="dot"></span>
            @if (store.accounts().length > 1) {
              <select class="account-select" aria-label="Account Instagram" [disabled]="store.working()" (change)="store.switchAccount($any($event.target).value)">
                @for (a of store.accounts(); track a.id) {
                  <option [value]="a.id" [selected]="a.id === (h.account_id ?? '')">{{ a.username ? '@' + a.username : 'account principale' }}</option>
                }
              </select>
            } @else {
              {{ h.account ? '@' + h.account : 'non collegato' }}
            }
          }
        </div>
        @if (updates.available(); as update) {
          <button class="update-btn" (click)="updates.install()" [disabled]="updates.installing()"><ri-icon name="download" [size]="15" /> Nuova versione {{ update.version }}</button>
        }
        <small>v{{ updates.current() ?? store.hello()?.version }}</small>
      </div>
    </nav>
    <main class="main">
      @switch (store.view()) {
        @case ('new-post') { <ri-new-post /> }
        @case ('overview') { <ri-overview /> }
        @case ('schedule') { <ri-schedule /> }
        @case ('profile') { <ri-profile /> }
        @case ('queue') { <ri-queue /> }
        @case ('results') { <ri-results /> }
        @case ('automations') { <ri-automations /> }
        @case ('chats') { <ri-chats /> }
        @case ('comment-png') { <ri-comment-png /> }
        @case ('connections') { <ri-connections /> }
        @case ('settings') { <ri-settings /> }
      }
    </main>
  </div>
}

<div class="toasts" aria-live="polite">
  @for (t of store.toasts(); track t.id) {
    <div class="toast" [class]="'toast-' + t.kind" (click)="store.dismiss(t.id)" role="status">{{ t.text }}</div>
  }
</div>

@if (store.confirmation(); as c) {
  <div class="modal-back" (click)="store.answer(false)"></div>
  <div class="modal small-modal" role="alertdialog" aria-modal="true" [attr.aria-label]="c.title">
    <h2>{{ c.title }}</h2>
    <p>{{ c.text }}</p>
    <div class="actions end">
      <button class="btn" (click)="store.answer(false)">Annulla</button>
      <button class="btn" [class.danger-fill]="c.danger" [class.primary]="!c.danger" (click)="store.answer(true)">{{ c.ok }}</button>
    </div>
  </div>
}
@if (store.working()) { <div class="busy" aria-hidden="true"></div> }
@if (updates.installing()) {
  <div class="modal-back"></div>
  <div class="modal small-modal" role="alertdialog" aria-modal="true" aria-label="Aggiornamento">
    <h2>Scarico la versione {{ updates.available()?.version }}</h2>
    <p>Un momento: appena è pronto si apre l'installer.</p>
  </div>
}`,
})
export class AppComponent implements OnInit {
  protected readonly store = inject(Store);

  protected readonly updates = inject(UpdateService);

  ngOnInit(): void {
    void this.store.start().then(() => this.updates.start());
  }

  /**
   * Dragging posts around the list needs the window's own drag-and-drop (see dragDropEnabled in tauri.conf.json), and
   * with it a file dropped by mistake would make the webview open that file in place of the app. Files are refused;
   * the post rows carry plain text, so they are not affected.
   */
  protected refuseFiles(event: DragEvent): void {
    if (!event.dataTransfer?.types.includes('Files')) return;
    event.preventDefault();
    if (event.type === 'dragover') event.dataTransfer.dropEffect = 'none';
  }
}
