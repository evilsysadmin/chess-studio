# AGENTS.md — Chess Studio

Este archivo es el **contexto básico y el índice operativo** del repositorio. No debe volver a crecer hasta convertirse en un manual monolítico.

Las reglas detalladas viven en los `.md` especializados enlazados aquí. Antes de tocar un área, lee su contrato correspondiente. Si se crea un nuevo documento persistente que condiciona cómo trabajar en el repo, añádelo también a este índice.

## Cuenta GitHub para ShadowOps

- **Obligatorio:** al operar sobre repositorios `evilsysadmin/*`, usar explícitamente la cuenta/conexión de GitHub **ShadowOps** (perfil `evilsysadmin`) para lecturas, escrituras, PR, checks, merges y workflows. Si la herramienta ofrece `link_id`, seleccionar el **identificador vigente** asociado a `link_name: ShadowOps` en el esquema de esa sesión; nunca omitirlo cuando existan varias cuentas.
- **Nullforge** (perfil `nullforgeops`) es una conexión independiente: no utilizarla para ShadowOps ni como alternativa automática. Si ShadowOps falla o no está disponible, detener la operación, diagnosticar la selección de cuenta y comunicar el bloqueo; no dar por desconectada la cuenta sin haber probado su `link_id` explícito.
- Verificar propietario y repositorio antes de operar; no almacenar `link_id`, tokens, claves o credenciales en Git: los identificadores de conexión pueden cambiar al reconectar.

## Contexto básico

- Football **pertenece exclusivamente** a `evilsysadmin/football-of-matthias`; aquí sólo queda el portal externo y la exportación legacy. No reintroducir partido, mánager, arte, runtime o publicador. Ver [`migración Football`](docs/operations/football-migration.md).

