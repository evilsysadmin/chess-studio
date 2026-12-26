import { describe, expect, it, vi } from 'vitest';
import { createHash } from 'node:crypto';
import { USER_RELEASE_NOTES } from './userReleaseNotesData.js';
import { projectUserNotes, validatePlayerNotes, unseenPlayerNotes } from './playerReleaseNotes.js';
import { fetchLatestReleaseDetails } from './releaseUpdate.js';

const a = 'a'.repeat(40), b = 'b'.repeat(40);
const note = { id: 'new-menu', kind: 'improvement', text: 'Menú renovado.' };
const doc = { schema: 1, source_sha: b, entries: [note] };
function fixture(value = doc) {
  const data = Buffer.from(JSON.stringify(value));
  const manifest = { build: b, files: { 'release-notes.json': { bytes: data.length, sha256: createHash('sha256').update(data).digest('hex') } } };
  return { data, manifest };
}

describe('staging player notes', () => {
  it('projects existing authored notes without duplicating IDs or exposing data', () => {
    const entries = projectUserNotes(USER_RELEASE_NOTES);
    expect(entries.map(x => x.id)).toEqual(USER_RELEASE_NOTES.map(x => x.id));
    expect(validatePlayerNotes({ schema: 1, source_sha: a, entries }, a)).toEqual(entries);
    expect(unseenPlayerNotes([note, ...entries], USER_RELEASE_NOTES)).toEqual([note]);
    expect(validatePlayerNotes({ ...doc, entries: [note, note] }, b)).toBeNull();
    expect(validatePlayerNotes({ ...doc, entries: [{...note, text: '<script>'}] }, b)).toBeNull();
  });
  it('reads the exact new build digest, not a stale or unsafe note', async () => {
    const { data, manifest } = fixture();
    const fetchImpl = vi.fn(async url => url.includes('release.json?')
      ? Response.json(manifest) : new Response(data, { headers: { 'content-type': 'application/json' } }));
    await expect(fetchLatestReleaseDetails({ fetchImpl, current: a, now: 1 })).resolves.toEqual({ latest: b, notes: [note] });
    expect(fetchImpl).toHaveBeenLastCalledWith('/release-notes.json?ts=1', expect.objectContaining({ cache: 'no-store', credentials: 'same-origin' }));
    for (const response of [new Response('', { status: 503 }), new Response(data.toString().replace('Menú', 'MAL'), { headers: { 'content-type': 'application/json' } })]) {
      await expect(fetchLatestReleaseDetails({ current: a, fetchImpl: async url => url.includes('release.json?') ? Response.json(manifest) : response })).resolves.toEqual({ latest: b, notes: [] });
    }
  });
  it('aborts optional metadata without losing the known release', async () => {
    const {manifest}=fixture();
    const controller=new AbortController();
    const fetchImpl=vi.fn(async url=>{
      if(url.includes('release.json?'))return Response.json(manifest);
      const stream=new ReadableStream({start(){controller.abort();}});
      return new Response(stream,{headers:{'content-type':'application/json'}});
    });
    await expect(fetchLatestReleaseDetails({fetchImpl,current:a,signal:controller.signal})).resolves.toEqual({latest:b,notes:[]});
  });
  it('legacy and current releases do not fetch notes', async () => {
    for (const manifest of [{build:b},fixture().manifest]) {
      const current = manifest.files ? b : a;
      const fetchImpl = vi.fn(async () => Response.json(manifest));
      await expect(fetchLatestReleaseDetails({ fetchImpl, current })).resolves.toEqual({ latest:b,notes:[] });
      expect(fetchImpl).toHaveBeenCalledTimes(1);
    }
  });
});
