import { expect, test } from '@playwright/test';
import { createHash } from 'node:crypto';
import { buttonWithHeading, buttonWithVisibleText, clickBoardMove, dismissTutorialIfVisible, gameTurn, login, mockApi, openCampaignBriefing, openCampaignMap, openDeployment, openFeedback, waitForHomeInteractive } from './helpers.js';

const ACTIVE_GAME_SESSION_KEY = 'chess-study-active-game-session-v1';
const ACTIVE_GAME_VISIBLE_ROUTE_KEY = 'chess-study-active-game-visible-route-v1';

async function expectDurableActiveSession(page, route) {
  await expect.poll(() => page.evaluate(({ sessionKey, visibleRouteKey, expectedRoute }) => {
    const rawSnapshot = window.localStorage.getItem(sessionKey);
    const visibleRoute = window.sessionStorage.getItem(visibleRouteKey);
    if (!rawSnapshot) return false;
    try {
      const snapshot = JSON.parse(rawSnapshot);
      return snapshot?.route === expectedRoute
        && typeof snapshot?.gameId === 'string'
        && snapshot.gameId.length > 0
        && visibleRoute === expectedRoute;
    } catch {
      return false;
    }
  }, {
    sessionKey: ACTIVE_GAME_SESSION_KEY,
    visibleRouteKey: ACTIVE_GAME_VISIBLE_ROUTE_KEY,
    expectedRoute: route,
  }), {
    message: `la sesión activa ${route} debe estar persistida antes de reload`,
    timeout: 10_000,
  }).toBe(true);
}

async function reloadAndProveNewDocument(page) {
  const before = await page.evaluate(() => performance.timeOrigin);
  try {
    await page.reload();
  } catch (error) {
    const message = String(error?.message || error || '');
    if (!/ERR_ABORTED|frame was detached/i.test(message)) throw error;
    // Playwright can lose the navigation promise when Chromium replaces the
    // frame during reload. Treat that narrow abort as benign only if a genuinely
    // new document is observable; there is deliberately no second reload.
    await page.waitForFunction((previous) => performance.timeOrigin !== previous, before, { timeout: 10_000 });
  }
}

test('Aviso de actualización · novedades verificadas y sin recarga forzada', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockApi(page);
  const build = 'f'.repeat(40);
  const entries = [
    { id: 'fixture-one', kind: 'new', text: 'Nuevo encargo de prueba.' },
    { id: 'fixture-two', kind: 'improvement', text: 'Mejor presentación de prueba.' },
    { id: 'fixture-three', kind: 'fix', text: 'Corrección de prueba.' },
    { id: 'fixture-four', kind: 'fix', text: 'Otra mejora de prueba.' },
    { id: '2026-09-24-novedades', kind: 'fix', text: 'Nota ya instalada.' },
  ];
  const data = Buffer.from(JSON.stringify({ schema: 1, source_sha: build, entries }));
  await page.route('**/release.json?*', route => route.fulfill({ json: {
    release: 'v99notes', build, files: { 'release-notes.json': {
      bytes: data.length, sha256: createHash('sha256').update(data).digest('hex'),
    } },
  } }));
  await page.route('**/release-notes.json?*', route => route.fulfill({ contentType: 'application/json', body: data }));
  await login(page);
  const notice = page.locator('.release-update-notice');
  await expect(notice.getByText('Nuevo encargo de prueba.')).toBeVisible({ timeout: 15_000 });
  await expect(notice.getByText('Nota ya instalada.')).toHaveCount(0);
  await notice.getByText('Más novedades', { exact: true }).click();
  await expect(notice.getByText('Otra mejora de prueba.')).toBeVisible();
  await expect(notice.getByRole('button', { name: 'Actualizar', exact: true })).toBeVisible();
  const origin = await page.evaluate(() => performance.timeOrigin);
  await notice.getByRole('button', { name: 'Ahora no', exact: true }).click();
  await expect(notice).toHaveCount(0);
  expect(await page.evaluate(() => performance.timeOrigin)).toBe(origin);
});

test('login → menú → Así juegas → refresh → ESC conserva navegación', async ({ page }) => {
  await mockApi(page);
  await login(page);

  await expect(page.getByText('2 usuarios online', { exact: true })).toHaveCount(0);
  await buttonWithVisibleText(page, 'Así juegas').click();
  await expect(page.getByRole('heading', { name: 'Así juegas', exact: true })).toBeVisible();

  await page.reload();
  await expect(page.getByRole('heading', { name: 'Así juegas', exact: true })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('region', { name: 'Modos principales' })).toBeVisible();
});


test('Partida rápida · una partida activa sobrevive a reload/deploy y vuelve al tablero', async ({ page }) => {
  await mockApi(page);
  await login(page);

  await buttonWithVisibleText(page, 'Partida rápida').click();
  await expect(page.getByRole('dialog', { name: 'Configurar partida rápida' })).toBeVisible();
  await page.getByRole('button', { name: 'Empezar partida', exact: true }).click();
  await expect(gameTurn(page)).toBeVisible();

  const warRoomMatthias = page.locator('.game-3d-turn-pill[data-matthias-war-room-presence="king-piece"]');
  const matthiasAvatar = page.locator('.game-player-rail.is-cpu .game-player-avatar.has-portrait img');
  await expect(warRoomMatthias.or(matthiasAvatar)).toBeVisible();
  if (await warRoomMatthias.isVisible()) {
    await expect(warRoomMatthias.getByRole('heading', { name: 'Matthias', exact: true })).toBeVisible();
    await expect(warRoomMatthias.locator('[data-three-face-rig="face-v1"]')).toHaveCount(0);
  } else {
    // Explicit 2D remains a supported user preference; its player rail may
    // still use the canonical CPU portrait because Matthias is not embodied
    // as the 3D king in that renderer.
    await expect(matthiasAvatar).toBeVisible();
    expect(await matthiasAvatar.evaluate((img) => img.naturalWidth)).toBeGreaterThan(0);
  }

  await expectDurableActiveSession(page, 'game');
  await reloadAndProveNewDocument(page);
  await expect(gameTurn(page)).toBeVisible();
  await expect(page.getByText('Restaurando partida en curso…', { exact: true })).toHaveCount(0);
  await expect(buttonWithVisibleText(page, 'Partida rápida')).toHaveCount(0);
});