- Chronicles of Matthias y Tactics **pertenecen exclusivamente** a `evilsysadmin/chronicles-of-matthias`; aquí solo queda el enlace externo desde Lab. No desarrollar ni reintroducir mapas, arte, runtime, E2E ni workflows del juego en Chess Studio.
- Los backends Go/Python y datos legados de Chronicles aún pendientes de retirar se tratan **solo como migración controlada** en [#5632](https://github.com/evilsysadmin/chess-studio/issues/5632). Mantener `chronicles_runs` cubierto por borrado de cuenta hasta acreditar su salida.
- **Pawn Action** (antes Pawn Slug) se está extrayendo a `evilsysadmin/pawn-action`: todo nuevo gameplay, arte, herramientas y CI propios van al repo nuevo. Las copias Godot/host/publisher de Chess Studio permanecen sólo como rollback hasta acreditar el nuevo Web release y hacer el cutover controlado. 2D puro, sin Blender y escala corporal canónica compartida. Ver [`migración Pawn Action`](docs/operations/pawn-action-migration.md).
- Home 3D y War Room v2 usan la pipeline Blender.
- La War Room **v3 es la variante por defecto** cuando las variantes están habilitadas; una elección explícita del jugador se conserva por dispositivo y siempre manda sobre el default. v1 clásica sigue siendo el baseline de rollback y v1/v2/v3/v4 continúan seleccionables en el menú «…». Deshabilitar variantes debe seguir devolviendo de forma segura a v1.
- Para assets grandes de runtime, preferir R2/CDN y mantener Git centrado en código, manifests y contratos.
- Trabajar incrementalmente, con cambios pequeños, reversibles y verificables. No dar por buena una iteración visual sólo porque el build o CI estén verdes.
- Cuando haya artefactos PNG de una pipeline visual, revisarlos y compararlos con el último baseline validado antes de integrar.
- **Regla obligatoria de visibilidad en chat para toda PR visual:** mostrar al usuario las capturas/renders **reales y embebidos directamente en el mismo chat donde se itera la PR**, con PR/SHA y viewport/estado. No basta un enlace a GitHub, un nombre de artifact, una descripción o un mockup. Mostrar un antes/después cuando exista baseline comparable. Si no se pueden obtener o mostrar las imágenes, decirlo explícitamente y conservar la PR en Draft, sin aprobarla ni armar automerge. Procedimiento: [`docs/operations/visual-evidence.md`](docs/operations/visual-evidence.md).
- En Chess Football, el tamaño proyectado de ambos equipos/porteros, la luminosidad entre orientaciones, el apoyo de botas/sombras y los atlas canónicos son **contratos de producto**; ver [`docs/operations/chess-football-product.md`](docs/operations/chess-football-product.md).

## Flujo global de PR

El contrato de entrega está en [`docs/auto-merge-delivery.md`](docs/auto-merge-delivery.md). Resumen obligatorio:

- Toda PR nueva empieza en **Draft**.
- No pasar a **Ready for review** mientras haya required checks pendientes, cancelados o rojos.
- Corregir CI en la misma PR; no abrir otra para esquivar fallos.
- Mientras CI corre, avanzar trabajo útil en otra PR relacionada en vez de esperar.
- Máximo **5 PRs por chat** en rotación simultánea.
- PR **no visual** y sin inspección humana de PNG/capturas/renders: armar native automerge **al crearla**. La PR sigue empezando en Draft y branch protection + required checks siguen mandando; si GitHub no permite armarlo aún por estar Draft, reintentarlo automáticamente en cuanto pase a Ready.
- PR visual, o cualquier PR cuya aceptación dependa de revisar PNG/capturas/renders: **no** armar automerge al crearla. Mantenerla Draft hasta revisar y aceptar la evidencia visual; entonces pasar a Ready y habilitar native automerge.
- Cuando todos los required checks estén verdes, pasar la PR a Ready for review; en PR no visual verificar que el automerge ya quedó armado, y en PR visual habilitarlo sólo después de la revisión visual obligatoria.
- **Excepción Football**: para toda PR que afecte al runtime, assets, herramientas o CI de Football, no activar automerge ni pasar a Ready hasta obtener el gate `Football · required visual gate` verde en el SHA exacto y revisar sus PNG. Es una regla de equipo/repositorio: no equivale a branch protection automática. Ver [`docs/ci/football-required-merge-gate.md`](docs/ci/football-required-merge-gate.md).
- Tras merge, comprobar los workflows posteriores relevantes (main admission, staging/deploy, smoke checks) antes de cerrar la iteración.
- Mantener las llamadas a GitHub pequeñas y dirigidas: metadata, checks, SHA, commit/PR. Evitar diffs enormes, lecturas repetidas y blobs pesados cuando el trabajo pueda hacerse sobre artefactos locales/cacheados.
- Si el conector GitHub/git no aparece inicialmente, **redescubrirlo antes de declarar el repositorio inaccesible**. No sustituir de entrada el flujo normal por fetches web, clones repetidos o llamadas grandes.
- Si GitHub/conector empieza a colgarse, degradarse o encadenar llamadas lentas, **dejar de insistir con lecturas remotas**: trabajar sobre el checkout y artefactos ya disponibles localmente, conservar lo ya leído y volver a GitHub sólo para las escrituras, metadata/checks y commit/PR mínimos imprescindibles.
- En ese modo degradado, evitar relecturas de archivos grandes, búsquedas amplias y sondeos repetitivos; si falta una pieza concreta, hacer una única lectura pequeña y dirigida. Si no hay checkout local utilizable, no simularlo: limitarse a la llamada remota mínima necesaria.

- Para experimentos de actores 3D de Chesscom, mantener separados modelo técnico OSS y Sven aprobado; ver [OSS Character Forge V52](docs/experiments/chesscom-oss-character-forge-v52.md).

## Enrutado por tarea

| Tarea | Documentos que hay que leer |
| --- | --- |
| Producto Chess Football / QA visual / futuro modo mánager | [`docs/operations/chess-football-product.md`](docs/operations/chess-football-product.md), [`docs/ci/football-required-merge-gate.md`](docs/ci/football-required-merge-gate.md) |
| Sprites, frames, atlases o animaciones de Pawn Slug/Godot/Chess Football | [`docs/pawnslug-sprites.md`](docs/pawnslug-sprites.md), [`skills/godot-spritesheets/SKILL.md`](skills/godot-spritesheets/SKILL.md), [`scripts/art/README.md`](scripts/art/README.md), [`frontend/src/assets/pawnSlug/README.md`](frontend/src/assets/pawnSlug/README.md) |
| Pawn Slug runtime, Web export, Playwright smoke o input real | [`skills/pawn-slug-runtime-smoke/SKILL.md`](skills/pawn-slug-runtime-smoke/SKILL.md) |
| Música / radio de sesión / Pawn Slug OST / composición y mezcla | [`docs/music.md`](docs/music.md), [`skills/pawn-slug-synthwave/SKILL.md`](skills/pawn-slug-synthwave/SKILL.md) |
| Publicación/migración de assets a R2 | [`docs/r2-asset-publisher.md`](docs/r2-asset-publisher.md), [`docs/r2-assets.md`](docs/r2-assets.md), [`docs/visual-assets-r2-flow.md`](docs/visual-assets-r2-flow.md) |
| War Room visual / Blender / v2 | [`docs/operations/war-room-blender-pipeline.md`](docs/operations/war-room-blender-pipeline.md), [`docs/operations/war-room-parity.md`](docs/operations/war-room-parity.md), [`docs/operations/war-room-visual-freeze.md`](docs/operations/war-room-visual-freeze.md), [`skills/local-gpu-rendering/SKILL.md`](skills/local-gpu-rendering/SKILL.md) |
| Home / Castillo / Blender | [`skills/home-blender/SKILL.md`](skills/home-blender/SKILL.md), [`docs/VISUAL_LANGUAGE.md`](docs/VISUAL_LANGUAGE.md), [`docs/home-castle-life-minimal.md`](docs/home-castle-life-minimal.md), [`docs/visual-assets-r2-flow.md`](docs/visual-assets-r2-flow.md), [`docs/operations/home-3d-performance.md`](docs/operations/home-3d-performance.md), [`skills/local-gpu-rendering/SKILL.md`](skills/local-gpu-rendering/SKILL.md) |
| Chronicles / Tactics · migración y privacidad legacy (no desarrollo de juego) | [`issue #5632`](https://github.com/evilsysadmin/chess-studio/issues/5632), [`archivo y restore drill`](docs/operations/chronicles-legacy-archive.md); proteger purga de `chronicles_runs` y recuperación opt-in hasta verificar migración |
| Matthias / comentarios / espectadores / memoria narrativa | [`docs/operations/matthias-runtime.md`](docs/operations/matthias-runtime.md) |
| Combat Chess / veteranos / despliegue / intel | [`docs/operations/combat-chess.md`](docs/operations/combat-chess.md), [`docs/experiments/combat-tactical-deployment.md`](docs/experiments/combat-tactical-deployment.md), [`frontend/src/AGENTS.md`](frontend/src/AGENTS.md) |
| Puzzles / Así juegas / autopsia / entrenamiento personal | [`docs/operations/training-quality.md`](docs/operations/training-quality.md), [`docs/experiments/cinematic-game-autopsy.md`](docs/experiments/cinematic-game-autopsy.md), [`frontend/src/AGENTS.md`](frontend/src/AGENTS.md) |
| Matthias / memoria episódica / apariciones de sesión | [`docs/experiments/matthias-episodic-memory.md`](docs/experiments/matthias-episodic-memory.md), [`frontend/src/AGENTS.md`](frontend/src/AGENTS.md) |
| Tutoriales de mecánicas/modos no estándar | [`docs/operations/tutorials.md`](docs/operations/tutorials.md) |
| Recuperación/persistencia de partida | [`docs/operations/game-state-recovery.md`](docs/operations/game-state-recovery.md) |
| Resiliencia / modos degradados / fallbacks | [`docs/operations/resilience-degraded-mode.md`](docs/operations/resilience-degraded-mode.md) |
| Rendimiento runtime / GPU / degradación adaptativa | [`docs/operations/runtime-performance.md`](docs/operations/runtime-performance.md), [`skills/local-gpu-rendering/SKILL.md`](skills/local-gpu-rendering/SKILL.md) |
| Evidencia visual / regresión / artifacts | [`docs/operations/visual-evidence.md`](docs/operations/visual-evidence.md) |
| Prototipo Sven 2.5D / sprite A/B de CHESSCOM | [`docs/experiments/chesscom-sven-2p5d-v33.md`](docs/experiments/chesscom-sven-2p5d-v33.md) |
| CHESSCOM Sven · preparación para master 3D de fuente propia V44 | [`docs/experiments/chesscom-sven-3d-source-v44.md`](docs/experiments/chesscom-sven-3d-source-v44.md) |
| CHESSCOM Dust Veil · referencia original Sven/Dieter/Matthias | [`docs/experiments/chesscom-golden-art-v41.json`](docs/experiments/chesscom-golden-art-v41.json), [`docs/experiments/chesscom-sven-2p5d-v33.md`](docs/experiments/chesscom-sven-2p5d-v33.md) |
| Espectador / CPU-vs-CPU | [`docs/operations/spectator.md`](docs/operations/spectator.md), [`frontend/src/AGENTS.md`](frontend/src/AGENTS.md) |
| OCI / staging / secretos / runtime | [`skills/oci-release-observability/SKILL.md`](skills/oci-release-observability/SKILL.md), [`docs/operations/oci-staging-host-lock.md`](docs/operations/oci-staging-host-lock.md), [`docs/operations/oci-backend-migration.md`](docs/operations/oci-backend-migration.md), [`docs/operations/oci-secret-lifecycle.md`](docs/operations/oci-secret-lifecycle.md), READMEs bajo `infra/oci/` |
| Grafana / observabilidad | [`skills/oci-release-observability/SKILL.md`](skills/oci-release-observability/SKILL.md), [`infra/grafana/README.md`](infra/grafana/README.md), [`ops/grafana/README.md`](ops/grafana/README.md) |
| Presencia / Admin | [`docs/operations/presence-admin.md`](docs/operations/presence-admin.md), [`backend-python/AGENTS.md`](backend-python/AGENTS.md), [`frontend/src/AGENTS.md`](frontend/src/AGENTS.md) |
| Migración Python → Go / edge API / kill-switches | [`docs/operations/go-migration.md`](docs/operations/go-migration.md), [`docs/operations/pvp.md`](docs/operations/pvp.md) |
| PvP / lobby / retos / Sala de Duelos | [`docs/operations/pvp-duel-hall.md`](docs/operations/pvp-duel-hall.md), [`docs/operations/pvp-hall-physical-gpu-benchmark.md`](docs/operations/pvp-hall-physical-gpu-benchmark.md), [`backend-python/AGENTS.md`](backend-python/AGENTS.md), [`frontend/src/AGENTS.md`](frontend/src/AGENTS.md) |
| PvP / 1v1 / lobby / handoff / rating humano | [`docs/operations/pvp.md`](docs/operations/pvp.md), [`docs/operations/resilience-degraded-mode.md`](docs/operations/resilience-degraded-mode.md), [`backend-python/AGENTS.md`](backend-python/AGENTS.md), [`frontend/src/AGENTS.md`](frontend/src/AGENTS.md) |
| Web Storage / perfil / migraciones | [`docs/operations/client-storage.md`](docs/operations/client-storage.md), [`frontend/src/AGENTS.md`](frontend/src/AGENTS.md) |
| CI, workflows, entrega y automerge | [`.github/workflows/README.md`](.github/workflows/README.md), [`docs/auto-merge-delivery.md`](docs/auto-merge-delivery.md) |
| Ownership de estado / arquitectura | [`docs/operations/architecture-ownership.md`](docs/operations/architecture-ownership.md) |
| Contexto de producto y arranque local | [`README.md`](README.md) |
| Historia antigua de releases | [`docs/archive/README-release-diary.md`](docs/archive/README-release-diary.md) |

## Índice completo de Markdown

### Raíz y CI

- [`README.md`](README.md) — entrada al proyecto, estructura y comandos canónicos.
- [`.github/workflows/README.md`](.github/workflows/README.md) — documentación de workflows.
- [`docs/auto-merge-delivery.md`](docs/auto-merge-delivery.md) — native automerge y cadena de entrega.
- [`docs/ci/football-required-merge-gate.md`](docs/ci/football-required-merge-gate.md) — regla operativa de revisión visual de Football (sin afirmar branch protection).

### AGENTS por subsistema

- [`backend-python/AGENTS.md`](backend-python/AGENTS.md) — autoridad backend, persistencia, retries, API y privacidad.
- [`frontend/src/AGENTS.md`](frontend/src/AGENTS.md) — arquitectura frontend y enrutado por Home, War Room, Chronicles, Combat y Pawn Slug.
- [`games/pawn-slug-godot/AGENTS.md`](games/pawn-slug-godot/AGENTS.md) — ownership Godot, runtime 2D y aceptación de sprites.
- [`scripts/art/AGENTS.md`](scripts/art/AGENTS.md) — disciplina fail-closed y determinista del pipeline 2D.
- [`scripts/blender/AGENTS.md`](scripts/blender/AGENTS.md) — builders reproducibles, artifacts, GPU local, runtime y R2.

### Skills / contratos operativos

- [`skills/godot-spritesheets/SKILL.md`](skills/godot-spritesheets/SKILL.md) — generación, normalización, validación y entrega de spritesheets 2D compatibles con Godot.
- [`skills/pawn-slug-runtime-smoke/SKILL.md`](skills/pawn-slug-runtime-smoke/SKILL.md) — contrato del export Web, bridge, input real y smoke determinista de Pawn Slug.
- [`skills/pawn-slug-synthwave/SKILL.md`](skills/pawn-slug-synthwave/SKILL.md) — composición, groove, mezcla, normalización y entrega de OST synthwave/rock de Pawn Slug.
- [`skills/home-blender/SKILL.md`](skills/home-blender/SKILL.md) — iteración Home Blender → GLB → R2 → captura runtime.
- [`skills/local-gpu-rendering/SKILL.md`](skills/local-gpu-rendering/SKILL.md) — en local, Blender y Chromium con GPU de extremo a extremo (CI renderiza por software); comandos verificados y trampas de servidores e2e viejos.
- [`skills/oci-release-observability/SKILL.md`](skills/oci-release-observability/SKILL.md) — exact-SHA staging, generaciones superseded y diagnóstico seguro de observabilidad.

### Diseño, producto y experimentos

- [`docs/experiments/chesscom-oss-character-forge-v52.md`](docs/experiments/chesscom-oss-character-forge-v52.md) — pipeline CPU y revisión 3D CC0, sin sustitución automática de Sven.
- [`docs/experiments/chesscom-sven-art-direction-v53.md`](docs/experiments/chesscom-sven-art-direction-v53.md) — equipamiento modelado en Blender sobre rig CC0; evidencia de animación antes de promover.
- [`docs/experiments/chesscom-sven-motion-v54.md`](docs/experiments/chesscom-sven-motion-v54.md) — clips de fuente no son automáticamente apoyo bimanual; validar frames y separación entre manos.
- [`docs/experiments/chesscom-sven-organic-v55.md`](docs/experiments/chesscom-sven-organic-v55.md) — diseño V55 sobre rig CC0: materiales, superficies curvas, asimetría, prueba 72 px y poses reales.
- [`docs/experiments/chesscom-sven-base-mesh-v56.md`](docs/experiments/chesscom-sven-base-mesh-v56.md) — refinamiento del cuerpo skinned, presupuesto de polígonos y revisión real de poses y renders.

- [`docs/music.md`](docs/music.md) — criterio duradero de composición, instrumentos, interpretación, percusión, riffs, humanización y anti-regresiones musicales.
- [`docs/VISUAL_LANGUAGE.md`](docs/VISUAL_LANGUAGE.md) — lenguaje visual.
- [`docs/home-castle-life-minimal.md`](docs/home-castle-life-minimal.md) — contrato mínimo de Home/Castillo.
- [`docs/experiments/castle-hall-fame-shame.md`](docs/experiments/castle-hall-fame-shame.md)
- [`docs/experiments/castle-progression-space.md`](docs/experiments/castle-progression-space.md)
- [`docs/experiments/cinematic-game-autopsy.md`](docs/experiments/cinematic-game-autopsy.md)
- [`docs/experiments/combat-tactical-deployment.md`](docs/experiments/combat-tactical-deployment.md)
- [`docs/experiments/matthias-episodic-memory.md`](docs/experiments/matthias-episodic-memory.md)

### Operaciones y runtime

- [`docs/operations/football-migration.md`](docs/operations/football-migration.md) — ownership externo y carrera legacy.

- [`docs/operations/architecture-ownership.md`](docs/operations/architecture-ownership.md)
- [`docs/operations/incidents/2026-12-10-production-login-tls.md`](docs/operations/incidents/2026-12-10-production-login-tls.md) — postmortem P0, contrato de endpoint y recuperación del login.
- [`docs/operations/go-migration.md`](docs/operations/go-migration.md) — plan y contrato de la migración strangler de Python a Go.
- [`docs/operations/tutorials.md`](docs/operations/tutorials.md)
- [`docs/operations/chronicles-legacy-archive.md`](docs/operations/chronicles-legacy-archive.md) — archivo/restore drill read-only de las partidas históricas.
- [`docs/operations/game-state-recovery.md`](docs/operations/game-state-recovery.md)
- [`docs/operations/training-quality.md`](docs/operations/training-quality.md)
- [`docs/operations/matthias-runtime.md`](docs/operations/matthias-runtime.md)
- [`docs/operations/chess-football-product.md`](docs/operations/chess-football-product.md) — calidad del partido y diseño futuro de mánager de clubes.
- [`docs/operations/combat-chess.md`](docs/operations/combat-chess.md)
- [`docs/operations/client-storage.md`](docs/operations/client-storage.md)
- [`docs/operations/oci-backend-migration.md`](docs/operations/oci-backend-migration.md)
- [`docs/operations/oci-secret-lifecycle.md`](docs/operations/oci-secret-lifecycle.md)
- [`docs/operations/presence-admin.md`](docs/operations/presence-admin.md)
- [`docs/operations/pvp.md`](docs/operations/pvp.md)
- [`docs/operations/resilience-degraded-mode.md`](docs/operations/resilience-degraded-mode.md)
- [`docs/operations/home-3d-performance.md`](docs/operations/home-3d-performance.md) — perfilado opt-in de GPU real, contadores Three.js y comparación sin confundir SwiftShader.
- [`docs/operations/runtime-performance.md`](docs/operations/runtime-performance.md)
- [`docs/operations/visual-evidence.md`](docs/operations/visual-evidence.md)
- [`docs/operations/spectator.md`](docs/operations/spectator.md)
- [`docs/operations/war-room-blender-pipeline.md`](docs/operations/war-room-blender-pipeline.md)
- [`docs/operations/war-room-parity.md`](docs/operations/war-room-parity.md)
- [`docs/operations/war-room-visual-freeze.md`](docs/operations/war-room-visual-freeze.md)

### R2 / assets

- [`docs/pawnslug-sprites.md`](docs/pawnslug-sprites.md) — especificación canónica de authoring, QA, runtime y promoción de sprites 2D de Pawn Slug.
- [`docs/r2-asset-publisher.md`](docs/r2-asset-publisher.md)
- [`docs/r2-assets.md`](docs/r2-assets.md)
- [`docs/visual-assets-r2-flow.md`](docs/visual-assets-r2-flow.md)
- [`frontend/src/assets/pawnSlug/README.md`](frontend/src/assets/pawnSlug/README.md)
- [`scripts/art/README.md`](scripts/art/README.md)

### Pawn Slug — contratos de escenario

- [`frontend/src/pawnSlugDestructiblePremiumArt.contract.md`](frontend/src/pawnSlugDestructiblePremiumArt.contract.md)
- [`frontend/src/pawnSlugScenarioBiomeNotes.md`](frontend/src/pawnSlugScenarioBiomeNotes.md)
- [`frontend/src/pawnSlugScenarioContract.md`](frontend/src/pawnSlugScenarioContract.md)

### Infraestructura

- [`infra/grafana/README.md`](infra/grafana/README.md)
- [`infra/oci/README.md`](infra/oci/README.md)
- [`infra/oci/gitops/flux/README.md`](infra/oci/gitops/flux/README.md)
- [`infra/oci/k3s/README.md`](infra/oci/k3s/README.md)
- [`infra/oci/runtime/README.md`](infra/oci/runtime/README.md)
- [`ops/grafana/README.md`](ops/grafana/README.md)

### Archivo y avisos

- [`docs/archive/README-release-diary.md`](docs/archive/README-release-diary.md) — archivo histórico; no usar como puerta de entrada.
- [`frontend/public/audio/orchestra/NOTICE.md`](frontend/public/audio/orchestra/NOTICE.md) — avisos/licencias del asset de audio.

## Regla de mantenimiento de este índice

`AGENTS.md` debe seguir siendo corto y navegable. Cuando una regla empiece a necesitar ejemplos, pasos detallados, contratos de formato, comandos, matrices de validación o criterios extensos de aceptación, muévela al `.md` especializado correspondiente y deja aquí sólo una frase + enlace.

Si se añade, renombra o elimina un `.md` persistente del repositorio, actualizar este índice en la misma PR.
