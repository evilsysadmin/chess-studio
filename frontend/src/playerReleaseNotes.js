import { fetchWithTimeout, withTimeout } from './asyncControl.js';

// The same bounded player-facing metadata contract used by ShadowOps games.
export const NOTES_PATH = 'release-notes.json';
export const NOTES_MAX_BYTES = 4096;
const SHA = /^[a-f0-9]{40}$/;
const ID = /^[a-z0-9][a-z0-9-]{0,63}$/;
const kinds = new Set(['new', 'improvement', 'fix']);
const exact = (v, keys) => v && typeof v === 'object' && !Array.isArray(v)
  && Object.keys(v).length === keys.length && keys.every(k => Object.hasOwn(v, k));
const validText = s => typeof s === 'string' && s === s.trim() && Array.from(s).length >= 1
  && Array.from(s).length <= 160 && !/[<>\p{C}]/u.test(s) && !s.includes('://');

export function validatePlayerNotes(value, sha) {
  if (!SHA.test(sha) || !exact(value, ['schema', 'source_sha', 'entries']) || value.schema !== 1
      || value.source_sha !== sha || !Array.isArray(value.entries) || value.entries.length > 12) return null;
  const ids = new Set();
  for (const row of value.entries) {
    if (!exact(row, ['id', 'kind', 'text']) || typeof row.id !== 'string' || !ID.test(row.id)
        || ids.has(row.id) || !kinds.has(row.kind) || !validText(row.text)) return null;
    ids.add(row.id);
  }
  return value.entries;
}

// Existing authored Novedades are the source of truth; no second journal.
export function projectUserNotes(rows) {
  return rows.slice(0, 12).map(row => {
    const detailed = row.highlights?.[0] ? row.title + ': ' + row.highlights[0] : row.title;
    return { id: row.id, kind: 'improvement', text: validText(detailed) ? detailed : row.title };
  });
}
export function unseenPlayerNotes(entries, known) {
  const ids = new Set(known.map(row => row.id));
  return entries.filter(row => !ids.has(row.id));
}

export async function filterKnownPlayerNotes(entries) {
  if (!entries.length) return [];
  try {
    const { loadUserReleaseNotes } = await import('./userReleaseNotes.js');
    return unseenPlayerNotes(entries, await loadUserReleaseNotes());
  } catch { return []; }
}

export async function readPlayerNotes(receipt, fetchImpl, url, signal) {
  try {
    const item = receipt?.files?.[NOTES_PATH];
    if (!SHA.test(receipt?.build) || !exact(item, ['sha256', 'bytes']) || !/^[a-f0-9]{64}$/.test(item.sha256)
        || !Number.isInteger(item.bytes) || item.bytes < 1 || item.bytes > NOTES_MAX_BYTES || !globalThis.crypto?.subtle) return [];
    const timeout = AbortSignal.timeout(3000);
    const bodySignal = signal ? AbortSignal.any([signal, timeout]) : timeout;
    const response = await fetchWithTimeout(fetchImpl, url, { cache: 'no-store', credentials: 'same-origin', redirect: 'error',
      signal: bodySignal }, 3000);
    if (!response.ok || response.headers.get('content-type')?.split(';')[0].trim().toLowerCase() !== 'application/json'
        || !response.body?.getReader) return [];
    const reader = response.body.getReader(), data = new Uint8Array(item.bytes);
    let offset = 0;
    try {
      while (true) {
        const { done, value } = await withTimeout(reader.read(), 3000, { signal: bodySignal });
        if (done) break;
        if (!(value instanceof Uint8Array) || offset + value.byteLength > data.length) return [];
        data.set(value, offset); offset += value.byteLength;
      }
    } finally { void reader.cancel().catch(() => {}); }
    if (offset !== data.length) return [];
    const digest = Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', data)), n => n.toString(16).padStart(2, '0')).join('');
    if (digest !== item.sha256) return [];
    return validatePlayerNotes(JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(data)), receipt.build) ?? [];
  } catch { return []; }
}
