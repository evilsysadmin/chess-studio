#!/usr/bin/env node
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { FRONTEND_CONTRACT_TESTS, FRONTEND_SMOKE_TESTS } from './frontend_test_groups.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '..');
const frontendSrc = path.join(root, 'frontend', 'src');
const backendDir = path.join(root, 'backend-python');
const e2eDir = path.join(root, 'e2e');
const workerRuntimeTest = path.join(root, 'infra', 'cloudflare', 'worker', 'index.test.mjs');
const read = (p) => fs.readFileSync(p, 'utf8');
const list = (dir, predicate) => fs.readdirSync(dir).filter(predicate).sort();
const listRecursive = (dir, predicate) => {
  const found = [];
  const walk = (current) => {
    for (const entry of fs.readdirSync(current, { withFileTypes: true })) {
      const full = path.join(current, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (predicate(entry.name)) found.push(path.relative(dir, full).split(path.sep).join('/'));
    }
  };
  walk(dir);
  return found.sort();
};
const fail = (message) => { throw new Error(message); };
const checkCiWiring = process.argv.includes('--ci-wiring');

const frontendFiles = listRecursive(frontendSrc, (name) => /\.test\.(?:js|jsx|mjs)$/.test(name));
const backendFiles = list(backendDir, (name) => /^test_.*\.py$/.test(name));
const e2eFiles = list(e2eDir, (name) => name.endsWith('.spec.js'));


// Chronicles/Tactics are independent games. Chess Studio retains only the Lab
// outbound link and separate historical save recovery in backend-python.
// Stop an accidental copy of their old frontend runtime or dedicated E2E from
// silently re-entering this repository after extraction (#5632).
const isEmbeddedChroniclesRuntimePath = (relativePath) => {
  const value = String(relativePath).replace(/\\/g, '/').toLowerCase();
  return (
    /^frontend\/src\/chronicles(?:\/.*|[^/]*\.(?:js|jsx|ts|tsx|json|css))$/.test(value) ||
    /^frontend\/src\/components\/chronicles[^/]*\.(?:js|jsx|ts|tsx|css)$/.test(value) ||
    /^e2e\/chronicles[^/]*\.spec\.js$/.test(value)
  );
};
for (const forbidden of [
  'frontend/src/chronicles/chroniclesGameBootstrap.js',
  'frontend/src/chroniclesOfMatthias.js',
  'frontend/src/components/ChroniclesOfMatthias.jsx',
  'frontend/src/components/ChroniclesOfMatthiasTactics.jsx',
  'frontend/src/components/ChroniclesOfMatthias.css',
  'e2e/chronicles-of-matthias-tactics.spec.js',
  'frontend\\src\\chronicles\\chroniclesMapCatalog.js',
]) {
  if (!isEmbeddedChroniclesRuntimePath(forbidden)) fail('Chronicles ownership classifier missed ' + forbidden);
}
for (const allowed of [
  'frontend/src/labChroniclesLink.js',
  'frontend/src/components/LabScreen.jsx',
  'backend-python/chronicles_api.py',
  'backend-python/legacy_chronicles_purge.py',
  'e2e/experiments-room-discoverability.spec.js',
]) {
  if (isEmbeddedChroniclesRuntimePath(allowed)) fail('Chronicles ownership classifier rejects the legitimate ' + allowed);
}
const retiredChroniclesPaths = [
  ...listRecursive(frontendSrc, (name) => /\.(?:js|jsx|ts|tsx|json|css)$/.test(name))
    .map((name) => 'frontend/src/' + name),
  ...e2eFiles.map((name) => 'e2e/' + name),
].filter(isEmbeddedChroniclesRuntimePath);
if (retiredChroniclesPaths.length) {
  fail('Chronicles/Tactics runtime belongs to evilsysadmin/chronicles-of-matthias, not Chess Studio: ' +
    retiredChroniclesPaths.join(', '));
}
if (!fs.existsSync(path.join(frontendSrc, 'labChroniclesLink.js'))) {
  fail('Missing outbound Chronicles Lab link; extraction must preserve navigation');
}

const frontendTests = frontendFiles.reduce((sum, name) => sum + (read(path.join(frontendSrc, name)).match(/\b(?:it|test)\s*\(/g)?.length || 0), 0);
const frontendParameterized = frontendFiles.reduce((sum, name) => sum + (read(path.join(frontendSrc, name)).match(/\b(?:it|test)\.each\s*\(/g)?.length || 0), 0);
const backendTests = backendFiles.reduce((sum, name) => sum + (read(path.join(backendDir, name)).match(/^(?:async\s+)?def test_[A-Za-z0-9_]+\s*\(/gm)?.length || 0), 0);
const e2eTests = e2eFiles.reduce((sum, name) => sum + (read(path.join(e2eDir, name)).match(/\btest\s*\(/g)?.length || 0), 0);
const workerTests = fs.existsSync(workerRuntimeTest) ? (read(workerRuntimeTest).match(/\btest\s*\(/g)?.length || 0) : 0;

const allTestFiles = [
  ...frontendFiles.map((name) => path.join(frontendSrc, name)),
  ...backendFiles.map((name) => path.join(backendDir, name)),
  ...e2eFiles.map((name) => path.join(e2eDir, name)),
  ...(fs.existsSync(workerRuntimeTest) ? [workerRuntimeTest] : []),
];
for (const file of allTestFiles) {
  const source = read(file);
  if (/\.(?:only|skip|todo)\s*\(/.test(source)) fail(`${path.relative(root, file)} contiene .only/.skip/.todo`);
}

const directRandomMutation = frontendFiles.filter((name) => /Math\.random\s*=/.test(read(path.join(frontendSrc, name))));
if (directRandomMutation.length) fail(`Mutación directa de Math.random en: ${directRandomMutation.join(', ')}. Usa vi.spyOn + mockRestore.`);

for (const name of frontendFiles) {
  const lines = read(path.join(frontendSrc, name)).split(/\r?\n/);
  for (const [index, line] of lines.entries()) {
    const match = line.match(/expect\((.+)\)\.(toBe|toEqual)\((.+)\)/);
    if (match && match[1].trim() === match[3].trim()) {
      fail(`${name}:${index + 1} contiene una aserción tautológica (${match[2]})`);
    }
  }
}

const implicitClockTests = frontendFiles.filter((name) => /new Date\(\)|Date\.now\(\)/.test(read(path.join(frontendSrc, name))));
if (implicitClockTests.length) fail(`Tests dependientes del reloj real: ${implicitClockTests.join(', ')}. Inyecta fecha o usa fake timers.`);

const storageWithoutReset = frontendFiles.filter((name) => {
  const source = read(path.join(frontendSrc, name));
  if (!/(?:localStorage|sessionStorage)\.(?:getItem|setItem|removeItem|clear)\s*\(/.test(source)) return false;
  return !/(?:localStorage|sessionStorage)\.clear\(\)/.test(source);
});
if (storageWithoutReset.length) fail(`Tests que usan Web Storage sin limpieza explícita: ${storageWithoutReset.join(', ')}`);

const contractBasenames = new Set(FRONTEND_CONTRACT_TESTS.map((relative) => relative.replace(/^src\//, '')));
const smokeBasenames = new Set(FRONTEND_SMOKE_TESTS.map((relative) => relative.replace(/^src\//, '')));
const overlap = [...smokeBasenames].filter((name) => contractBasenames.has(name));
if (overlap.length) fail(`Smoke y contract se solapan: ${overlap.join(', ')}`);

for (const relative of [...FRONTEND_SMOKE_TESTS, ...FRONTEND_CONTRACT_TESTS]) {
  const full = path.join(root, 'frontend', relative);
  if (!fs.existsSync(full)) fail(`Grupo frontend referencia un test inexistente: ${relative}`);
}

const sourceReaders = frontendFiles.filter((name) => /(?:readFileSync|fs\.readFileSync)/.test(read(path.join(frontendSrc, name))));
if (sourceReaders.length) fail(`Tests frontend que inspeccionan source text: ${sourceReaders.join(', ')}. Prefiere tests de comportamiento o un gate dedicado.`);
for (const name of contractBasenames) {
  if (!frontendFiles.includes(name)) fail(`Contract-test declarado pero ausente: ${name}`);
}

const unitFiles = frontendFiles.filter((name) => !smokeBasenames.has(name) && !contractBasenames.has(name));
const grouped = [...smokeBasenames, ...contractBasenames, ...unitFiles];
if (new Set(grouped).size !== frontendFiles.length || grouped.length !== frontendFiles.length) {
  fail('La partición smoke/unit/contract no cubre exactamente una vez todos los tests frontend');
}

const makefile = read(path.join(root, 'Makefile'));
if (!/npm\s+test/.test(makefile)) fail('Makefile no ejecuta la suite frontend agrupada con npm test');
if (!/^tests:.*\bstatic-preflight\b/m.test(makefile)) fail('make tests debe incluir static-preflight para adelantar gates estructurales antes del push');
if (!/^tests:.*\be2e\b/m.test(makefile)) fail('make tests debe incluir Playwright completo mediante e2e');
if (!/^static-preflight:.*\bsession-continuity-check\b/m.test(makefile)) fail('static-preflight debe incluir session-continuity-check para impedir saltos involuntarios de partida a Home');
if (!/^static-preflight:.*\bdocs-index-check\b/m.test(makefile)) fail('static-preflight debe incluir docs-index-check para impedir Markdown persistente fuera del índice de AGENTS.md');
const prePushHook = read(path.join(root, '.githooks', 'pre-push'));
if (!/\bmake\s+tests\b/.test(prePushHook)) fail('pre-push debe ejecutar make tests');
if (!makefile.includes('--ignore=test_chess_ai.py --ignore=test_core_game.py')) fail('backend integration no autodetecta nuevos tests backend');
if (!/compose-smoke:[\s\S]*scripts\/compose_smoke\.py/.test(makefile)) fail('Makefile no expone el smoke de integración real');
const composeSmoke = read(path.join(root, 'scripts', 'compose_smoke.py'));
if (!composeSmoke.includes('/games') || !composeSmoke.includes('restored_game')) fail('compose smoke real no cubre persistencia/recuperación de partida');
if (!composeSmoke.includes('"PATCH"') || !composeSmoke.includes('"revisions"') || !composeSmoke.includes('exc.code == 409')) {
  fail('compose smoke real no cubre PATCH optimista de perfil + conflicto 409 contra Mongo');
}
if (!/coverage-fe:[\s\S]*test:coverage/.test(makefile)) fail('Makefile no expone coverage frontend real');
if (!/coverage-be:[\s\S]*--cov-branch/.test(makefile)) fail('Makefile no expone branch coverage backend');

const prepareRepoPath = path.join(root, 'scripts', 'prepare_repo.py');
if (fs.existsSync(prepareRepoPath) && read(prepareRepoPath).includes('fix_known_stale_tests.py')) {
  fail('prepare_repo.py no debe reescribir tests para ponerlos verdes; elimina fix_known_stale_tests.py del flujo automático');
}

if (checkCiWiring) {
  const workflowsDir = path.join(root, '.github', 'workflows');
  const workflowFiles = fs.existsSync(workflowsDir)
    ? fs.readdirSync(workflowsDir).filter((name) => /\.ya?ml$/i.test(name)).sort()
    : [];
  if (!workflowFiles.length) fail('No hay workflows de GitHub Actions que auditar');
  const workflowEntries = workflowFiles.map((name) => [name, read(path.join(workflowsDir, name))]);
  const workflowSource = workflowEntries.map(([, source]) => source).join('\n');
  const mainCiPath = path.join(workflowsDir, 'cicd.yml');
  const promotionPath = path.join(workflowsDir, 'production-promote.yml');
  const stagingAiPath = path.join(workflowsDir, 'staging-ai-worker.yml');
  const stagingDeployPath = path.join(workflowsDir, 'staging-deploy.yml');
  const stagingPreviewPath = path.join(workflowsDir, 'staging-preview.yml');
  const coverageWorkflowPath = path.join(workflowsDir, 'coverage.yml');
  const browserWorkflowPath = path.join(workflowsDir, 'e2e-full.yml');
  const syntheticWorkflowPath = path.join(workflowsDir, 'synthetic-health.yml');
  const setupBrowserPath = path.join(root, '.github', 'actions', 'setup-browser-e2e', 'action.yml');
  if (!fs.existsSync(mainCiPath)) fail('Falta .github/workflows/cicd.yml');
  if (!fs.existsSync(promotionPath)) fail('Falta .github/workflows/production-promote.yml');
  if (!fs.existsSync(stagingAiPath)) fail('Falta .github/workflows/staging-ai-worker.yml');
  if (!fs.existsSync(stagingDeployPath)) fail('Falta .github/workflows/staging-deploy.yml');
  if (!fs.existsSync(stagingPreviewPath)) fail('Falta .github/workflows/staging-preview.yml');
  if (!fs.existsSync(coverageWorkflowPath)) fail('Coverage informativo debe vivir fuera del CI de cada push');
  if (!fs.existsSync(browserWorkflowPath)) fail('Falta el sweep Browser E2E');
  if (!fs.existsSync(syntheticWorkflowPath)) fail('Falta el canary sintético de producción');
  if (!fs.existsSync(setupBrowserPath)) fail('Falta la acción común setup-browser-e2e');
  const mainCiSource = read(mainCiPath);
  const promotionSource = read(promotionPath);
  const stagingAiSource = read(stagingAiPath);
  const stagingDeploySource = read(stagingDeployPath);
  const stagingPreviewSource = read(stagingPreviewPath);
  const coverageWorkflowSource = read(coverageWorkflowPath);
  const browserWorkflowSource = read(browserWorkflowPath);
  const syntheticWorkflowSource = read(syntheticWorkflowPath);
  const setupBrowserSource = read(setupBrowserPath);

  for (const obsolete of [
    'terraform-cloudflare.yml',
    'static.yml',
    'matthias-visual.yml',
    'oci-arm64-readiness.yml',
    'oci-terraform-readiness.yml',
    'pvp-go.yml',
  ]) {
    if (fs.existsSync(path.join(workflowsDir, obsolete))) fail(`Workflow obsoleto/duplicado resucitado: ${obsolete}`);
  }

  const directRegistryInstalls = workflowEntries.filter(([, source]) => /(^|\n)\s*(?:run:\s*)?(?:npm\s+ci\b|make\s+frontend-install\b)/m.test(source));
  if (directRegistryInstalls.length) {
    fail(`Workflows con instalación Node directa en vez de cache exacta: ${directRegistryInstalls.map(([name]) => name).join(', ')}`);
  }
  const runIdCacheKeys = workflowEntries.filter(([, source]) => /key:[^\n]*github\.run_id/.test(source));
  if (runIdCacheKeys.length) fail(`Cache keys efímeras por run_id: ${runIdCacheKeys.map(([name]) => name).join(', ')}`);

  const criticalPinnedRunnerFiles = [
    'cicd.yml',
    'e2e-full.yml',
    'coverage.yml',
    'staging-deploy.yml',
    'staging-ai-worker.yml',
    'staging-preview.yml',
    'production-promote.yml',
  ];
  for (const name of criticalPinnedRunnerFiles) {
    const source = read(path.join(workflowsDir, name));
    if (source.includes('ubuntu-latest')) fail(`${name} usa ubuntu-latest en una ruta crítica; fija ubuntu-24.04`);
  }

  for (const [label, source, required] of [
    ['CI principal', mainCiSource, './.github/actions/cache-node-modules'],
    ['CI principal backend', mainCiSource, './.github/actions/cache-python-venv'],
    ['CI browser', mainCiSource, './.github/actions/setup-browser-e2e'],
    ['Coverage frontend', coverageWorkflowSource, './.github/actions/cache-node-modules'],
    ['Coverage backend', coverageWorkflowSource, './.github/actions/cache-python-venv'],
    ['Browser E2E', browserWorkflowSource, './.github/actions/setup-browser-e2e'],
    ['Staging deploy', stagingDeploySource, './.github/actions/build-staging-frontend'],
    ['Staging deploy Wrangler', stagingDeploySource, './.github/actions/setup-wrangler'],
    ['Staging preview', stagingPreviewSource, './.github/actions/cache-node-modules'],
    ['Staging preview Wrangler', stagingPreviewSource, './.github/actions/setup-wrangler'],
    ['Production frontend', promotionSource, './.github/actions/cache-node-modules'],
    ['Production Wrangler', promotionSource, './.github/actions/setup-wrangler'],
  ]) {
    if (!source.includes(required)) fail(`${label} debe usar ${required}`);
  }

  if (!syntheticWorkflowSource.includes("- cron: '7,22,37,52 * * * *'")) fail('El synthetic de producción debe mantener una cadencia nominal de 15 minutos');
  if (!syntheticWorkflowSource.includes("CHESS_SYNTHETIC_GAMEPLAY: '1'")) fail('El synthetic de producción debe seguir ejercitando gameplay autenticado');
  if (!setupBrowserSource.includes('playwright-${{ inputs.browser-scope }}-')) fail('Playwright debe separar la cache por browser-scope');
  if (!setupBrowserSource.includes('chromium firefox webkit')) fail('setup-browser-e2e debe conservar instalación multi-browser');
  if (!mainCiSource.includes('trivy-${{ runner.os }}-${{ runner.arch }}-v0.74.0-${{ steps.trivy_epoch.outputs.day }}')) fail('Trivy CI debe usar cache diaria/versionada, no una cache por run');
  if (!mainCiSource.includes('docker/setup-buildx-action@v4')) fail('Security images debe preparar Buildx para reutilizar capas GHA');

  if (mainCiSource.includes('workflow_run:')) fail('CI principal no debe usar workflow_run; sólo valida calidad');
  for (const forbidden of ['Cloudflare Worker · Terraform', 'actions/deploy-pages@', 'RENDER_API_KEY', '  terraform:\n', '  pages:\n']) {
    if (mainCiSource.includes(forbidden)) fail(`CI principal no debe desplegar producción: ${forbidden}`);
  }
  for (const required of [
    '  preflight:\n',
    'name: Preflight · contracts',
    '  frontend:\n',
    'name: Tests · Frontend',
    '  backend_python:\n',
    'name: Backend · Python',
    '  backend_go:\n',
    'name: Backend · Go',
    '  backend:\n',
    'name: Tests · Backend',
    'run_go:',
    'run_go_parity:',
    '  security:\n',
    'name: Security · Trivy + Docker',
    '  e2e_build:\n',
    'name: Build browser artifact once',
    '  e2e_specialized:\n',
    '  e2e:\n',
    'name: Tests · Playwright',
    'browser_has_cases:',
  ]) {
    if (!mainCiSource.includes(required)) fail(`CI quality-only incompleto: falta ${JSON.stringify(required)}`);
  }

  const jobBlock = (jobName) => {
    const start = mainCiSource.indexOf(`\n  ${jobName}:\n`);
    if (start < 0) fail(`Falta job ${jobName}`);
    const tail = mainCiSource.slice(start + 1);
    const nextJobOffset = tail.slice(tail.indexOf('\n') + 1).search(/^  [A-Za-z0-9_-]+:\n/m);
    return nextJobOffset >= 0
      ? tail.slice(0, tail.indexOf('\n') + 1 + nextJobOffset)
      : tail;
  };

  for (const qualityJob of ['frontend', 'backend_python', 'backend_go', 'security', 'e2e_build']) {
    const block = jobBlock(qualityJob);
    if (!block.includes('\n    needs: preflight\n')) fail(`${qualityJob} debe depender del preflight y poder correr en paralelo`);
  }

  const backendGoBlock = jobBlock('backend_go');
  // Toolchain switches must be disabled at job scope, not in one
  // shell step (step exports do not persist into source/binary CVE scans).
  const goJobHeader = backendGoBlock.split('\n    steps:\n')[0];
  if (!/\n    env:\n      GOTOOLCHAIN: local\n/.test(goJobHeader)) {
    fail('Backend Go: GOTOOLCHAIN=local debe estar en env del job completo');
  }

  const backendAggregateBlock = jobBlock('backend');
  for (const marker of [
    'actions/setup-go@v6',
    "PVP_MONGO_TEST_REQUIRED: '1'",
    'go test -race -short ./...',
    "if: needs.preflight.outputs.run_go_parity == 'true'",
    'bash scripts/go_python_parity_check.sh',
    'go vet ./...',
    'GOARCH: arm64',
  ]) {
    if (!backendGoBlock.includes(marker)) fail(`Backend Go requerido incompleto: falta ${JSON.stringify(marker)}`);
  }
  // Go stdlib fixes ship with the compiler, not with go.mod dependency upgrades.
  // Keep the CI binary tests and the deployed Linux Docker binary on one patched toolchain.
  const goDockerSource = read(path.join(root, 'backend-go', 'Dockerfile'));
  const goBuilder = goDockerSource.match(/^FROM\s+golang:(\d+\.\d+\.\d+)-alpine\d+\.\d+\s+AS\s+build$/m);
  if (!goBuilder) fail('Go Docker builder debe fijar versión patch completa y Alpine, no un tag flotante');
  const goCiPins = [...backendGoBlock.matchAll(/^\s*go-version:\s*['"]?(\d+\.\d+\.\d+)['"]?\s*$/gm)];
  if (goCiPins.length !== 1 || /go-version-file:/.test(backendGoBlock)) fail('CI Go debe fijar una única versión patch explícita');
  if (goCiPins[0][1] !== goBuilder[1]) fail('Go CI y Docker builder deben compartir versión patch exacta');
  const goVersion = goBuilder[1].split('.').map(Number);
  const goSecurityFloor = [1, 27, 3];
  const belowFloor = goVersion.findIndex((part, i) => part !== goSecurityFloor[i]);
  if (belowFloor >= 0 && goVersion[belowFloor] < goSecurityFloor[belowFloor]) {
    fail('Go builder por debajo del mínimo de seguridad 1.27.3');
  }
  if (goBuilder[1].split('.').length !== 3) fail('Go builder debe fijar major.minor.patch');


  // Guard the *release builder* against auto-switching toolchains or
  // consuming mutated extracted modules after the checksum-checked download.
  const goBuilderStage = goDockerSource.split('\nFROM alpine:')[0];
  const localEnvAt = goBuilderStage.indexOf('\nENV GOTOOLCHAIN=local\n');
  const moduleCopyAt = goBuilderStage.indexOf('COPY go.mod go.sum ./');
  const moduleVerifyAt = goBuilderStage.indexOf('RUN go mod download && go mod verify');
  const goSourceAt = goBuilderStage.indexOf('COPY cmd ./cmd');
  const goCompileAt = goBuilderStage.indexOf('go build -trimpath');
  if (!(localEnvAt > 0 && localEnvAt < moduleCopyAt &&
    moduleCopyAt < moduleVerifyAt && moduleVerifyAt < goSourceAt &&
    goSourceAt < goCompileAt)) {
    fail('Go Docker debe usar GOTOOLCHAIN=local y verificar la caché de módulos antes de compilar');
  }
  if (/\|\|\s*(?:true|:)(?:\s|$)/.test(goBuilderStage)) {
    fail('Go Docker no puede ignorar errores al verificar dependencias');
  }
  // Attest the *Docker-built* executable too; a green runner build alone
  // cannot prove which toolchain/arch went into the published image.
  const expectedBuilder = goDockerSource.match(/^ARG EXPECTED_GO_VERSION=(\d+\.\d+\.\d+)$/m);
  if (!expectedBuilder || expectedBuilder[1] !== goBuilder[1]) {
    fail('El compilador real del Docker builder debe coincidir con el tag Go parcheado');
  }
  for (const required of [
    'ARG TARGETARCH',
    'test "$(GOTOOLCHAIN=local go env GOVERSION)" = "go${EXPECTED_GO_VERSION}"',
    'test "$(go version /out/api-edge)" = "/out/api-edge: go${EXPECTED_GO_VERSION}"',
    'go version -m /out/api-edge',
    "grep -Fqx \"$(printf '\\tbuild\\tGOOS=linux')\"",
    "grep -Fqx \"$(printf '\\tbuild\\tGOARCH=%s' \"$TARGETARCH\")\"",
  ]) {
    if (!goDockerSource.includes(required)) fail(`Sin prueba del binario Go final en Docker: ${required}`);
  }
  // Reject legacy OpenPGP in the independently compiled, distributed image.
  // The runner-only import graph check cannot attest this Docker build.
  const dockerOpenPgpGuard = goDockerSource.indexOf('GO-2026-5932: the legacy OpenPGP packages');
  const dockerGoBuild = goDockerSource.indexOf("RUN CGO_ENABLED=0 GOOS=linux go build");
  if (dockerOpenPgpGuard < 0 || dockerGoBuild <= dockerOpenPgpGuard) {
    fail('Docker debe excluir OpenPGP antes de compilar el binario publicado');
  }
  for (const required of [
    'RUN set -eu;',
    'CGO_ENABLED=0 GOTOOLCHAIN=local GOOS=linux GOARCH="$TARGETARCH" go list -deps ./cmd/pvp-edge',
    "grep -Eq '^golang[.]org/x/crypto/openpgp(/|$)'",
    'GO-2026-5932: forbidden OpenPGP import in linux/$TARGETARCH',
    'exit 1;',
  ]) {
    if (!goDockerSource.includes(required)) fail(`Guardia OpenPGP Docker insuficiente: ${required}`);
  }
  if (/\|\|\s*(?:true|:)(?:\s|$)/.test(goDockerSource)) {
    fail('Docker OpenPGP no puede silenciar errores');
  }
  // Check real ARM64 and AMD64 binaries with an external fail-closed script to
  // preserve the bounded workflow size ratchet.
  const binaryBuildStart = backendGoBlock.indexOf('\n      - name: Build Linux ARM64\n');
  if (binaryBuildStart < 0) fail('Backend Go debe compilar el ARM64 real');
  const binaryBuildStep = backendGoBlock.slice(binaryBuildStart);
  if (!binaryBuildStep.includes('run: bash ../scripts/go_binary_build_verify.sh')) {
    fail('Backend Go debe verificar versión y plataforma del binario generado');
  }
  const binaryScript = read(path.join(root, 'scripts', 'go_binary_build_verify.sh'));
  for (const required of [
    'set -euo pipefail',
    'export GOTOOLCHAIN=local',
    'go_at_least_patched "$selected_go"',
    'patch >= 4',
    'go1.27.4 go1.27.5 go1.27.10 go1.28.0',
    'go1.27.3 go1.26.10 go1.26.999',
    'GOOS=linux GOARCH=arm64 go build -trimpath -o /tmp/pvp-edge ./cmd/pvp-edge',
    'go version /tmp/pvp-edge',
    '[[ "$actual" == "/tmp/pvp-edge: $selected_go" ]]',
    'go version -m /tmp/pvp-edge',
    "grep -Fqx $'\\tbuild\\tGOOS=linux'",
    "grep -Fqx $'\\tbuild\\tGOARCH=arm64'",
    'scanner="$(go env GOPATH)/bin/govulncheck"',
    '[[ -x "$scanner" ]]',
    'contains_unsafe_openpgp()',
    "grep -Eq '^golang[.]org/x/crypto/openpgp(/|$)'",
    'for arch in amd64 arm64; do',
    'CGO_ENABLED=0 GOOS=linux GOARCH="$arch" go list -deps ./cmd/pvp-edge',
    'GO-2026-5932 unsafe legacy OpenPGP import',
    '"$scanner" -mode=binary /tmp/pvp-edge',
    'CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -o /tmp/pvp-edge-amd64 ./cmd/pvp-edge',
    'actual_amd64="$(go version /tmp/pvp-edge-amd64)"',
    '[[ "$actual_amd64" == "/tmp/pvp-edge-amd64: $selected_go" ]]',
    'metadata_amd64="$(go version -m /tmp/pvp-edge-amd64)"',
    "grep -Fqx $'\\tbuild\\tGOARCH=amd64'",
    '"$scanner" -mode=binary /tmp/pvp-edge-amd64',
  ]) {
    if (!binaryScript.includes(required)) fail(`Sin evidencia binaria Go dual-arch: ${required}`);
  }
  // Run the actual shell patch-floor assertions in CI preflight.
  execFileSync('bash', [path.join(root, 'scripts', 'go_binary_build_verify.sh'), '--self-test'], { stdio: 'pipe' });
  if (/\|\|\s*(?:true|:)/m.test(binaryScript) || /continue-on-error:/m.test(binaryBuildStep)) {
    fail('Comprobación binaria Go no puede suprimir errores');
  }

  // The mandatory Go lane must keep the official, pinned, fail-closed scan.
  // A static preflight catches accidental removal before expensive Go CI runs.
  const goScanStart = backendGoBlock.indexOf('\n      - name: Reachable Go CVE scan\n');
  if (goScanStart < 0) fail('Backend Go debe conservar el escáner obligatorio de vulnerabilidades alcanzables');
  const goScanEnd = backendGoBlock.indexOf('\n      - name:', goScanStart + 1);
  const goScanBlock = backendGoBlock.slice(goScanStart, goScanEnd < 0 ? undefined : goScanEnd);
  if (!/^\s*run: bash \.\.\/scripts\/go_vulncheck_crossarch\.sh\s*$/m.test(goScanBlock)) {
    fail('Backend Go debe ejecutar el escáner multiarquitectura obligatorio');
  }
  const scanScript = read(path.join(root, 'scripts', 'go_vulncheck_crossarch.sh'));
  const scanCommands = scanScript.split(/\r?\n/).map((line) => line.trim())
    .filter((line) => line && !line.startsWith('#'));
  const expectedScanCommands = [
    'set -euo pipefail',
    'go mod tidy -diff',
    'go install golang.org/x/vuln/cmd/govulncheck@v1.9.0',
    'scanner="$(go env GOPATH)/bin/govulncheck"',
    '"$scanner" ./...',
    'GOOS=linux GOARCH=arm64 "$scanner" ./...',
  ];
  if (JSON.stringify(scanCommands) !== JSON.stringify(expectedScanCommands)) {
    fail('Escáner Go debe conservar AMD64 + ARM64, versión fija y errores bloqueantes');
  }
  if (/continue-on-error:|^\s*if:|\|\|\s*true|\|\|\s*:/m.test(goScanBlock)) {
    fail('El escaneo Go debe bloquear CI sin condiciones ni supresiones');
  }
  // The October 2026 HTTP/2 CVEs were reachable at x/net v0.59.0.
  // Permit removing the module, or upgrading it; forbid a vulnerable downgrade.
  const goModSource = read(path.join(root, 'backend-go', 'go.mod'));
  const xNetMatch = goModSource.match(/^[ \t]*golang\.org\/x\/net[ \t]+v(\d+)\.(\d+)\.(\d+)(?:[ \t]+\/\/[^\n]*)?$/m);
  if (goModSource.includes('golang.org/x/net') && !xNetMatch) fail('x/net requiere versión semver explícita en go.mod');
  if (/^[ \t]*replace[ \t]+(?:\([ \t]*)?golang\.org\/x\/net\b/m.test(goModSource)
    || /^[ \t]*golang\.org\/x\/net(?:[ \t]+v\d+\.\d+\.\d+)?[ \t]+=>/m.test(goModSource)) {
    fail('go.mod no debe sustituir golang.org/x/net y eludir el mínimo seguro');
  }
  if (xNetMatch) {
    const version = xNetMatch.slice(1).map(Number);
    const floor = [0, 60, 0];
    const i = version.findIndex((part, index) => part !== floor[index]);
    if (i >= 0 && version[i] < floor[i]) fail('golang.org/x/net por debajo del mínimo seguro v0.60.0');
    const selected = 'golang.org/x/net v' + version.join('.');
    const goSum = read(path.join(root, 'backend-go', 'go.sum'));
    if (!goSum.includes(selected + ' h1:') || !goSum.includes(selected + '/go.mod h1:')) {
      fail('Faltan checksums de la versión segura x/net en go.sum');
    }
  }


  // MongoDB driver v2.9.0/v2.9.1 reintroduced CVE-2026-81521 and retained
  // CVE-2026-107325. A source-reachability scan alone does not enforce the floor.
  const mongoDriverMatch = goModSource.match(/^[ \t]*go\.mongodb\.org\/mongo-driver\/v2[ \t]+v2\.(\d+)\.(\d+)(?:[ \t]+\/\/[^\n]*)?$/m);
  if (!mongoDriverMatch) fail('MongoDB Go driver debe fijar una versión v2 explícita');
  const mongoMinor = Number(mongoDriverMatch[1]);
  const mongoPatch = Number(mongoDriverMatch[2]);
  if (mongoMinor < 9 || (mongoMinor === 9 && mongoPatch < 2)) {
    fail('MongoDB Go driver por debajo del mínimo seguro v2.9.2');
  }
  if (/^[ \t]*replace[ \t]+(?:\([ \t]*)?go\.mongodb\.org\/mongo-driver\/v2\b/m.test(goModSource)
    || /^[ \t]*go\.mongodb\.org\/mongo-driver\/v2(?:[ \t]+v\d+\.\d+\.\d+)?[ \t]+=>/m.test(goModSource)) {
    fail('go.mod no debe sustituir el driver MongoDB para eludir su versión segura');
  }
  const mongoSelected = 'go.mongodb.org/mongo-driver/v2 v2.' + mongoMinor + '.' + mongoPatch;
  const mongoGoSum = read(path.join(root, 'backend-go', 'go.sum'));
  if (!mongoGoSum.includes(mongoSelected + ' h1:') || !mongoGoSum.includes(mongoSelected + '/go.mod h1:')) {
    fail('Faltan checksums de la versión segura MongoDB en go.sum');
  }


  if (!backendAggregateBlock.includes('needs: [preflight, backend_python, backend_go]')) {
    fail('Tests · Backend debe agregar Python + Go bajo el required check estable');
  }
  if (!backendAggregateBlock.includes('if: always()')) {
    fail('Tests · Backend debe observar fallos/skips de Python + Go incluso con dependencias fallidas');
  }
  if (!backendAggregateBlock.includes('GO_RESULT')) fail('Tests · Backend no acredita el resultado de Go');

  const goParityPath = path.join(root, 'scripts', 'go_python_parity_check.sh');
  if (!fs.existsSync(goParityPath)) fail('Falta el entrypoint canónico de paridad Go ↔ Python');
  const goParitySource = read(goParityPath);
  for (const marker of [
    "grep -E '^chess==' backend-python/requirements.txt",
    "grep -E '^pydantic==' backend-python/requirements.txt",
    'python scripts/engine_parity_corpus.py --check',
    'python scripts/games_parity_corpus.py --check',
    'python scripts/games_ops_corpus.py --check',
    "go test -count=1 -run 'MatchesPython'",
  ]) {
    if (!goParitySource.includes(marker)) fail(`Paridad Go ↔ Python incompleta: falta ${JSON.stringify(marker)}`);
  }

  const buildBlock = jobBlock('e2e_build');
  const lanesBlock = jobBlock('e2e_lanes');
  const specializedBlock = jobBlock('e2e_specialized');
  const aggregateBlock = jobBlock('e2e');
  if (!buildBlock.includes('Build frontend once for all required browser gates')) fail('Playwright debe compilar el frontend una sola vez por Quality run');
  if (!buildBlock.includes('quality-browser-frontend-${{ github.sha }}')) fail('El artefacto browser debe quedar ligado al SHA probado');
  for (const [label, block] of [['core', lanesBlock], ['specialized', specializedBlock]]) {
    if (!block.includes('needs: [preflight, e2e_build]')) fail(`Las lanes ${label} deben esperar el único build compartido`);
    if (!block.includes("build-frontend: 'false'")) fail(`Las lanes ${label} no deben recompilar el frontend`);
    if (!block.includes('actions/download-artifact@v8')) fail(`Las lanes ${label} deben consumir el dist compartido`);
  }
  if (!lanesBlock.includes('name: Tests · Playwright · ${{ matrix.lane }}')) fail('Las lanes Playwright deben conservar nombre explícito por lane');
  if (!lanesBlock.includes('fail-fast: false') || !specializedBlock.includes('fail-fast: false')) fail('Las matrices Playwright deben completar diagnóstico aunque falle una lane');
  if (!aggregateBlock.includes('needs: [preflight, e2e_lanes, e2e_specialized]')) fail('Tests · Playwright debe agregar core + especializado antes de acreditar el required check');
  if (!aggregateBlock.includes('if: always()')) fail('El agregador Playwright debe ejecutarse siempre para convertir fallos/skips en un required check determinista');
  if (!aggregateBlock.includes('SPECIALIZED_RESULT')) fail('El required check Playwright debe bloquear si falla una lane especializada');

  if (browserWorkflowSource.includes('pull_request:')) fail('e2e-full.yml no debe duplicar las PR: la matriz especializada requerida vive en cicd.yml');
  if (!browserWorkflowSource.includes('workflow_dispatch:') || !browserWorkflowSource.includes('schedule:')) fail('El sweep multi-browser debe quedar disponible manualmente y por calendario');

  for (const required of [
    'name: Deploy to production',
    'schedule:',
    "- cron: '0 6 * * *'",
    "- cron: '0 7 * * *'",
    'workflow_dispatch:',
    'name: Release train · 08:00 Europe/Madrid',
    'name: Resolve latest immutable staging accreditation',
    'production_release_train.py select',
    'production_release_train.py read',
    'name: Gate · staging accredited SHA',
    'name: Production · Cloudflare Worker',
    'name: Production · backend target',
    '# Production service lanes: backend and Worker start in parallel from the immutable gate.',
    'name: Production · frontend build',
    'production_deploy_target.py resolve',
    'DEPLOY_TARGET: ${{ needs.gate.outputs.deploy_target }}',
    'uses: ./.github/actions/deploy-oci-production-backend',
    'sha: ${{ env.DEPLOY_SHA }}',
    'name: Production · Cloudflare Pages',
    'needs: [gate, cloudflare, backend, pages_build]',
    'VITE_BUILD_SHA: ${{ env.DEPLOY_SHA }}',
    'cloudflare_production_pages.py prepare',
    '--project-name chess-studio-production',
    '--commit-hash "$DEPLOY_SHA"',
    'Verify Pages origin before public cutover',
    'cloudflare_production_pages.py activate',
    'Verify production frontend build identity',
  ]) {
    if (!promotionSource.includes(required)) fail(`Promoción de producción incompleta: falta ${JSON.stringify(required)}`);
  }
  const productionBackendAction = read(path.join(root, '.github/actions/deploy-oci-production-backend/action.yml'));
  for (const required of [
    'oci_production_tunnel.py route-check --target oci',
    'python3 scripts/oci_production_runtime.py bootstrap',
    'python3 scripts/oci_production_runtime.py sync-current',
    'oci_release_deploy.py deploy --target production --repo-ref "$DEPLOY_SHA"',
    'oci_production_tunnel.py activate --sha "$DEPLOY_SHA"',
    'Verify production backend readiness and build identity',
  ]) {
    if (!productionBackendAction.includes(required)) fail('Shared OCI backend action incomplete: ' + required);
  }
  if (promotionSource.includes('actions/deploy-pages@') || promotionSource.includes('actions/configure-pages@')) {
    fail('Promoción no debe conservar el runtime de GitHub Pages tras el cutover a Cloudflare Pages');
  }
  if (!stagingAiSource.includes('UPSTREAM_EVENT: ${{ github.event.workflow_run.event')) fail('Staging AI debe conservar la procedencia del staging deploy');
  if (!stagingAiSource.includes("$TRIGGER_EVENT\" == 'workflow_run' && \"$UPSTREAM_EVENT\" != 'workflow_run'")) fail('Staging AI debe rechazar como acreditación un staging disparado manualmente');
  if (/Coverage (?:frontend|backend) \(informativo\)/.test(mainCiSource)) fail('CI principal no debe repetir suites completas sólo para coverage informativo');
  if (!coverageWorkflowSource.includes('workflow_dispatch:') || !coverageWorkflowSource.includes('schedule:')) fail('Coverage debe quedar disponible manualmente y por calendario');
  const frontendCentralized = /npm\s+(?:run\s+)?test\b/.test(workflowSource)
    || /make\s+(?:tests-fe|tests|quality-gate)\b/.test(workflowSource);
  if (!frontendCentralized) fail('CI no ejecuta la suite frontend agrupada');
  const backendAutodiscovery = /--ignore=test_chess_ai\.py\s+--ignore=test_core_game\.py/.test(workflowSource)
    || /make\s+(?:test-backend|tests-be|tests|quality-gate)\b/.test(workflowSource);
  if (!backendAutodiscovery) fail('CI backend no autodetecta el resto de test_*.py');
  if (!workflowSource.includes('scripts/compose_smoke.py')) fail('CI no ejecuta el smoke de stack real Docker Compose');
  if (!workflowSource.includes('node --test infra/cloudflare/worker/index.test.mjs') && !mainCiSource.includes('make static-preflight') && !mainCiSource.includes('make worker-test')) fail('CI no ejecuta los tests runtime del Worker AI');
  if (!workflowSource.includes('npm run test:coverage')) fail('CI no conserva el paso de coverage frontend');
  if (!coverageWorkflowSource.includes('continue-on-error: true')) fail('Coverage frontend/backend debe seguir siendo informativo');
  if (workflowSource.includes('npm install --no-save') && workflowSource.includes('@vitest/coverage-v8')) fail('CI no debe mutar node_modules con un segundo npm install para coverage');
  if (!workflowSource.includes('--cov-branch')) fail('CI backend no mide branch coverage');
  if (!workflowSource.includes('Coverage frontend (informativo)') || !workflowSource.includes('Coverage backend (informativo)')) fail('CI debe etiquetar coverage como informativo');
  if ((!workflowSource.includes('scripts/bundle_size_report.mjs') && !workflowSource.includes('make bundle-report')) || !makefile.includes('bundle-report:')) fail('CI/Makefile deben conservar el informe informativo de tamaño de bundle');
  for (const browserCriticalPattern of [
    'login → menú',
    'Partida rápida · una partida activa',
    'Torneo · una partida activa',
    'Partida rápida · un 503 al restaurar',
    'Combat Chess · Campaña permite jugar con defaults',
    'Combat Chess · salir al menú conserva campaña',
    'deploy · una release nueva no fuerza reload',
    'Matthias · saluda una vez tras login y no repite el saludo con F5',
    'Home · el avatar residente de Matthias abre Así juegas',
    'Matthias · el briefing persistente aparece antes de una partida rápida',
    'Matthias · banco de personalidad Admin usa sólo datos sintéticos',
    'Escuela de Matthias · el primer movimiento se aprende hands-on y persiste tras F5',
    'Escuela de Matthias · el examen básico bloquea la promoción hasta aprobar',
  ]) {
    if (!workflowSource.includes(browserCriticalPattern) && !makefile.includes(browserCriticalPattern)) fail(`Browser smoke crítico no ejecuta: ${browserCriticalPattern}`);
  }
  const informationalCoverageSteps = (coverageWorkflowSource.match(/continue-on-error:\s*true/g) || []).length;
  if (informationalCoverageSteps < 2) fail('Coverage frontend/backend debe ser no bloqueante con continue-on-error');
}

if (!fs.existsSync(workerRuntimeTest) || workerTests < 6) fail(`Worker AI sin cobertura runtime suficiente: ${workerTests} test(s); mínimo 6`);
const playwrightConfig = read(path.join(e2eDir, 'playwright.config.js'));
if (!playwrightConfig.includes('fullyParallel: true')) fail('Playwright CI debe conservar aislamiento/parallelismo entre tests');
if (/workers:\s*process\.env\.CI\s*\?\s*1\s*:/.test(playwrightConfig)) fail('Playwright CI no debe volver a 1 worker: serializa toda la suite');
if (!playwrightConfig.includes('actionTimeout:')) fail('Playwright debe tener actionTimeout explícito para fallar cerca de la causa y no a los 30 s');
if (!/retries:\s*0/.test(playwrightConfig)) fail('Playwright informativo no debe reintentar: los retries alargan ruido y esconden fallos deterministas');
if (!/video:\s*['\"]off['\"]/.test(playwrightConfig)) fail('Playwright no debe grabar vídeo por test: WebGL software lo hace caro incluso cuando luego se descarta');
if (!playwrightConfig.includes("process.env.PLAYWRIGHT_TRACE === '1'") || !playwrightConfig.includes("trace: traceDiagnostics ? 'retain-on-failure' : 'off'")) fail('Playwright trace debe ser opt-in diagnóstico; no se graba en cada test verde');
if (!playwrightConfig.includes("PLAYWRIGHT_ALL_BROWSERS") || !playwrightConfig.includes("Desktop Firefox") || !playwrightConfig.includes("Desktop Safari")) fail('Playwright informativo debe conservar matriz Chromium/Firefox/WebKit');
const fullE2EWorkflow = read(path.join(root, '.github', 'workflows', 'e2e-full.yml'));
const browserSetupAction = read(path.join(root, '.github', 'actions', 'setup-browser-e2e', 'action.yml'));
if (!fullE2EWorkflow.includes("browser-scope: all") || !browserSetupAction.includes('chromium firefox webkit') || !fullE2EWorkflow.includes("PLAYWRIGHT_ALL_BROWSERS: '1'")) fail('Workflow E2E completo no activa la matriz multi-browser mediante setup-browser-e2e');
if (e2eTests < 11) fail(`Cobertura E2E/DOM demasiado testimonial: ${e2eTests} caso(s); mínimo 11`);
const resilienceBehaviorTests = [
  'backNavigationStack.test.js',
  'useActiveGameSessionPersistence.test.js',
  'useActiveSessionRestore.test.js',
  'useGameReconnect.test.js',
];
for (const name of resilienceBehaviorTests) {
  if (!frontendFiles.includes(name)) fail(`Falta test de resiliencia de comportamiento: ${name}`);
  if (sourceReaders.includes(name)) fail(`${name} debe probar comportamiento, no inspeccionar source text`);
}

const e2eSource = e2eFiles.map((name) => read(path.join(e2eDir, name))).join('\n');
for (const label of ['Así juegas', 'Partida rápida', 'Torneo', 'Combat Chess · Campaña']) {
  const escaped = label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const broadRoleSelector = new RegExp(`getByRole\\(['\"]button['\"],\\s*\\{\\s*name:\\s*\\/[^\\n/]*${escaped}`, 'i');
  if (broadRoleSelector.test(e2eSource)) {
    fail(`E2E usa selector de botón ambiguo para ${label}; usa buttonWithVisibleText(..., ${JSON.stringify(label)}) o exact:true`);
  }
}

if (/buttonWithVisibleText\([^\n]*['"]Torneo['"]\)/.test(e2eSource)) {
  fail('E2E no debe localizar la tarjeta Torneo sólo por texto visible: el chip de estado repite ese texto; usa buttonWithHeading(..., "Torneo")');
}
if (!e2eSource.includes("buttonWithHeading(page, 'Torneo').click()")) {
  fail('El smoke de Torneo debe anclar la tarjeta Home a su heading para evitar colisión con el chip de estado');
}
if (/getByRole\(['"]heading['"],[^\n]*(?:¿Qué te apetece\?|Elige tu próxima partida)/.test(e2eSource)) {
  fail('E2E no debe acoplar la Home a su titular editorial; usa la región estable "Modos principales"');
}
if (!e2eSource.includes("getByRole('region', { name: 'Modos principales', exact: true })")) {
  fail('El smoke responsive de Home debe anclarse a la región estable "Modos principales"');
}

for (const required of [
  'permite jugar con defaults en un clic y deja el despliegue manual opcional',
  'hover abre ficha y doble clic mueve Tablero ↔ Banquillo',
  'una batalla activa sobrevive a reload y no vuelve a Setup',
  'clic simple fija la ficha sin mover la unidad',
  'la batalla usa el rail derecho como Registro de batalla',
  'salir al menú conserva campaña y batalla activas',
  'un 503 al restaurar conserva la ruta y permite reintentar sin caer a Home',
  'las piezas interactivas reciben pointer events reales en Mesa de Guerra',
  'focus de teclado sobre una reserva abre la ficha rápida sin ratón',
  'Escape cierra primero la ficha fijada sin abandonar Preparar despliegue',
]) {
  if (!e2eSource.includes(required)) fail(`Falta regresión E2E crítica de Combat: ${required}`);
}

const frontendPackage = JSON.parse(read(path.join(root, 'frontend', 'package.json')));
const hasV8CoverageProvider = Boolean(frontendPackage.devDependencies?.['@vitest/coverage-v8']);
if (!hasV8CoverageProvider) {
  console.warn('WARN: frontend coverage V8 está configurado pero @vitest/coverage-v8 no está declarado; coverage se omite de forma informativa.');
  const coverageWorkflowSource = read(path.join(root, '.github', 'workflows', 'coverage.yml'));
  if (!coverageWorkflowSource.includes('[ ! -d node_modules/@vitest/coverage-v8 ]')) {
    fail('Coverage workflow debe omitir limpiamente V8 mientras @vitest/coverage-v8 no esté declarado');
  }
}
const viteConfig = read(path.join(root, 'frontend', 'vite.config.js'));
if (/thresholds\s*:/.test(viteConfig)) fail('Coverage frontend debe ser informativo: no declares thresholds bloqueantes en Vitest');
const backendCoverageConfig = read(path.join(backendDir, '.coveragerc'));
if (!backendCoverageConfig.includes('branch = True')) fail('Backend coverage debe medir branches');
if (/fail_under\s*=\s*[1-9]/.test(backendCoverageConfig)) fail('Coverage backend debe ser informativo: fail_under no puede bloquear');

const groupDefinitions = (files) => files.reduce((sum, name) => sum + (read(path.join(frontendSrc, name)).match(/\b(?:it|test)\s*\(/g)?.length || 0), 0);
const smokeDefinitions = groupDefinitions([...smokeBasenames]);
const unitDefinitions = groupDefinitions(unitFiles);
const contractDefinitions = groupDefinitions([...contractBasenames]);
const staticAssertions = sourceReaders.reduce((sum, name) => sum + (read(path.join(frontendSrc, name)).match(/\bexpect\s*\(/g)?.length || 0), 0);

console.log(`test-suite-audit OK · frontend ${frontendTests} definiciones/${frontendFiles.length} files · backend ${backendTests} definiciones/${backendFiles.length} · e2e ${e2eTests}/${e2eFiles.length} · worker ${workerTests}/1`);
console.log(`frontend groups (disjuntos): smoke ${smokeBasenames.size}/${smokeDefinitions} · unit ${unitFiles.length}/${unitDefinitions} · contract ${contractBasenames.size}/${contractDefinitions}`);
console.log(`parameterized frontend: ${frontendParameterized} definición(es) · contract-tests estáticos: ${sourceReaders.length} (${staticAssertions} assertions) · ci-wiring: ${checkCiWiring ? 'sí' : 'omitido'}`);
