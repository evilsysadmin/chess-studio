#!/usr/bin/env python3
"""Fail closed if staging preview/deploy topology can violate release isolation."""
from __future__ import annotations

import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
PREVIEW = ROOT / ".github/workflows/staging-preview.yml"
STAGING_DEPLOY = ROOT / ".github/workflows/staging-deploy.yml"
STAGING_CONTINUITY = ROOT / ".github/workflows/staging-deploy-continuity.yml"
RETIRED_STAGING_PAGES_FAST = ROOT / ".github/workflows/staging-pages-fast.yml"
MAIN_BACKEND_IMAGE = ROOT / ".github/workflows/main-backend-image.yml"
STAGING_AI = ROOT / ".github/workflows/staging-ai-worker.yml"
PROMOTE = ROOT / ".github/workflows/production-promote.yml"
PRODUCTION_RELEASE_TRAIN = ROOT / "scripts/production_release_train.py"
STAGING_WRANGLER = ROOT / "infra/cloudflare/wrangler.staging.toml"
STAGING_WORKER_WRAPPER = ROOT / "infra/cloudflare/worker/staging.js"
STAGING_WORKER_DEPLOY = ROOT / "scripts/deploy_staging_ai_worker.py"
STAGING_RELEASE_IDENTITY = ROOT / "scripts/staging_release_identity.py"
STAGING_DEPLOY_PROOF = ROOT / "scripts/staging_deploy_proof.py"
STAGING_DEPLOY_SCOPE = ROOT / "scripts/staging_deploy_scope.py"
STAGING_DEPLOY_PREPARE = ROOT / "scripts/staging_deploy_prepare.py"
OCI_RUN_COMMAND = ROOT / "scripts/oci_run_command.py"
OCI_RUNTIME_BUNDLE = ROOT / "scripts/oci_runtime_bundle.py"

STAGING_WRITE_MUTEX = "concurrency:\n  group: chess-studio-staging-deploy\n  cancel-in-progress: false"
OCI_MUTATION_MUTEX = "concurrency:\n      group: oci-staging-mutations\n      cancel-in-progress: false"


def require(text: str, needle: str, label: str, errors: list[str]) -> None:
    if needle not in text:
        errors.append(f"{label}: falta {needle!r}")


def forbid(text: str, needle: str, label: str, errors: list[str]) -> None:
    if needle in text:
        errors.append(f"{label}: conserva {needle!r}")


def split_jobs(workflow: str, names: tuple[str, ...], errors: list[str]) -> dict[str, str]:
    markers = {name: f"\n  {name}:\n" for name in names}
    positions = {name: workflow.find(marker) for name, marker in markers.items()}
    missing = sorted(name for name, position in positions.items() if position < 0)
    if missing:
        errors.append(f"staging generation: faltan jobs para auditar topología: {missing}")
        return {}

    blocks: dict[str, str] = {}
    for index, name in enumerate(names):
        start = positions[name]
        end = positions[names[index + 1]] if index + 1 < len(names) else len(workflow)
        blocks[name] = workflow[start:end]
    return blocks


