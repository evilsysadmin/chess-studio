import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { APP_BUILD_ID, APP_RELEASE } from '../release.js';
import { fetchLatestReleaseDetails, isReleaseUpdateAvailable, RELEASE_CHECK_INTERVAL_MS } from '../releaseUpdate.js';
import { STORAGE_SESSION, getStorageItem, setStorageItem } from '../safeStorage.js';
import { startVisiblePolling } from '../visiblePolling.js';
const ReleaseUpdateNotes = lazy(() => import('./ReleaseUpdateNotes.jsx').catch(() => ({ default: () => null })));

const DISMISS_PREFIX = 'chess-study-release-notice-dismissed:';

function dismissedKey(release) {
  return `${DISMISS_PREFIX}${release}`;
}

export default function ReleaseUpdateNotice({ deferReload = false }) {
  const [latestRelease, setLatestRelease] = useState(null);
  const [notes, setNotes] = useState([]);
  const [dismissed, setDismissed] = useState(false);
  const [boardSnoozed, setBoardSnoozed] = useState(false);
  const checkInFlightRef = useRef(null);

  useEffect(() => {
    setBoardSnoozed(false);
  }, [latestRelease]);

  useEffect(() => {
    let active = true;
    let rerunRequested = false;
    const controller = new AbortController();

    async function check() {
      if (checkInFlightRef.current) {
        // Coalesce bursts, but do not lose a meaningful refresh signal that
        // arrives while the previous manifest request is still in flight.
        // Exactly one follow-up check is queued, so visibility/focus/online
        // churn cannot turn into a request storm.
        rerunRequested = true;
        return checkInFlightRef.current;
      }

      const pending = (async () => {
        const result = await fetchLatestReleaseDetails({ signal: controller.signal });
        if (!active || controller.signal.aborted || !result) return;
        const { latest, notes: fresh } = result;
        setLatestRelease(latest);
        setNotes(fresh);
        setDismissed(getStorageItem(STORAGE_SESSION, dismissedKey(latest)) === '1');
      })();
      checkInFlightRef.current = pending;

      try {
        await pending;
      } finally {
        if (checkInFlightRef.current === pending) checkInFlightRef.current = null;
      }

      if (active && !controller.signal.aborted && rerunRequested) {
        rerunRequested = false;
        return check();
      }
      return undefined;
    }

    const stopPolling = startVisiblePolling({
      refresh: check,
      intervalMs: RELEASE_CHECK_INTERVAL_MS,
    });
    const checkIfVisible = () => {
      if (document.visibilityState === 'visible') void check();
    };
    window.addEventListener('focus', checkIfVisible);
    window.addEventListener('online', checkIfVisible);
    return () => {
      active = false;
      controller.abort();
      checkInFlightRef.current = null;
      stopPolling();
      window.removeEventListener('focus', checkIfVisible);
      window.removeEventListener('online', checkIfVisible);
    };
  }, []);

  if (!isReleaseUpdateAvailable(latestRelease, APP_BUILD_ID) || dismissed || (deferReload && boardSnoozed)) return null;

  function dismiss() {
    setStorageItem(STORAGE_SESSION, dismissedKey(latestRelease), '1');
    setDismissed(true);
  }

  return (
    <aside className="release-update-notice" role="status" aria-live="polite" title={`${APP_RELEASE} tiene un despliegue más reciente disponible`}>
      <div className="release-update-copy">
        <strong>Nueva versión disponible</strong>
        <span>{deferReload ? 'Puedes continuar aquí. Actualiza al volver al castillo.' : 'Hay mejoras nuevas listas para cargar.'}</span>
        {!deferReload && notes.length > 0 && (
          <Suspense fallback={null}><ReleaseUpdateNotes key={latestRelease} notes={notes} /></Suspense>
        )}
      </div>
      <div className="release-update-actions">
        {deferReload ? (
          <button type="button" className="release-update-dismiss" onClick={() => setBoardSnoozed(true)}>Después</button>
        ) : (
          <>
            <button type="button" className="release-update-primary" onClick={() => window.location.reload()}>
              Actualizar
            </button>
            <button type="button" className="release-update-dismiss" onClick={dismiss}>Ahora no</button>
          </>
        )}
      </div>
    </aside>
  );
}