test('Partida rápida · Back del navegador conserva la misma partida activa', async ({ page }) => {
  await mockApi(page);
  await login(page);

  await buttonWithVisibleText(page, 'Partida rápida').click();
  await page.getByRole('button', { name: 'Empezar partida', exact: true }).click();
  await expect(gameTurn(page)).toBeVisible();

  const activeGameId = async () => page.evaluate((sessionKey) => {
    const raw = window.localStorage.getItem(sessionKey);
    if (!raw) return null;
    try { return JSON.parse(raw)?.gameId || null; } catch { return null; }
  }, ACTIVE_GAME_SESSION_KEY);

  const originalUrl = page.url();
  const beforeGameId = await expect.poll(activeGameId, {
    message: 'la partida activa debe estar persistida antes de Back',
    timeout: 5_000,
  }).not.toBeNull().then(async () => activeGameId());

  await page.evaluate(() => window.history.back());
  await page.waitForTimeout(350);

  // En navegador/PWA Back puede cerrar la superficie actual o salir del
  // documento. Ninguno de los dos gestos equivale a abandonar/rendirse.
  if (page.url() !== originalUrl) {
    await page.goto(originalUrl, { waitUntil: 'domcontentloaded' });
  }

  const continueButton = buttonWithVisibleText(page, 'Continuar partida');
  if (await continueButton.isVisible().catch(() => false)) await continueButton.click();

  await expect(gameTurn(page)).toBeVisible({ timeout: 20_000 });
  await expect.poll(activeGameId, {
    message: 'Back debe recuperar exactamente la misma partida, no crear otra',
    timeout: 5_000,
  }).toBe(beforeGameId);
});