def main() -> int:
    errors: list[str] = []
    # Historical provider deployment entrypoints must not return to the tree.
    for retired in (
        "scripts/render_staging_bootstrap.py",
        "scripts/render_staging_bootstrap_smoke.py",
        "scripts/render_production_deploy.py",
        "scripts/render_production_guardrail.py",
        "scripts/oci_vault_bootstrap.py",
        "scripts/render_mongo_target_diagnose.py",
        ".github/workflows/render-production-guardrail.yml",
    ):
        if (ROOT / retired).exists():
            errors.append(f"retired deployment entrypoint restored: {retired}")
    for directory, pattern in ((".github/workflows", "*.y*ml"),
                               (".github/actions", "**/action.y*ml")):
        for workflow_path in sorted((ROOT / directory).glob(pattern)):
            content = workflow_path.read_text(encoding="utf-8")
            forbid(content, "secrets.RENDER_API_KEY",
                   f"{workflow_path.relative_to(ROOT)} retired credential", errors)
    paths = (
        PREVIEW,
        STAGING_DEPLOY,
        STAGING_CONTINUITY,
        MAIN_BACKEND_IMAGE,
        STAGING_AI,
        PROMOTE,
        PRODUCTION_RELEASE_TRAIN,
        STAGING_WRANGLER,
        STAGING_WORKER_WRAPPER,
        STAGING_WORKER_DEPLOY,
        STAGING_RELEASE_IDENTITY,
        STAGING_DEPLOY_PROOF,
        STAGING_DEPLOY_SCOPE,
        STAGING_DEPLOY_PREPARE,
        OCI_RUN_COMMAND,
        OCI_RUNTIME_BUNDLE,
    )
    for path in paths:
        if not path.exists():
            errors.append(f"falta {path.relative_to(ROOT)}")
    if errors:
        for error in errors:
            print(f"staging-preview-contract FAIL · {error}", file=sys.stderr)
        return 1

    preview = PREVIEW.read_text(encoding="utf-8")
    staging_deploy = STAGING_DEPLOY.read_text(encoding="utf-8")
    staging_continuity = STAGING_CONTINUITY.read_text(encoding="utf-8")
    main_backend_image = MAIN_BACKEND_IMAGE.read_text(encoding="utf-8")
    staging_ai = STAGING_AI.read_text(encoding="utf-8")
    promote = PROMOTE.read_text(encoding="utf-8")
    production_release_train = PRODUCTION_RELEASE_TRAIN.read_text(encoding="utf-8")
    staging_wrangler = STAGING_WRANGLER.read_text(encoding="utf-8")
    staging_worker_wrapper = STAGING_WORKER_WRAPPER.read_text(encoding="utf-8")
    staging_worker_deploy = STAGING_WORKER_DEPLOY.read_text(encoding="utf-8")
    staging_release_identity = STAGING_RELEASE_IDENTITY.read_text(encoding="utf-8")
    staging_deploy_prepare = STAGING_DEPLOY_PREPARE.read_text(encoding="utf-8")
    oci_run_command = OCI_RUN_COMMAND.read_text(encoding="utf-8")
    oci_runtime_bundle = OCI_RUNTIME_BUNDLE.read_text(encoding="utf-8")

    # Preview remains manual and frontend-only.
    for needle, label in (
        ("name: Staging · preview", "workflow name"),
        ("workflow_dispatch:", "manual-only trigger"),
        ("- preview\n          - restore-main", "preview/restore mode allowlist"),
        ("TARGET_REF: ${{ inputs.mode == 'restore-main' && 'main' || inputs.ref }}", "target ref selection"),
        ("ORCHESTRATOR_REF: ${{ github.ref }}", "orchestrator provenance"),
        ("refs/heads/main", "orchestrator main-only guard"),
        ("PAGES_PROJECT: chess-studio-staging", "staging Pages project"),
        ("STAGING_URL: https://staging.chess-studio.shadowops.dpdns.org", "canonical staging URL"),
        ("path: preview-source", "isolated target checkout"),
        ("main no es un preview; usa el modo restore-main", "preview main refusal"),
        ("restore-main resolvió", "restore exact-main guard"),
        ("production_branch != 'main'", "Pages production branch verification"),
        ("--branch main", "canonical staging frontend deployment"),
        ("Staging no sirve el SHA solicitado", "live build identity gate"),
        ("No acreditado:", "non-accreditation summary"),
        (STAGING_WRITE_MUTEX, "preview staging write mutex"),
    ):
        require(preview, needle, label, errors)
    for needle in (
        "workflow_run:",
        "pull_request:",
        "\npush:",
        "RENDER_API_KEY",
        "render_staging_bootstrap.py",
        "deploy_staging_ai_worker.py",
    ):
        forbid(preview, needle, "preview/restore contiene trigger o mutación prohibida", errors)

    # Canonical staging admits one immutable main generation before any mutation.
    prepare_guard = staging_deploy.split("\n  prepare:\n", 1)[1].split("\n    runs-on:", 1)[0]
    for needle in (
        "github.repository == 'evilsysadmin/chess-studio'",
        "github.ref == 'refs/heads/main'",
        "github.event.workflow_run.conclusion == 'success'",
        "github.event.workflow_run.event == 'push'",
        "github.event.workflow_run.head_repository.full_name == github.repository",
        "github.event.workflow_run.head_branch == 'main'",
        "github.event_name == 'workflow_dispatch'",
    ):
        require(prepare_guard, needle, "canonical staging trusted source", errors)
    for needle, label in (
        (STAGING_WRITE_MUTEX, "canonical staging non-preemptive write mutex"),
        ("running generation finishes while newer pending", "canonical anti-starvation mutex rationale"),
        ("name: Prepare coherent staging generation", "canonical generation prepare job"),
        ("name: Prepare staging generation", "single staging admission owner"),
        ("scripts/staging_deploy_prepare.py --self-test", "staging prepare self-test"),
        ("scripts/staging_deploy_prepare.py --sha \"$DEPLOY_SHA\" --github-output \"$GITHUB_OUTPUT\"", "staging prepare classifier"),
        ("permissions:\n  contents: read", "read-only workflow permissions"),
        ("admitted: ${{ steps.admission.outputs.admitted }}", "admission output"),
        ("pawn_slug_visual_required: ${{ steps.admission.outputs.pawn_slug_visual_required }}", "Pawn Slug evidence scope output"),
        ("pull-requests: read", "deploy scope PR provenance permission"),
        ("fetch-depth: 2", "deploy scope first-parent checkout"),
        ("Wait for zero-cost host watcher fast-path", "generation zero-cost backend fast-path"),
        # Watcher patience (48 x 1 s), the periodic stale-main probe and the
        # complete public accreditation live in staging_generation.py and are
        # proven by its self-test (run below), not by matching inline bash.
        ("staging_generation.py watch-committed --sha \"$DEPLOY_SHA\"", "generation zero-cost watcher helper"),
        ("--probe-backend", "late public probe after stale-main guard"),
        ("steps.fallback_admission.outputs.requires_sdk == 'true'", "SDK gated by exact public accreditation"),
        ("OCI fallback avoided", "late watcher completion re-check"),
        ("A1 terminó y acreditó $DEPLOY_SHA", "late fallback skip requires complete public accreditation"),
        ("Re-check main before OCI fallback", "late stale-generation guard"),
        ("steps.fallback_admission.outputs.superseded != 'true'", "stale fallback short-circuit"),
        ("Re-check main after OCI fallback", "post-fallback stale-generation guard"),
        ("Resolve backend generation state", "backend supersession output"),
        ("Deploy exact backend commit to OCI staging", "generation OCI backend fallback"),
        ('python3 scripts/oci_run_command.py deploy --repo-ref "$DEPLOY_SHA"', "OCI deploy owns transport readiness"),
        ("Deploy tested frontend to Cloudflare Pages", "generation frontend deploy"),
        ("Deploy and verify exact staging Worker generation", "generation Worker deploy + runtime identity gate"),
        ('run: python3 -S scripts/staging_cloudflare_publish.py worker --sha "$DEPLOY_SHA"', "generation guarded Worker helper"),
        ("Verify staging generation parity before browser smoke", "generation parity gate"),
        ("--surfaces backend,frontend,worker --attempts 60 --interval 5", "generation N/N/N parity incl. Worker, bounded 5 min"),
        ("Load ephemeral staging invite code from OCI runtime", "smoke invite source"),
        ("Generate isolated staging smoke credentials", "smoke random credentials"),
        ("Live browser smoke against deployed staging", "generation live smoke"),
    ):
        require(staging_deploy, needle, label, errors)

    for needle, label in (
        ("deploy_scope.decide(head, source)", "prepare owns deploy scope decision"),
        ('"admitted": "false"', "prepare defaults to non-admitted"),
        ("Staging no-op", "prepare owns non-runtime staging diagnostic"),
        ("generation.current_main()", "prepare owns stale-main probe"),
        ("Staging superseded", "prepare owns stale supersede diagnostic"),
        ('values["admitted"] = "true"', "prepare owns admitted generation state"),
        ("values.update(optional_scope.decide(head))", "prepare owns shared optional staging scope"),
        ('"pawn_slug_visual_required": "false"', "prepare defaults Pawn Slug evidence off before admission"),
        ('"resend_bootstrap_required": "false"', "prepare defaults Resend recovery off before admission"),
        ('"continuity_required": "false"', "prepare defaults continuity off before admission"),
    ):
        require(staging_deploy_prepare, needle, label, errors)

    prepare_selftest = subprocess.run(
        [sys.executable, "-S", str(STAGING_DEPLOY_PREPARE), "--self-test"],
        capture_output=True, text=True, check=False,
    )
    if prepare_selftest.returncode != 0:
        errors.append("staging_deploy_prepare.py self-test falla: " + (prepare_selftest.stdout + prepare_selftest.stderr).strip()[-300:])

    if staging_deploy.count("python3 scripts/verify_backend_staging.py") < 2:
        errors.append("staging fast-path/fallback must reuse full public backend accreditation before skipping Run Command")
    scope_selftest = subprocess.run(
        [sys.executable, "-S", str(STAGING_DEPLOY_SCOPE), "--self-test"],
        capture_output=True, text=True, check=False,
    )
    if scope_selftest.returncode != 0:
        errors.append("staging_deploy_scope.py self-test falla: " + (scope_selftest.stdout + scope_selftest.stderr).strip()[-300:])
    generation_helper = (ROOT / "scripts" / "staging_generation.py").read_text(encoding="utf-8")
    if "verify_backend_staging.py" not in generation_helper or '"--attempts", "1"' not in generation_helper:
        errors.append("staging watcher must use one-shot full public accreditation probes")
    selftest = subprocess.run(
        [sys.executable, "-S", str(ROOT / "scripts" / "staging_generation.py"), "--self-test"],
        capture_output=True, text=True, check=False,
    )
    if selftest.returncode != 0:
        errors.append("staging_generation.py self-test falla: " + (selftest.stdout + selftest.stderr).strip()[-300:])

    forbid(
        staging_deploy,
        "uses: ./.github/workflows/staging-deploy-continuity.yml",
        "continuity must stay outside the staging critical path",
        errors,
    )
    for needle, label in (
        ("continuity_required:", "staging prepare continuity scope output"),
        ("gh workflow run staging-deploy-continuity.yml", "scoped continuity dispatch"),
    ):
        require(staging_deploy, needle, label, errors)
    for needle, label in (
        ("workflow_dispatch:", "continuity explicit dispatch"),
        ("workflow_call:", "continuity reusable escape hatch"),
        ("deploy_sha:", "continuity exact SHA input"),
        ("Continuity drill · scope", "continuity current-main guard"),
        ("current_main=", "continuity supersede guard"),
        ("attempts=12", "scoped convergence budget"),
    ):
        require(staging_continuity, needle, label, errors)
    forbid(
        staging_continuity,
        "workflow_run:",
        "continuity must not wake on every staging generation",
        errors,
    )

    # Staging has one Pages deployment owner. The retired fast lane duplicated\n    # checkout/build/deploy/verify logic and must not return as a second mutation path.\n    if RETIRED_STAGING_PAGES_FAST.exists():\n        errors.append("staging Pages fast lane resurrected; canonical staging owns Pages deployment")\n\n    # Backend image publication is decoupled from admission/Pages. It may build
    # immutable images in parallel, but only current main may move the mutable
    # staging signal consumed by the zero-cost OCI watcher.
    for needle, label in (
        ("name: Main · backend image", "backend image workflow name"),
        ("workflows:\n      - Main · admission", "backend image admitted trigger"),
        ("github.event.workflow_run.conclusion == 'success'", "backend image green-admission guard"),
        ("Build and publish immutable backend image", "backend immutable image build"),
        ("Keep stale admitted images immutable but unsignaled", "backend signal stale guard"),
        ('git ls-remote "https://github.com/${GITHUB_REPOSITORY}.git" refs/heads/main', "backend signal current-main probe"),
        ("oci-staging-approved", "backend mutable approved signal"),
        ("docker buildx imagetools create", "backend server-side signal promotion"),
        ("Build and publish immutable Go API image", "Go API immutable image build"),
        ("context: ./backend-go", "PvP Go build context"),
        ("chess-studio-backend-go:oci-${{ env.DEPLOY_SHA }}", "canonical Go API exact-SHA image"),
        ("chess-studio-pvp:oci-${{ env.DEPLOY_SHA }}", "legacy PvP Go exact-SHA alias"),
        ("chess-studio-backend:tree-${{ env.BACKEND_TREE }}", "content-addressed Python backend image"),
        ("chess-studio-backend-go:tree-${{ env.PVP_TREE }}", "content-addressed Go backend image"),
        ("Reuse backend image by content tree when backend is unchanged", "Python backend tree reuse"),
        ("Reuse Go API image by content tree when Go edge is unchanged", "Go backend tree reuse"),
        ("Verify reused runtime manifests without pulling layers", "unchanged-backend manifest verification"),
        ('docker buildx imagetools inspect "$go_api"', "canonical Go API manifest verification"),
        ('docker buildx imagetools inspect "$pvp"', "legacy Go manifest verification"),
        ('docker pull --platform linux/arm64 "$go_api"', "canonical Go API public pullability check after build"),
        ('docker pull --platform linux/arm64 "$pvp"', "legacy Go image public pullability check after build"),
        ("Canonical and legacy Go image aliases diverged", "Go image alias digest parity"),
    ):
        require(main_backend_image, needle, label, errors)
    for needle in ("OCI_TENANCY_OCID", "OCI_USER_OCID", "OCI_PRIVATE_KEY", "RENDER_API_KEY"):
        forbid(main_backend_image, needle, "backend image publisher no muta OCI/Render", errors)

    # Neither staging nor production may depend on the retired provider.
    for needle in (
        "RENDER_API_KEY",
        "RENDER_SERVICE_ID",
        "render_staging_bootstrap.py",
        "Resolve legacy Render service id read-only",
        "render_service_id:",
        "/actions/runs/$GITHUB_RUN_ID/cancel",
        "while :; do",
        "Wait for OCI infrastructure mutations to quiesce",
        "actions/workflows/oci-staging-deploy.yml/runs",
        "Wait for OCI Run Command registration",
        "for attempt in $(seq 1 60)",
        "grep -Fq 'Plugin Compute Instance Run Command not present for instance'",
        "Legacy contract marker",
        "Legacy contract phrase",
    ):
        forbid(staging_deploy, needle, "staging generation conserva dependencia/orchestration legado prohibido", errors)

    try:
        staging_summary = staging_deploy.split("\n  summary:\n", 1)[1]
    except IndexError:
        errors.append("staging perdió el summary owner de follow-ups")
        staging_summary = ""
    for needle, label in (
        ("actions: write", "summary scoped dispatch permission"),
        ("GH_TOKEN: ${{ github.token }}", "summary scoped GitHub token"),
        ("GH_REPO: ${{ github.repository }}", "summary pins repository without checkout"),
        ("gh workflow run oci-resend-bootstrap.yml", "summary Resend dispatch"),
        ("gh workflow run staging-deploy-continuity.yml", "summary continuity dispatch"),
    ):
        require(staging_summary, needle, label, errors)
    pre_summary = staging_deploy.split("\n  summary:\n", 1)[0]
    for needle in ("actions: write", "GH_TOKEN:"):
        forbid(pre_summary, needle, "staging jobs previos al summary no deben despachar workflows", errors)

    # Run Command owns its bounded readiness wait; orchestration does not poll it.
    for needle, label in (
        ("PLUGIN_REGISTRATION_TIMEOUT_SECONDS = 300", "Run Command bounded registration wait"),
        ("PLUGIN_REGISTRATION_RETRY_SECONDS = 5", "Run Command registration retry cadence"),
        ("def plugin_registration_is_pending", "Run Command missing-plugin classifier"),
        ("wait_for_registration: bool = False", "Run Command opt-in readiness wait"),
        ("wait_for_registration=True,", "deploy enables readiness wait"),
        ("resolved=resolved,", "deploy reuses admitted OCI target"),
        ("include_desired_config=False,", "deploy skips redundant desired-state lookup"),
        ("OCI_RUN_COMMAND_AGENT version=%s", "Run Command agent version telemetry"),
        ("OCI Run Command delivery:", "Run Command delivery-state telemetry"),
        ("time.sleep(1)", "Run Command one-second terminal polling"),
    ):
        require(oci_run_command, needle, label, errors)

    # The private runtime reader is intentionally tiny and allowlisted.
    for needle, label in (
        ('RUNNER_READABLE_KEYS = frozenset({"CHESS_AI_SHARED_SECRET", "INVITE_CODE"})', "runtime reader allowlist"),
        ("Runtime bucket must remain NoPublicAccess", "runtime private bucket guard"),
        ("Runtime bucket versioning must remain Disabled", "runtime non-versioned secret guard"),
        ("MAX_RUNTIME_BYTES = 65536", "runtime size bound"),
        ("def read_private_runtime_value", "runtime single-value reader"),
    ):
        require(oci_runtime_bundle, needle, label, errors)

    names = ("prepare", "backend", "frontend", "worker", "smoke", "summary")
    blocks = split_jobs(staging_deploy, names, errors)
    if blocks:
        forbid(staging_deploy, "\n  render_reconcile:\n", "staging generation: Render reconcile volvió a job separado", errors)
        forbid(staging_deploy, "\n  parity:\n", "staging generation: parity volvió a job separado", errors)

        for name in ("backend", "frontend", "worker", "smoke", "summary"):
            require(
                blocks[name],
                "if: needs.prepare.outputs.admitted == 'true'",
                f"{name} respeta admission",
                errors,
            )

        require(blocks["backend"], "needs: prepare", "backend arranca tras admission sin bloquear Pages", errors)
        require(blocks["backend"], OCI_MUTATION_MUTEX, "backend comparte mutex OCI con Terraform", errors)
        require(blocks["backend"], "id: watcher", "backend watcher convergence output", errors)
        require(blocks["backend"], "steps.watcher.outputs.converged != 'true'", "backend Run Command fallback condicional", errors)
        require(blocks["backend"], "Validate zero-cost host watcher contract", "backend watcher self-test", errors)
        # The three fallback steps depend on the prior exact-SHA, stale-safe probe.
        backend_block = blocks["backend"]
        for label in ("Restore cached OCI SDK toolchain", "Validate OCI deploy contracts", "Deploy exact backend commit to OCI staging"):
            marker = f"      - name: {label}\n"
            if marker not in backend_block:
                errors.append(f"staging backend: missing fallback step {label}")
                continue
            section = backend_block.split(marker, 1)[1].split("\n      - name: ", 1)[0]
            if "if: steps.fallback_admission.outputs.requires_sdk == 'true'" not in section:
                errors.append(f"staging backend: {label} requires exact public probe and stale-main admission")

        # The host's rc=87 means a *superseded* generation: it may finish
        # without failing CI, but it must never reach public verification or
        # staging smoke/accreditation. Other non-receipt failures still fail closed.
        for needle, label in (
            ("id: oci_fallback", "OCI fallback explicit supersession output"),
            ('if [[ "$rc" == 87 ]]; then', "only host-declared rc87 may be a no-op"),
            ('echo \'superseded=true\' >> "$GITHUB_OUTPUT"', "superseded output from host"),
            ('[[ "$rc" == 78 ]] || exit "$rc"', "other OCI failure codes fail closed"),
            ("steps.oci_fallback.outputs.superseded != 'true'", "do not recheck superseded release"),
            ("steps.oci_fallback.outputs.superseded == 'true'", "backend state includes late OCI supersession"),
            ("needs.backend.outputs.superseded != 'true'", "browser smoke must not accredit superseded backend"),
        ):
            require(staging_deploy, needle, label, errors)

        # Image publish/pull can outlive a newer merge. Recheck HEAD before
        # sending an expensive Run Command, not just before waiting for GHCR.
        fallback = blocks["backend"].split(
            "      - name: Deploy exact backend commit to OCI staging", 1
        )[-1].split("\n      - name: ", 1)[0]
        images_ready = fallback.find('scripts/staging_image_ready.py --sha "$DEPLOY_SHA"')
        strict_guard = fallback.find('main-head --sha "$DEPLOY_SHA" --fail-stale')
        remote = fallback.find('scripts/oci_run_command.py deploy --repo-ref "$DEPLOY_SHA"')
        if min(images_ready, strict_guard, remote) < 0 or not images_ready < strict_guard < remote:
            errors.append("staging backend: no strict SHA guard after GHCR wait before OCI mutation")
        if "&& python3 scripts/oci_run_command.py deploy" not in fallback:
            errors.append("staging backend: stale pre-OCI gate must share rc87 handling")
        if '[[ "$rc" == 78 ]] || exit "$rc"' not in fallback:
            errors.append("staging backend: non-supersession failure must remain fatal")

        forbid(
            blocks["backend"],
            "python3 scripts/oci_vault_sync.py sync-current",
            "backend fallback no duplica Run Command con runtime-sync implícito",
            errors,
        )
        for needle in ("RENDER_API_KEY", "render_staging_bootstrap", "render_service_id"):
            forbid(blocks["backend"], needle, "backend no depende de Render", errors)

        require(blocks["frontend"], "needs: prepare", "Pages arranca tras admission", errors)
        require(blocks["worker"], "needs: prepare", "Worker arranca tras admission", errors)
        for needle in ("RENDER_API_KEY", "--service-id", "render_reconcile"):
            forbid(blocks["worker"], needle, "Worker no depende de Render", errors)

        require(
            blocks["smoke"],
            "needs: [prepare, backend, frontend, worker]",
            "smoke espera las tres ramas de deploy",
            errors,
        )
        require(
            blocks["smoke"],
            "needs.backend.outputs.superseded != 'true'",
            "smoke omite generaciones backend superseded",
            errors,
        )
        for needle, label in (
            ("OCI_TENANCY_OCID: ${{ secrets.OCI_TENANCY_OCID }}", "smoke OCI tenancy credential"),
            ("uses: ./.github/actions/setup-oci-sdk", "smoke OCI SDK toolchain"),
            # Allowlisted private-runtime read, masking and identity entropy live
            # in staging_smoke_env.py and are proven by its self-test below.
            ("python3 scripts/staging_smoke_env.py secrets", "smoke private runtime reader"),
            ("python3 -S scripts/staging_smoke_env.py identity", "smoke random identity"),
        ):
            require(blocks["smoke"], needle, label, errors)
        smoke_env = (ROOT / "scripts" / "staging_smoke_env.py").read_text(encoding="utf-8")
        for needle, label in (
            ("read_private_runtime_values(oci,", "smoke invite allowlisted read"),
            ("INVITE_CODE=STAGING_INVITE_CODE", "smoke invite default key"),
            ("token(8)", "smoke random username entropy"),
            ("urlsafe(32)", "smoke random password entropy"),
            ("::add-mask::", "smoke secrets masked before export"),
        ):
            require(smoke_env, needle, label, errors)
        smoke_selftest = subprocess.run(
            [sys.executable, "-S", str(ROOT / "scripts" / "staging_smoke_env.py"), "--self-test"],
            capture_output=True, text=True, check=False,
        )
        if smoke_selftest.returncode != 0:
            errors.append("staging_smoke_env.py self-test falla: " + (smoke_selftest.stdout + smoke_selftest.stderr).strip()[-300:])
        for needle in ("RENDER_API_KEY", "RENDER_SERVICE_ID", "render_staging_bootstrap"):
            forbid(blocks["smoke"], needle, "smoke no depende de Render", errors)

        require(
            blocks["summary"],
            "needs: [prepare, backend, frontend, worker, smoke]",
            "summary espera deploy lanes + browser smoke",
            errors,
        )

        parity = blocks["smoke"].find("Verify staging generation parity before browser smoke")
        browser_restore = blocks["smoke"].find("Restore staging browser runtime")
        browser_test = blocks["smoke"].find("Live browser smoke against deployed staging")
        if min(parity, browser_restore, browser_test) >= 0 and not parity < browser_restore < browser_test:
            errors.append("staging generation: N/N/N debe cerrarse antes de restaurar Chromium y ejecutar smoke")

    stale_step = staging_deploy.find("Supersede stale staging commit")
    backend_step = staging_deploy.find("Deploy exact backend commit to OCI staging")
    frontend_step = staging_deploy.find("Deploy tested frontend to Cloudflare Pages")
    worker_step = staging_deploy.find("run: python3 scripts/deploy_staging_ai_worker.py")
    if stale_step >= 0 and all(step >= 0 for step in (backend_step, frontend_step, worker_step)):
        if not all(stale_step < step for step in (backend_step, frontend_step, worker_step)):
            errors.append("staging generation: stale supersede guard no está antes de todas las ramas operativas")
    if "::error::CI aprobó" in staging_deploy:
        errors.append("staging generation: un SHA superseded vuelve a clasificarse como error")

    # Worker releases preserve the long-lived shared secret. Code deploy validates
    # that it exists, binds BUILD_SHA in the same deploy and waits for exact SHA.
    for needle, label in (
        ('main = "worker/staging.js"', "staging Worker wrapper entrypoint"),
        ('required = ["CHESS_AI_SHARED_SECRET"]', "staging Worker required persistent secret"),
    ):
        require(staging_wrangler, needle, label, errors)
    require(staging_worker_wrapper, "BUILD_SHA", "staging Worker runtime build field", errors)
    require(staging_worker_wrapper, "./index.js", "staging Worker delegates shared runtime", errors)
    require(staging_worker_deploy, "required_deploy_sha()", "staging Worker full SHA validation", errors)
    require(
        staging_worker_deploy,
        'wrangler(["deploy", "--var", f"BUILD_SHA:{deploy_sha}"])',
        "staging Worker code+generation single deploy",
        errors,
    )
    require(staging_worker_deploy, "def wait_for_runtime_build", "staging Worker propagation wait", errors)
    require(staging_worker_deploy, "wait_for_runtime_build(deploy_sha)", "staging Worker runtime identity gate", errors)
    require(staging_worker_deploy, "last_build == deploy_sha", "staging Worker exact runtime SHA convergence", errors)
    for needle in ("render_staging_bootstrap", "RENDER_API_KEY", "wait_for_render_contract"):
        forbid(staging_worker_deploy, needle, "staging Worker conserva dependencia Render prohibida", errors)
    forbid(
        staging_worker_deploy,
        'wrangler(["secret", "put", "CHESS_AI_SHARED_SECRET"]',
        "staging Worker no debe rotar secreto en cada release",
        errors,
    )

    # Production remains a daily release train over immutable staging accreditation.
    # OCI is the only production target; a source/config push must not trigger promotion.
    for needle, label in (
        ("schedule:", "production daily schedule"),
        ("- cron: '0 6 * * *'", "production CEST UTC slot"),
        ("- cron: '0 7 * * *'", "production CET UTC slot"),
        ("SCHEDULE_EXPR: ${{ github.event.schedule }}", "production scheduled-slot provenance"),
        ("expected_schedule='0 6 * * *'", "production delayed CEST admission"),
        ("expected_schedule='0 7 * * *'", "production delayed CET admission"),
        ("Release train · 08:00 Europe/Madrid", "production Madrid release window"),
        ("workflow_dispatch:", "production manual hotfix path"),
        ("La promoción manual sólo puede salir de main", "production manual main-only guard"),
        ("Resolve latest immutable staging accreditation", "production accreditation selector"),
        ("staging-promotion-accreditation", "production immutable staging proof"),
        ("Snapshot: `fijo al arrancar; no persigue acreditaciones posteriores`", "production fixed release snapshot"),
        ("Resolve Cloudflare zone for Worker Terraform", "production Worker zone resolver"),
        ("TF_VAR_cloudflare_zone_id=$zone_id", "production Worker Terraform zone input"),
    ):
        require(promote, needle, label, errors)
    require(
        production_release_train,
        "actions/workflows/staging-ai-worker.yml/runs?event=workflow_run&status=success&branch=main&per_page=100",
        "production automatic staging source",
        errors,
    )
    forbid(promote, "Staging · preview", "production-promote escucha preview", errors)
    forbid(promote, "\n  push:", "production promotion must not trigger on push", errors)
    forbid(promote, "Production target switch", "retired provider switch must not trigger promotion", errors)

    # Staging AI is read-only accreditation downstream of canonical staging deploy.
    for needle, label in (
        ("workflows:\n      - Deploy to staging", "staging AI canonical source"),
        ("UPSTREAM_EVENT", "staging AI upstream provenance guard"),
        ("Accredit coherent staging generation", "staging AI read-only accreditation"),
        ("Checkout accreditation control-plane", "staging AI control-plane checkout"),
        ("ref: ${{ github.sha }}", "staging AI helper code pinned to workflow SHA"),
        ("actions: read", "staging AI may inspect exact upstream jobs"),
        ("Prove upstream generation", "staging AI automatic deploy proof"),
        ("staging_deploy_proof.py --run-id", "staging AI exact upstream-run proof helper"),
        ("steps.upstream.outputs.deployed == 'true'", "staging AI refuses success/no-op upstream runs"),
        ("Shared Workers AI live contract · manual strict probe", "staging AI manual strict probe"),
        ("github.event_name == 'workflow_dispatch'", "staging AI live probe remains manual-only"),
        ("scripts/staging_release_identity.py", "staging AI shared identity helper"),
        ("--kind backend", "staging AI backend exact identity path"),
        ("--kind frontend", "staging AI frontend exact identity path"),
        ("--kind ai", "staging AI Worker exact identity path"),
    ):
        require(staging_ai, needle, label, errors)
    accreditation_guard = staging_ai.split("\n  accredit:\n", 1)[1].split("\n    runs-on:", 1)[0]
    for needle in (
        "github.repository == 'evilsysadmin/chess-studio'",
        "github.ref == 'refs/heads/main'",
        "github.event.workflow_run.conclusion == 'success'",
        "github.event.workflow_run.head_repository.full_name == github.repository",
        "github.event.workflow_run.head_branch == 'main'",
        "github.event_name == 'workflow_dispatch'",
    ):
        require(accreditation_guard, needle, "staging accreditation trusted source", errors)
    require(staging_ai, '"$UPSTREAM_EVENT" != \'workflow_run\'', "staging rejects manual upstream accreditation", errors)
    proof_selftest = subprocess.run(
        [sys.executable, "-S", str(STAGING_DEPLOY_PROOF), "--self-test"],
        capture_output=True, text=True, check=False,
    )
    if proof_selftest.returncode != 0:
        errors.append("staging_deploy_proof.py self-test falla: " + (proof_selftest.stdout + proof_selftest.stderr).strip()[-300:])
    require(staging_release_identity, 'payload.get("build")', "staging exact SHA helper build check", errors)
    require(staging_release_identity, "validate_health_payload", "staging AI shared health contract", errors)
    forbid(staging_ai, "ref: ${{ env.DEPLOY_SHA }}", "staging AI no debe ejecutar helpers desde un SHA anterior que aún no los contiene", errors)
    forbid(staging_ai, "deploy_staging_ai_worker.py", "staging AI accreditation vuelve a desplegar Worker", errors)
    forbid(staging_ai, "Refuse stale staging Worker commit", "staging AI contiene stale guard tardío", errors)
    forbid(staging_ai, "Staging · preview", "staging AI escucha preview", errors)

    if errors:
        print("staging-preview-contract FAIL", file=sys.stderr)
        for error in errors:
            print(f" - {error}", file=sys.stderr)
        return 1

    print(
        "staging-preview-contract OK · preview isolated; queued admission; native OCI mutex; "
        "Render-free canonical release; non-runtime no-op; full-generation proof; persistent Worker secret; smoke-integrated N/N/N"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
