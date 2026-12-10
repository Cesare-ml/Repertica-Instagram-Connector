import { Injectable } from '@angular/core';
import { convertFileSrc, invoke } from '@tauri-apps/api/core';
import { open, save } from '@tauri-apps/plugin-dialog';
import type { EngineStatus } from './models';

/** Development only: a small local server (tools/dev_bridge_server.py) lets the page run in a plain browser. */
export const DEV_BRIDGE = 'http://127.0.0.1:4777';

/** ``user``: a sentence for the owner. ``internal``: something broke, the message says what. */
export class EngineError extends Error {
  constructor(readonly kind: 'user' | 'internal', message: string) {
    super(message);
  }
}

export function inTauri(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window;
}

export function toEngineError(error: unknown): EngineError {
  if (error instanceof EngineError) return error;
  if (error && typeof error === 'object' && 'message' in error) {
    const { kind, message } = error as { kind?: string; message: unknown };
    return new EngineError(kind === 'user' ? 'user' : 'internal', String(message));
  }
  return new EngineError('internal', typeof error === 'string' ? error : 'Errore sconosciuto');
}

@Injectable({ providedIn: 'root' })
export class EngineService {
  /** Ask the engine. The Rust side (or the dev server) gives back the bridge's ``result`` or an error. */
  async call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    try {
      if (inTauri()) return await invoke<T>('engine_call', { method, params });
      const response = await fetch(`${DEV_BRIDGE}/call`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ method, params }),
      });
      const reply = await response.json();
      if (!reply.ok) throw new EngineError(reply.error?.kind === 'user' ? 'user' : 'internal', String(reply.error?.message ?? 'Errore'));
      return reply.result as T;
    } catch (error) {
      throw toEngineError(error);
    }
  }

  /** A picture or slide on disk, as the window may load it. */
  fileUrl(path: string | null | undefined): string {
    if (!path) return '';
    return inTauri() ? convertFileSrc(path) : `${DEV_BRIDGE}/file?path=${encodeURIComponent(path)}`;
  }

  async status(): Promise<EngineStatus> {
    if (!inTauri()) return { running: true, project_dir: 'sviluppo', python: null, problem: null, log: [] };
    return invoke<EngineStatus>('engine_status');
  }

  async restart(): Promise<EngineStatus> {
    return inTauri() ? invoke<EngineStatus>('engine_restart') : this.status();
  }

  async setProjectDir(path: string): Promise<EngineStatus> {
    try {
      return await invoke<EngineStatus>('set_project_dir', { path });
    } catch (error) {
      throw toEngineError(error);
    }
  }

  /** The system "save as" window for a PNG; null when the owner cancels (or in a plain browser). */
  async pickSaveFile(name: string): Promise<string | null> {
    if (!inTauri()) return null;
    return save({ title: 'Salva immagine', defaultPath: name, filters: [{ name: 'Immagine PNG', extensions: ['png'] }] });
  }

  /** The system folder picker; null when the owner cancels (or in a plain browser). */
  async pickFolder(title: string, start?: string | null): Promise<string | null> {
    if (!inTauri()) return null;
    const chosen = await open({ directory: true, multiple: false, title, defaultPath: start ?? undefined });
    return typeof chosen === 'string' ? chosen : null;
  }
}
