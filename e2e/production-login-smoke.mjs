// Protected-main production smoke. No network mocks, screenshots, traces,
// personal credentials, or persistent browser state. Never run in local E2E.
import { randomBytes } from 'node:crypto';
import { chromium, request } from '@playwright/test';

const APP = 'https://chess-studio.shadowops.dpdns.org';
const API = 'https://chess-studio-api.shadowops.dpdns.org/api';
const invite = process.env.CHESS_SYNTHETIC_INVITE_CODE;
if (process.env.GITHUB_ACTIONS !== 'true' || process.env.GITHUB_REF !== 'refs/heads/main' || !invite) {
  console.error('Production browser smoke requires protected main and disposable invite');
  process.exit(1);
}
const username = 'ci_smoke_' + randomBytes(8).toString('hex');
const password = 'CS!' + randomBytes(32).toString('base64url');
console.log('::add-mask::' + username);
console.log('::add-mask::' + password);
let phase = 'setup';
let failed = false;
let attemptedRegistration = false;
let token = '';
let browser;
let client;
function requireCondition(condition) {
  if (!condition) throw new Error('Production smoke assertion failed');
}
async function post(path, data, bearer) {
  return client.post(API + path, {
    data, timeout: 20000, maxRedirects: 0,
    headers: bearer ? { Authorization: 'Bearer ' + bearer } : {},
  });
}
async function readToken(response) {
  const payload = await response.json();
  requireCondition(typeof payload.token === 'string' && payload.token.length > 0);
  console.log('::add-mask::' + payload.token);
  return payload.token;
}
try {
  client = await request.newContext({ userAgent: 'ChessStudioProductionBrowserSmoke/1' });
  phase = 'register disposable identity';
  attemptedRegistration = true;
  const registration = await post('/auth/register', {
    username, password, email: username + '@example.invalid', inviteCode: invite,
  });
  requireCondition(registration.status() === 201);
  token = await readToken(registration);

  phase = 'open public login';
  browser = await chromium.launch({ headless: true });
  const context = await browser.newContext({ locale: 'es-ES', reducedMotion: 'reduce' });
  // Only a safety boundary: no request is mocked or rewritten. Refuse to
  // transmit disposable login credentials to an unexpected endpoint.
  await context.route('**/auth/login*', async route => {
    const req = route.request();
    if (req.method() === 'POST' && req.url() !== API + '/auth/login') {
      await route.abort('blockedbyclient');
    } else {
      await route.continue();
    }
  });
  const page = await context.newPage();
  await page.goto(APP, { waitUntil: 'commit', timeout: 30000 });
  await page.getByRole('heading', { name: 'Iniciar sesión', exact: true })
    .waitFor({ state: 'visible', timeout: 45000 });
  await page.getByLabel('Usuario').fill(username);
  await page.getByLabel('Contraseña').fill(password);

  phase = 'browser POST canonical login';
  const [login] = await Promise.all([
    page.waitForResponse(response => response.request().method() === 'POST' &&
      response.url() === API + '/auth/login', { timeout: 30000 }),
    page.getByRole('button', { name: 'Entrar', exact: true }).click(),
  ]);
  requireCondition(login.status() === 200);
  token = await readToken(login);
  requireCondition(login.headers()['access-control-allow-origin'] === APP);
  phase = 'authenticated Home';
  await page.getByRole('region', { name: 'Modos principales', exact: true })
    .waitFor({ state: 'visible', timeout: 45000 });
  console.log('Production Chromium login and authenticated Home: OK');
} catch {
  // Playwright errors can contain form values or request/response data.
  console.error('Production browser smoke failed at phase: ' + phase);
  failed = true;
} finally {
  if (browser) {
    try { await browser.close(); } catch { failed = true; }
  }
  if (attemptedRegistration && client) {
    try {
      // Recover a cleanup token if the register response was lost or login
      // changed the session. Never delete an identity not generated here.
      if (!token) {
        const recovery = await post('/auth/login', { username, password });
        if (recovery.status() === 200) token = await readToken(recovery);
        else if (recovery.status() !== 401) throw new Error('cleanup lookup');
      }
      if (token) {
        let deleted = await post('/auth/delete-account', { password }, token);
        if (deleted.status() === 401) {
          const recovery = await post('/auth/login', { username, password });
          requireCondition(recovery.status() === 200);
          token = await readToken(recovery);
          deleted = await post('/auth/delete-account', { password }, token);
        }
        requireCondition(deleted.status() === 200);
        const verification = await post('/auth/login', { username, password });
        requireCondition(verification.status() === 401);
        console.log('Disposable production identity deleted and verified');
      } else {
        console.log('No disposable identity authenticated during cleanup');
      }
    } catch {
      console.error('Production disposable identity cleanup not certified');
      failed = true;
    }
  }
  if (client) await client.dispose().catch(() => { failed = true; });
}
process.exitCode = failed ? 1 : 0;
