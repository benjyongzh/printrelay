import type { ConfigResponse, Session, Snapshot } from './types';

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function parse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => ({})) as { detail?: string | { msg?: string }[] };
    const detail = Array.isArray(body.detail)
      ? body.detail.map((item) => item.msg || 'Invalid input').join('; ')
      : body.detail;
    throw new ApiError(response.status, detail || `Request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}

export async function getSession(): Promise<Session | null> {
  const response = await fetch('/api/v1/auth/session', { credentials: 'same-origin' });
  if (response.status === 401) return null;
  return parse<Session>(response);
}

export function signIn(username: string, password: string): Promise<Session> {
  return fetch('/api/v1/auth/login', {
    method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  }).then((response) => parse<Session>(response));
}

export function signOut(session: Session): Promise<{ signed_out: boolean }> {
  return fetch('/api/v1/auth/logout', {
    method: 'POST', credentials: 'same-origin', headers: { 'X-CSRF-Token': session.csrf_token },
  }).then((response) => parse<{ signed_out: boolean }>(response));
}

export function getSnapshot(): Promise<Snapshot> {
  return fetch('/api/v1/snapshot', { credentials: 'same-origin' }).then((response) => parse<Snapshot>(response));
}

export function getConfig(): Promise<ConfigResponse> {
  return fetch('/api/v1/config', { credentials: 'same-origin' }).then((response) => parse<ConfigResponse>(response));
}

export function setExhaustMode(session: Session, id: string, mode: 'auto' | 'force-on' | 'force-off', reason?: string, minutes?: number) {
  return fetch(`/api/v1/exhausts/${encodeURIComponent(id)}/${mode}`, {
    method: 'POST', credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': session.csrf_token },
    body: mode === 'force-off' ? JSON.stringify({ reason, minutes }) : undefined,
  }).then((response) => parse<{ override: string }>(response));
}

export function updateCooldown(session: Session, revision: number, exhaustId: string, cooldownSeconds: number) {
  return fetch('/api/v1/config/exhaust', {
    method: 'PATCH', credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': session.csrf_token },
    body: JSON.stringify({ revision, exhaust_id: exhaustId, cooldown_seconds: cooldownSeconds }),
  }).then((response) => parse<{ revision: number }>(response));
}