test('Torneo · una partida activa sobrevive a reload y no vuelve al menú', async ({ page }) => {
  await mockApi(page);
  await login(page);

  await buttonWithHeading(page, 'Torneo').click();
  await expect(page.getByRole('heading', { name: 'Siguiente rival', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Jugar siguiente partida', exact: true }).click();
  await expect(gameTurn(page)).toBeVisible();
  // El tablero puede aparecer antes de que el efecto de continuidad haya
  // persistido el sobre de torneo y su marcador de ruta. Recargar en ese hueco
  // compite con el montaje/desmontaje inicial y convierte el smoke en una
  // carrera del navegador en vez de validar recovery.
  await expectDurableActiveSession(page, 'tournamentGame');

  await reloadAndProveNewDocument(page);
  await expect(gameTurn(page)).toBeVisible();
  await expect(page.getByRole('region', { name: 'Modos principales' })).toHaveCount(0);
  await expect(page.getByRole('heading', { name: 'Siguiente rival', exact: true })).toHaveCount(0);
});


test('Partida rápida · un 503 al restaurar conserva la ruta y permite reintentar sin caer a Home', async ({ page }) => {
  await mockApi(page);
  await login(page);

  await buttonWithVisibleText(page, 'Partida rápida').click();
  const startQuickMatch = page.getByRole('button', { name: 'Empezar partida', exact: true });
  await expect(startQuickMatch).toBeVisible({ timeout: 20_000 });
  await expect(startQuickMatch).toBeEnabled();
  // Este smoke valida recovery, no la mecánica de pointer. El render 3D puede
  // mantener el bounding box moviéndose durante unos frames bajo carga CI y
  // Playwright se queda esperando "stable" aunque el CTA ya sea accionable.
  await startQuickMatch.evaluate((button) => button.click());
  await expect(gameTurn(page)).toBeVisible({ timeout: 20_000 });
  // Bajo carga CI el tablero 3D puede pintar antes de que el efecto de
  // continuidad haya terminado. Sincronizamos con la señal de producto que
  // sólo aparece tras guardar el sobre local y después acreditamos las claves
  // concretas que necesita el restore.
  await expect(page.getByRole('status', {
    name: 'La última posición confirmada está guardada.',
  })).toBeVisible({ timeout: 20_000 });
  await expectDurableActiveSession(page, 'game');

  // Arm the failures only after the game is fully mounted. Supplying GET
  // failures to mockApi up front lets an eager post-create reconciliation
  // consume them before reload, turning this restoration contract into a race.
  let failRestoreGets = true;
  await page.route('http://localhost:4000/api/games/*', async (route) => {
    if (route.request().method() === 'GET' && failRestoreGets) {
      await route.fulfill({
        status: 503,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Servicio temporalmente no disponible' }),
      });
      return;
    }
    await route.fallback();
  });

  await reloadAndProveNewDocument(page);
  await expect(page.getByText('La partida sigue guardada.', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Reintentar recuperación', exact: true })).toBeVisible();
  failRestoreGets = false;
  await expect(page.getByRole('region', { name: 'Modos principales' })).toHaveCount(0);
  await expect(buttonWithVisibleText(page, 'Partida rápida')).toHaveCount(0);

  await page.getByRole('button', { name: 'Reintentar recuperación', exact: true }).click();
  await expect(gameTurn(page)).toBeVisible();
});


test('admin · clicar usuarios online abre el Panel Admin', async ({ page }) => {
  await mockApi(page, { isAdmin: true });
  await login(page);

  const online = page.getByRole('button', { name: '2 usuarios online', exact: true });
  await expect(online).toBeVisible();
  await online.click();
  await expect(page.getByRole('heading', { name: 'Usuarios registrados', exact: true })).toBeVisible();
});


test('Combat Chess · Campaña abre el mapa estratégico y mantiene la intel oculta', async ({ page }) => {
  await mockApi(page);
  await login(page);

  const map = await openCampaignMap(page);
  await expect(map.getByText(/CPU \d+/i)).toHaveCount(0);

  const availableRoute = map.getByRole('button', { name: /Elegir esta ruta/ }).first();
  await expect(availableRoute).toBeVisible();
  await availableRoute.click();
  await dismissTutorialIfVisible(page);

  await expect(page.getByLabel('Resumen táctico')).toBeVisible();
  await expect(page.getByText('Sin reconocimiento', { exact: true })).toBeVisible();
  await expect(page.getByText('CPU exacta', { exact: true })).toHaveCount(0);
});


test('Combat Chess · mapa conserva art y todos los nodos dentro del lienzo', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockApi(page);
  await login(page);

  const mapRegion = await openCampaignMap(page);
  const canvas = mapRegion.locator('.combat-campaign-map');
  const art = canvas.locator('.campaign-map-art');
  await expect(canvas).toBeVisible();
  await expect(art).toBeVisible();

  const background = await art.evaluate((element) => getComputedStyle(element).backgroundImage);
  expect(background).not.toBe('none');

  const geometry = await canvas.evaluate((element) => {
    const outer = element.getBoundingClientRect();
    const box = (node) => {
      const rect = node.getBoundingClientRect();
      return { left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom };
    };
    const nodes = [...element.querySelectorAll('.campaign-map-point')].map(box);
    const decisions = [...element.querySelectorAll('.campaign-route-decision')].map(box);
    return { outer: { left: outer.left, right: outer.right, top: outer.top, bottom: outer.bottom }, nodes, decisions };
  });
  expect(geometry.nodes.length).toBeGreaterThan(8);
  for (const item of [...geometry.nodes, ...geometry.decisions]) {
    expect(item.left).toBeGreaterThanOrEqual(geometry.outer.left - 1);
    expect(item.right).toBeLessThanOrEqual(geometry.outer.right + 1);
    expect(item.top).toBeGreaterThanOrEqual(geometry.outer.top - 1);
    expect(item.bottom).toBeLessThanOrEqual(geometry.outer.bottom + 1);
  }
});

test('Combat Chess · Campaña permite jugar con defaults en un clic y deja el despliegue manual opcional', async ({ page }) => {
  await mockApi(page);
  await login(page);
  await openCampaignBriefing(page);

  await page.getByRole('button', { name: /PREPARAR EJÉRCITO/i }).click();
  await dismissTutorialIfVisible(page);
  await expect(page.getByLabel('Resumen de preparación')).toBeVisible();
  await expect(page.locator('[data-combat-preparation-room="combat-operations-room"] [data-board3d-war-room="true"]')).toBeVisible({ timeout: 45_000 });
  await expect(page.locator('[data-combat-preparation-room="combat-operations-room"] [data-board3d-war-room="true"]'))
    .toHaveAttribute('data-board3d-variant', 'combat-ops');
  await expect(page.locator('[data-combat-preparation-room="combat-operations-room"] .board3d-main-canvas')).toBeVisible({ timeout: 45_000 });
  await expect(page.getByRole('button', { name: /Editar formación desde el tablero/i })).toBeVisible();

  const quick = page.getByRole('button', { name: /¡ENTRAR EN COMBATE!|ORGANIZAR Y COMBATIR/i });
  await expect(quick).toBeVisible();
  await quick.click({ timeout: 30_000 });
  await expect(page.getByRole('complementary', { name: 'Registro de batalla y estado táctico' })).toBeVisible();
});


test('Mesa de Guerra · hover abre ficha y doble clic mueve Tablero ↔ Banquillo', async ({ page }) => {
  await mockApi(page);
  await login(page);
  await openCampaignBriefing(page);
  const deployment = await openDeployment(page);

  const pawnSquare = deployment.getByRole('button', { name: /Casilla a2,/ });
  const pawn = pawnSquare.locator('img.piece.piece-event-target');
  await expect(pawn).toBeVisible();

  await pawn.hover();
  await expect(page.getByRole('dialog', { name: /Ficha de unidad de/i })).toBeVisible();
  await page.keyboard.press('Escape');

  await pawn.dblclick();
  await expect(deployment.getByText('Banquillo · 1', { exact: true })).toBeVisible();
  await expect(pawnSquare.locator('img.piece')).toHaveCount(0);

  const reserve = deployment.locator('.deployment-reserve-list .deployment-unit-card').first();
  await expect(reserve).toBeVisible();
  await reserve.dblclick();
  await expect(deployment.getByText('Banquillo · 0', { exact: true })).toBeVisible();
  await expect(pawnSquare.locator('img.piece.piece-event-target')).toBeVisible();
});


test('Combat Chess · una batalla activa sobrevive a reload y no vuelve a Setup', async ({ page }) => {
  await mockApi(page);
  await login(page);
  await openCampaignBriefing(page);
  await page.getByRole('button', { name: /PREPARAR EJÉRCITO/i }).click();
  await dismissTutorialIfVisible(page);
  const quick = page.getByRole('button', { name: /¡ENTRAR EN COMBATE!|ORGANIZAR Y COMBATIR/i });
  await expect(quick).toBeVisible();
  await quick.click({ timeout: 30_000 });
  await expect(page.getByRole('complementary', { name: 'Registro de batalla y estado táctico' })).toBeVisible();

  // A genuine human/CPU turn must be durable before the new release appears.
  await clickBoardMove(page, 'e2', 'e4');
  await expect(page.locator('.combat-battle-screen .status-line')).toHaveText('Tu turno', { timeout: 20_000 });

  const durableCombatState = () => page.evaluate(() => {
    const campaign = JSON.parse(localStorage.getItem('chess-study-combat-campaign-v1') || 'null');
    const roster = JSON.parse(localStorage.getItem('chess-study-combat-roster') || 'null');
    const bucket = JSON.parse(sessionStorage.getItem('chess-study-active-combat-session-v1') || 'null');
    const battle = Object.values(bucket?.sessions || {}).find((entry) => entry.phase === 'battle');
    return {
      campaign: campaign && {
        seed: campaign.seed, phase: campaign.phase, currentNodeId: campaign.currentNodeId,
        selectedNodeId: campaign.selectedNodeId, route: campaign.route,
        operationalCredits: campaign.operationalCredits, intelligenceByNode: campaign.intelligenceByNode,
      },
      army: roster && {
        identities: roster.identities, unitRecords: roster.unitRecords, memorial: roster.memorial,
        pieces: roster.pieces,
      },
      battle: battle && {
        sessionId: battle.sessionId, campaignId: battle.campaignId, encounterId: battle.encounterId,
        fen: battle.fen, registry: battle.registry, humanColor: battle.humanColor,
        combatLog: battle.combatLog, battleParticipants: battle.battleParticipants,
        unitBattleStats: battle.unitBattleStats,
      },
    };
  });

  await expect.poll(async () => {
    const state = await durableCombatState();
    return Boolean(state.campaign?.seed && state.army?.identities &&
      Object.keys(state.army.identities).length > 0 && state.battle?.fen &&
      (state.battle.combatLog || []).length > 0);
  }, { timeout: 10_000 }).toBe(true);
  const beforeDeploy = await durableCombatState();
  const originalDocument = await page.evaluate(() => performance.timeOrigin);

  // A new deploy must not suggest an interrupting refresh while a battle is active.
  await page.route('**/release.json?*', (route) => route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({ release: 'v99combat', build: 'f'.repeat(40) }),
  }));
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  const update = page.locator('.release-update-notice');
  await expect(update).toContainText('Nueva versión disponible', { timeout: 10_000 });
  await expect(update).toContainText('Puedes continuar aquí');
  await expect(update.getByRole('button', { name: 'Actualizar', exact: true })).toHaveCount(0);
  await expect(update.getByRole('button', { name: 'Después', exact: true })).toBeVisible();
  expect(await page.evaluate(() => performance.timeOrigin)).toBe(originalDocument);
  expect(await durableCombatState()).toEqual(beforeDeploy);
  await update.getByRole('button', { name: 'Después', exact: true }).click();
  await expect(update).toHaveCount(0);

  // If the player then does refresh, this exact campaign, army and progressed
  // battle must be restored; a new Setup/rookie army would be data loss.
  await page.reload();
  await expect(page.getByRole('complementary', { name: 'Registro de batalla y estado táctico' })).toBeVisible();
  await expect(page.getByRole('region', { name: 'Preparar despliegue de Combat Chess' })).toHaveCount(0);
  expect(await durableCombatState()).toEqual(beforeDeploy);
});


test('Mesa de Guerra · clic simple fija la ficha sin mover la unidad', async ({ page }) => {
  await mockApi(page);
  await login(page);
  await openCampaignBriefing(page);
  const deployment = await openDeployment(page);

  const pawnSquare = deployment.getByRole('button', { name: /Casilla a2,/ });
  const pawn = pawnSquare.locator('img.piece.piece-event-target');
  await expect(pawn).toBeVisible();
  await pawn.click();

  const dossier = page.getByRole('dialog', { name: /Ficha de unidad de/i });
  await expect(dossier).toBeVisible();
  await expect(dossier.getByText(/Fijada/i)).toBeVisible();
  await expect(pawnSquare.locator('img.piece.piece-event-target')).toBeVisible();
  await expect(deployment.getByText('Banquillo · 0', { exact: true })).toBeVisible();
});


test('Combat Chess · la batalla usa el rail derecho como Registro de batalla', async ({ page }) => {
  await mockApi(page);
  await login(page);
  await openCampaignBriefing(page);
  const deployment = await openDeployment(page);
  await deployment.getByRole('button', { name: 'CONFIRMAR DESPLIEGUE', exact: true }).click();
  await page.getByRole('button', { name: /INICIAR COMBATE/i }).click();

  const rail = page.getByRole('complementary', { name: 'Registro de batalla y estado táctico' });
  await expect(rail).toBeVisible();
  await expect(rail.getByRole('heading', { name: 'Registro de batalla', exact: true })).toBeVisible();
  await expect(page.getByText(/Chat de partida/i)).toHaveCount(0);
});


test('móvil 360/390/430px · Home y briefing Combat no desbordan horizontalmente', async ({ page }) => {
  const widths = [360, 390, 430];
  await page.setViewportSize({ width: 390, height: 844 });
  await mockApi(page);
  await login(page);

  await expect(page.getByRole('region', { name: 'Hoy en Chess Studio' })).toBeVisible();
  for (const width of widths) {
    await test.step(`Home ${width}px`, async () => {
      await page.setViewportSize({ width, height: 844 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
    });
  }

  await openCampaignBriefing(page);
  await expect(page.getByLabel('Resumen táctico')).toBeVisible();
  for (const width of widths) {
    await test.step(`Briefing Combat ${width}px`, async () => {
      await page.setViewportSize({ width, height: 844 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
    });
  }
});


test('cuenta nueva · Login y bienvenida inicial son claros y no desbordan en móvil', async ({ page }) => {
  const widths = [360, 390, 430];
  await page.setViewportSize({ width: 390, height: 844 });
  await mockApi(page);
  await page.goto('./');

  for (const width of widths) {
    await test.step(`Login ${width}px`, async () => {
      await page.setViewportSize({ width, height: 844 });
      await expect(page.getByRole('heading', { name: 'Iniciar sesión', exact: true })).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
    });
  }

  await page.getByLabel('Usuario').fill('e2e');
  await page.getByLabel('Contraseña').fill('clave123456');
  await page.getByRole('button', { name: 'Entrar' }).click();
  const guide = page.getByRole('region', { name: 'Guía rápida de Chess Studio' });
  await expect(guide).toBeVisible();
  await expect(guide.getByRole('heading', { name: 'Guten Morgen. Soy Matthias.', exact: true })).toBeVisible();
  await expect(guide.getByText(/mayor cabronazo ajedrecista.*Tajo/i)).toBeVisible();
  await expect(buttonWithHeading(page, 'Torneo')).toHaveClass(/home-onboarding-target/);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);

  await guide.getByRole('button', { name: /^Juega una partida\./ }).click();
  await expect(page.getByRole('heading', { name: 'Siguiente rival', exact: true })).toBeVisible();
});

test('móvil 390px · Admin sigue legible y sin overflow global', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockApi(page, { isAdmin: true });
  await login(page);
  await page.getByRole('button', { name: '2 usuarios online', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Usuarios registrados', exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
});


test('Combat Chess · salir al menú conserva campaña y batalla activas', async ({ page }) => {
  await mockApi(page);
  await login(page);
  await openCampaignBriefing(page);
  await page.getByRole('button', { name: /PREPARAR EJÉRCITO/i }).click();
  await dismissTutorialIfVisible(page);
  const quick = page.getByRole('button', { name: /¡ENTRAR EN COMBATE!|ORGANIZAR Y COMBATIR/i });
  await expect(quick).toBeVisible();
  // The CTA starts the War Room immediately; do not let Playwright keep waiting
  // on unrelated app navigation/lifecycle work after the successful transition.
  await quick.click({ noWaitAfter: true });
  await expect(page.getByRole('complementary', { name: 'Registro de batalla y estado táctico' })).toBeVisible();

  const exit = page.getByRole('button', { name: 'Salir', exact: true });
  await expect(exit).toBeVisible();
  await exit.click();

  let exitDialog = page.getByRole('dialog', { name: '¿Qué quieres hacer?' });
  await expect(exitDialog).toBeVisible();
  await expect(exitDialog.getByRole('button', { name: 'Salir al castillo', exact: true })).toBeVisible();
  await expect(exitDialog.getByRole('button', { name: 'Abandonar partida y asumir bajas', exact: true })).toBeVisible();
  await exitDialog.getByRole('button', { name: 'Seguir jugando', exact: true }).click();

  await expect(page.getByRole('complementary', { name: 'Registro de batalla y estado táctico' })).toBeVisible();
  await exit.click();
  exitDialog = page.getByRole('dialog', { name: '¿Qué quieres hacer?' });
  await exitDialog.getByRole('button', { name: 'Salir al castillo', exact: true }).click();
  await expect(page.getByRole('region', { name: 'Modos principales' })).toBeVisible();

  // SPA transition: the click completes before an unrelated scheduled navigation.
  // Do not let Playwright's implicit navigation wait turn a successful re-entry into a false failure.
  await buttonWithVisibleText(page, 'Combat Chess · Campaña').click({ noWaitAfter: true });
  await expect(page.getByRole('complementary', { name: 'Registro de batalla y estado táctico' })).toBeVisible({ timeout: 20000 });
  await expect(page.getByRole('button', { name: /Empezar campaña/i })).toHaveCount(0);
});

test('Partida rápida · las 64 casillas mantienen una geometría uniforme y el chat acompaña la mesa', async ({ page }) => {
  await mockApi(page);
  await login(page);
  await buttonWithVisibleText(page, 'Partida rápida').click();
  await page.getByRole('button', { name: 'Empezar partida', exact: true }).click();
  await expect(gameTurn(page)).toBeVisible();

  const geometry = await page.locator('.game-screen .board-grid > .square').evaluateAll((squares) => squares.map((square) => {
    const rect = square.getBoundingClientRect();
    return { width: rect.width, height: rect.height };
  }));
  expect(geometry).toHaveLength(64);
  const widths = geometry.map((item) => item.width);
  const heights = geometry.map((item) => item.height);
  expect(Math.max(...widths) - Math.min(...widths)).toBeLessThan(0.2);
  expect(Math.max(...heights) - Math.min(...heights)).toBeLessThan(0.2);
  expect(Math.abs(widths[0] - heights[0])).toBeLessThan(0.2);

  const boardStack = page.locator('.game-screen .game-board-stack');
  const chatRail = page.getByRole('complementary', { name: 'Chat de partida' });
  const [boardBox, chatBox] = await Promise.all([boardStack.boundingBox(), chatRail.boundingBox()]);
  expect(boardBox).not.toBeNull();
  expect(chatBox).not.toBeNull();
  expect(Math.abs(boardBox.height - chatBox.height)).toBeLessThan(2);
});

test('Home · Feedback abre y envía sin tumbar la pantalla ni deformar la cabecera', async ({ page }) => {
  await mockApi(page);
  await login(page);
  // On Home Feedback lives in the account menu: the crest must not deform.
  const trigger = page.locator('.masthead-account-trigger');
  const before = await trigger.boundingBox();
  expect(before).not.toBeNull();

  await openFeedback(page);
  const dialog = page.getByRole('dialog', { name: 'Dinos qué mejorar' });
  await expect(dialog).toBeVisible();
  await dialog.getByLabel('¿Qué pasó o qué cambiarías?').fill('Feedback E2E sin romper la pantalla.');
  await dialog.getByRole('button', { name: 'Enviar feedback' }).click();
  await expect(dialog.getByRole('heading', { name: 'Feedback enviado. Gracias.' })).toBeVisible();
  await dialog.getByRole('button', { name: 'Cerrar' }).click();
  await expect(dialog).toBeHidden();

  const after = await trigger.boundingBox();
  expect(after).not.toBeNull();
  expect(Math.abs(after.width - before.width)).toBeLessThan(1);
  expect(Math.abs(after.height - before.height)).toBeLessThan(1);
});

test('Home · la cuenta es el único control de cabecera y guarda Novedades y Feedback', async ({ page }) => {
  await mockApi(page);
  await login(page);
  await expect(page.locator('.masthead-feedback-trigger')).toHaveCount(0);
  await expect(page.locator('.masthead-release-trigger')).toHaveCount(0);
  const account = page.getByRole('button', { name: /Abrir menú de cuenta/ });
  await expect(account).toBeVisible();
  await account.click();
  const menu = page.getByRole('menu', { name: 'Cuenta' });
  await expect(menu.getByRole('menuitem', { name: /Abrir novedades/ })).toBeVisible();
  await expect(menu.getByRole('menuitem', { name: 'Enviar feedback', exact: true })).toBeVisible();
});


test('desktop 1440x900 · Partida completa cabe en viewport y la botonera comparte geometría', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockApi(page);
  await login(page);
  await buttonWithVisibleText(page, 'Partida rápida').click();
  await page.getByRole('button', { name: 'Empezar partida', exact: true }).click();
  await expect(gameTurn(page)).toBeVisible();
  await clickBoardMove(page, 'e2', 'e4');
  await expect(gameTurn(page)).toBeVisible();
  await expect(page.getByText('Opciones avanzadas', { exact: true })).toHaveCount(0);

  const fit = await page.evaluate(() => {
    const shell = document.querySelector('.app-shell-board-game');
    const board = document.querySelector('.game-screen .game-board-stack');
    const controls = document.querySelector('.game-screen .game-command-deck');
    const side = document.querySelector('.game-screen .game-side-column');
    if (!shell || !board || !controls || !side) return null;
    const boardRect = board.getBoundingClientRect();
    const controlsRect = controls.getBoundingClientRect();
    const sideRect = side.getBoundingClientRect();
    return {
      pageFits: document.documentElement.scrollHeight <= window.innerHeight + 2,
      boardBottom: boardRect.bottom,
      controlsBottom: controlsRect.bottom,
      sideBottom: sideRect.bottom,
      viewport: window.innerHeight,
    };
  });
  expect(fit).not.toBeNull();
  expect(fit.pageFits).toBe(true);
  expect(fit.boardBottom).toBeLessThanOrEqual(fit.viewport + 1);
  expect(fit.controlsBottom).toBeLessThanOrEqual(fit.viewport + 1);
  expect(fit.sideBottom).toBeLessThanOrEqual(fit.viewport + 1);

  const buttons = page.locator('.game-screen .game-controls button:visible');
  const heights = await buttons.evaluateAll((nodes) => nodes.map((node) => node.getBoundingClientRect().height));
  expect(heights.length).toBeGreaterThanOrEqual(2);
  expect(Math.max(...heights) - Math.min(...heights)).toBeLessThan(1);
});

test('desktop 1366x768 · Partida compacta conserva tablero, jugador y acciones dentro del viewport', async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 768 });
  await mockApi(page);
  await login(page);
  await buttonWithVisibleText(page, 'Partida rápida').click();
  await page.getByRole('button', { name: 'Empezar partida', exact: true }).click();
  await expect(gameTurn(page)).toBeVisible();
  await clickBoardMove(page, 'e2', 'e4');
  await expect(gameTurn(page)).toBeVisible();
  await expect(page.getByText('Opciones avanzadas', { exact: true })).toHaveCount(0);

  const bottomRail = page.locator('.game-screen .game-player-rail.is-human');
  const controls = page.locator('.game-screen .game-command-deck');
  await expect(bottomRail).toBeVisible();
  await expect(controls).toBeVisible();
  let [railBox, controlsBox] = await Promise.all([bottomRail.boundingBox(), controls.boundingBox()]);
  expect(railBox.bottom).toBeLessThanOrEqual(769);
  expect(controlsBox.bottom).toBeLessThanOrEqual(769);

  await page.setViewportSize({ width: 1280, height: 720 });
  [railBox, controlsBox] = await Promise.all([bottomRail.boundingBox(), controls.boundingBox()]);
  expect(railBox.bottom).toBeLessThanOrEqual(721);
  expect(controlsBox.bottom).toBeLessThanOrEqual(721);
  expect(await page.evaluate(() => document.documentElement.scrollHeight <= window.innerHeight + 2)).toBe(true);
});

test('desktop 1440x900 · Combat mantiene mesa y acciones coherentes dentro del viewport', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mockApi(page);
  await login(page);
  await openCampaignBriefing(page);
  await page.getByRole('button', { name: /PREPARAR EJÉRCITO/i }).click();
  await dismissTutorialIfVisible(page);
  const quick = page.getByRole('button', { name: /¡ENTRAR EN COMBATE!|ORGANIZAR Y COMBATIR/i });
  await expect(quick).toBeVisible();
  await quick.click();
  await expect(page.getByRole('complementary', { name: 'Registro de batalla y estado táctico' })).toBeVisible();

  const board = page.locator('.combat-battle-screen .game-board-stack');
  const controls = page.locator('.combat-game-controls');
  const [boardBox, controlsBox] = await Promise.all([board.boundingBox(), controls.boundingBox()]);
  expect(boardBox).not.toBeNull();
  expect(controlsBox).not.toBeNull();
  expect(boardBox.bottom).toBeLessThanOrEqual(901);
  expect(controlsBox.bottom).toBeLessThanOrEqual(901);

  const heights = await controls.locator('button:visible').evaluateAll((nodes) => nodes.map((node) => node.getBoundingClientRect().height));
  expect(heights.length).toBeGreaterThanOrEqual(2);
  expect(Math.max(...heights) - Math.min(...heights)).toBeLessThan(1);
});


test('Onboarding Home · Matthias presenta cuatro pasos y Escuela va primero', async ({ page }) => {
  await mockApi(page);
  await login(page);

  let guide = page.getByRole('region', { name: 'Guía rápida de Chess Studio' });
  await expect(guide).toBeVisible();
  await expect(guide.getByText(/MATTHIAS · GUÍA DE CAMPO/i)).toBeVisible();

  const schoolStep = guide.getByRole('button', { name: /^Entra en la Escuela de Matthias\./ });
  const gameStep = guide.getByRole('button', { name: /^Juega una partida\./ });
  const puzzleStep = guide.getByRole('button', { name: /^Resuelve un puzzle\./ });
  const insightsStep = guide.getByRole('button', { name: 'Mira Así juegas. Convierte tus partidas en una siguiente acción.', exact: true });
  await expect(schoolStep).toBeEnabled();
  await expect(gameStep).toBeEnabled();
  await expect(puzzleStep).toBeEnabled();
  await expect(insightsStep).toBeEnabled();

  const schoolCard = buttonWithHeading(page, 'Escuela de Matthias');
  await expect(schoolCard).toHaveClass(/home-onboarding-target/);
  await expect(schoolCard.getByText('PASO 1/4 · SIGUIENTE', { exact: true })).toBeVisible();

  await schoolStep.click();
  await expect(page.getByRole('heading', { name: 'Aprende jugando. Aprueba demostrando.', exact: true })).toBeVisible();
  await page.keyboard.press('Escape');
  guide = page.getByRole('region', { name: 'Guía rápida de Chess Studio' });
  await expect(guide).toBeVisible();

  await guide.getByRole('button', { name: /^Juega una partida\./ }).click();
  await expect(page.getByRole('heading', { name: 'Siguiente rival', exact: true })).toBeVisible();
  await page.keyboard.press('Escape');
  guide = page.getByRole('region', { name: 'Guía rápida de Chess Studio' });
  await expect(guide).toBeVisible();

  await guide.getByRole('button', { name: /^Resuelve un puzzle\./ }).click();
  await expect(page.locator('.puzzle-screen')).toBeVisible();
  await page.keyboard.press('Escape');
  guide = page.getByRole('region', { name: 'Guía rápida de Chess Studio' });
  await expect(guide).toBeVisible();

  await guide.getByRole('button', { name: 'Mira Así juegas. Convierte tus partidas en una siguiente acción.', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Así juegas', exact: true })).toBeVisible();
});


test('Home · un 503 al iniciar partida deja un error visible junto a la acción, no en el footer', async ({ page }) => {
  await mockApi(page, { gameCreateFailures: 1 });
  await login(page);

  await buttonWithVisibleText(page, 'Partida rápida').click();
  await page.getByRole('button', { name: 'Empezar partida', exact: true }).click();

  const dialog = page.getByRole('dialog', { name: 'Configurar partida rápida' });
  await expect(dialog).toBeVisible();
  const alert = dialog.getByRole('alert');
  await expect(alert).toContainText('Chess Studio ha tenido un problema');
  await expect(dialog.getByRole('button', { name: 'Empezar partida', exact: true })).toBeEnabled();
});


test('resiliencia · un 503 después de persistir create reusa Idempotency-Key y no duplica partida', async ({ page }) => {
  const requests = [];
  await mockApi(page, { gameCreateCommitThenFailures: 1, requestLog: requests });
  await login(page);

  await buttonWithVisibleText(page, 'Partida rápida').click();
  const dialog = page.getByRole('dialog', { name: 'Configurar partida rápida' });
  await dialog.getByRole('button', { name: 'Empezar partida', exact: true }).click();
  await expect(dialog.getByRole('alert')).toBeVisible();

  await dialog.getByRole('button', { name: 'Empezar partida', exact: true }).click();
  await expect(gameTurn(page)).toBeVisible();

  const creates = requests.filter((item) => item.method === 'POST' && item.path.endsWith('/api/games'));
  expect(creates).toHaveLength(2);
  expect(creates[0].idempotencyKey).toBeTruthy();
  expect(creates[1].idempotencyKey).toBe(creates[0].idempotencyKey);
});


test('golden journey · onboarding → partida/reload → mate → puzzle → Combat/reload', async ({ page }) => {
  await page.addInitScript(() => { Math.random = () => 0; });
  await mockApi(page, { gameScenario: 'mate' });
  await login(page);

  const guide = page.getByRole('region', { name: 'Guía rápida de Chess Studio' });
  await expect(guide).toBeVisible();
  await expect(buttonWithHeading(page, 'Torneo')).toHaveClass(/home-onboarding-target/);
  const dismiss = guide.getByRole('button', { name: 'Ahora no', exact: true });
  if (await dismiss.isVisible().catch(() => false)) await dismiss.click();

  await buttonWithVisibleText(page, 'Partida rápida').click();
  await page.getByRole('dialog', { name: 'Configurar partida rápida' })
    .getByRole('button', { name: 'Empezar partida', exact: true }).click();
  await expect(gameTurn(page)).toBeVisible();
  await page.reload();
  await expect(gameTurn(page)).toBeVisible();

  await clickBoardMove(page, 'g6', 'g7');
  const endgame = page.getByRole('dialog').filter({ has: page.getByRole('heading', { name: 'Jaque mate', exact: true }) });
  await expect(endgame).toBeVisible();
  await expect(endgame.getByText('¡Has ganado la partida!', { exact: true })).toBeVisible();
  await endgame.getByRole('button', { name: 'Volver al castillo', exact: true }).click();
  await waitForHomeInteractive(page);

  const learningMore = page.locator('details.home-learning-more');
  if (!(await learningMore.evaluate((node) => node.open))) await learningMore.locator('summary').click();
  await learningMore.getByRole('button').filter({ has: learningMore.getByRole('heading', { name: 'Puzzles', exact: true }) }).click();
  await expect(page.getByText('Mate en 1', { exact: true }).first()).toBeVisible();
  await clickBoardMove(page, 'a1', 'a8');
  await expect(page.getByText('¡Resuelto!', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: '← Volver al menú', exact: true }).click();
  await expect(page.getByRole('region', { name: 'Modos principales' })).toBeVisible();

  await openCampaignBriefing(page);
  await page.getByRole('button', { name: /PREPARAR EJÉRCITO/i }).click();
  await dismissTutorialIfVisible(page);
  const quick = page.getByRole('button', { name: /¡ENTRAR EN COMBATE!|ORGANIZAR Y COMBATIR/i });
  await expect(quick).toBeVisible();
  await quick.click();
  await expect(page.getByRole('complementary', { name: 'Registro de batalla y estado táctico' })).toBeVisible();

  await page.reload();
  await expect(page.getByRole('complementary', { name: 'Registro de batalla y estado táctico' })).toBeVisible();
  await expect(page.locator('.error-boundary-screen')).toHaveCount(0);
});


test('resiliencia · jugada persistida con respuesta perdida se reintenta sin doble movimiento', async ({ page }) => {
  const requests = [];
  await mockApi(page, { gameScenario: 'opening', moveCommitThenFailures: 1, requestLog: requests });
  await login(page);
  await buttonWithVisibleText(page, 'Partida rápida').click();
  await page.getByRole('dialog', { name: 'Configurar partida rápida' })
    .getByRole('button', { name: 'Empezar partida', exact: true }).click();
  await expect(gameTurn(page)).toBeVisible();

  await clickBoardMove(page, 'e2', 'e4');
  await expect(page.getByRole('button', { name: /^Casilla e2, peón blanco/i })).toBeVisible();

  await clickBoardMove(page, 'e2', 'e4');
  await expect(page.getByRole('button', { name: /^Casilla e4, peón blanco/i })).toBeVisible();
  await expect(page.getByRole('button', { name: /^Casilla e5, peón negro/i })).toBeVisible();

  const moves = requests.filter((item) => item.method === 'POST' && /\/api\/games\/[^/]+\/move$/.test(item.path));
  expect(moves).toHaveLength(2);
  expect(moves[0].idempotencyKey).toBeTruthy();
  expect(moves[1].idempotencyKey).toBe(moves[0].idempotencyKey);
});


// The clock below starts when the actual HTTP move is sent, not when the user
// clicks a square: animations and slow software-rendered canvases are excluded.
// A fast CPU should be paced, while a slow CPU must not pay the delay *again*.
for (const [label, serverDelayMs, minimumMs, maximumMs] of [
  ['fast CPU respects the presentation floor', 0, 1250, 4300],
  ['slow CPU does not receive another presentation pause', 3500, 3350, 5400],
]) {
  test(`Matthias · ${label}`, async ({ page }) => {
    test.setTimeout(45_000);
    await page.addInitScript(() => {
      localStorage.setItem('chess-study-device-board-renderer-v1', '2d');
    });
    await mockApi(page);
    let requestStartedAt = null;
    await page.route('**/api/games/*/move', async (route) => {
      requestStartedAt ??= Date.now();
      if (serverDelayMs) await new Promise((resolve) => setTimeout(resolve, serverDelayMs));
      await route.fallback(); // The existing authoritative mock computes the CPU reply.
    });

    await login(page);
    await buttonWithVisibleText(page, 'Partida rápida').click();
    await page.getByRole('button', { name: 'Empezar partida', exact: true }).click();
    await expect(gameTurn(page)).toBeVisible();

    await clickBoardMove(page, 'e2', 'e4');
    await expect(gameTurn(page, 'La CPU está pensando…')).toBeVisible();
    await expect(gameTurn(page)).toBeVisible({ timeout: 12_000 });

    expect(requestStartedAt, 'the real move endpoint must have been called').not.toBeNull();
    const elapsed = Date.now() - requestStartedAt;
    expect(elapsed, `${label}: no premature or sequential CPU move presentation`).toBeGreaterThanOrEqual(minimumMs);
    expect(elapsed, `${label}: avoid an extra 2–3s after the CPU is ready`).toBeLessThan(maximumMs);
  });
}
