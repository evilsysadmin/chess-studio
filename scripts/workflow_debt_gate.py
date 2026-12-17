#!/usr/bin/env python3
"""Keep GitHub workflow ownership and size debt under one fail-closed gate."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Budget:
    path: str
    max_bytes: int


INVENTORY = {
    'app-visual-artifact.yml': 'visual-artifact',
    'blender-setup-smoke.yml': 'art-generation-infra',
    'billing-cost-export.yml': 'observability',
    'capacity-staging.yml': 'capacity-readiness',
    'capacity-virtual-players.yml': 'capacity-readiness',
    'combat-operations-room-blender-art.yml': 'art-generation',
    'combat-cpu-benchmark.yml': 'performance-diagnostics',
    'chess-football-godot-poc.yml': 'game-runtime-experiment',
    'chesscom-sven-sprite-forge.yml': 'art-quality',
    'chesscom-babylon-baseline.yml': 'visual-compatibility-baseline',
    'chesscom-oss-character-forge.yml': 'art-generation-preview',
    'cicd.yml': 'quality-required',
    'cloudflare-prometheus-exporter.yml': 'observability',
    'chronicles-odo-r2-publish.yml': 'infra-assets',
    'chronicles-r2-public-probe.yml': 'infra-readonly-diagnostics',
    'chronicles-r2-publish-goblin.yml': 'infra-assets-promotion',
    'chronicles-r2-immutable-goblin.yml': 'infra-assets-integrity',
    'coverage.yml': 'quality-scheduled',
    'e2e-full.yml': 'quality-scheduled',
    'grafana-dashboards.yml': 'observability',
    'home-matthias-blender-art.yml': 'art-generation',
    'home-matthias-materialize.yml': 'art-generation-infra',
    'home-blender-v2-preview.yml': 'art-generation',
    'home-blender-v2-runtime.yml': 'art-generation',
    'home-r2-assets.yml': 'infra-assets',
    'main-admission.yml': 'delivery-admission',
    'main-backend-image.yml': 'delivery-backend-image',
    'menu-ux-audit.yml': 'ux-manual-audit',
    'oci-alloy-config.yml': 'observability',
    'oci-host-provenance-on-failure.yml': 'infra-readonly-diagnostics',
    'oci-readiness.yml': 'infra-readiness',
    'oci-resend-bootstrap.yml': 'infra-runtime-secrets',
    'oci-staging-deploy.yml': 'infra-staging-delivery',
    'oci-staging-lab.yml': 'infra-staging-lifecycle',
    'oci-staging-service.yml': 'infra-staging-service-control',
    'oci-staging-tunnel.yml': 'infra-staging-edge',
    'observability-live.yml': 'observability',
    'pawn-slug-enemy-cast-v2.yml': 'visual-staging-evidence',
    'pawn-slug-godot-web.yml': 'game-runtime-delivery',
    'pawn-slug-matthias-sprite-smoke.yml': 'visual-staging-evidence',
    'pr-track-label.yml': 'quality-required',
    'pvp-duel-room-blender-art.yml': 'art-generation',
    'pvp-duel-hall-blender-art.yml': 'art-generation',
    'pvp-python-fallback.yml': 'pvp-runtime',
    'production-promote.yml': 'delivery-production',
    'production-release-schedule-watch.yml': 'delivery-production-observability',
    'production-frontend-watchdog.yml': 'delivery-production-manual-repair',
    'production-mongo-backup.yml': 'delivery-production-data-safety',
    'production-rollback.yml': 'delivery-rollback',
    'production-target-smoke.yml': 'delivery-observability',
    'production-api-alias.yml': 'infra-production-edge',
    'r2-assets-infra.yml': 'infra-assets',
    'staging-ai-worker.yml': 'delivery-accreditation',
    'star-adventures-four-view-r2-copy.yml': 'infra-assets-integrity',
    'staging-deploy.yml': 'delivery-staging',
    'staging-deploy-continuity.yml': 'delivery-staging-resilience',
    'staging-pawn-slug-visual.yml': 'visual-staging-evidence',
    'staging-pvp-compositor-ab.yml': 'performance-diagnostics',
    'staging-preview.yml': 'delivery-preview',
    'synthetic-health.yml': 'observability',
    'weekly-actions-hygiene.yml': 'actions-maintenance',
    'war-room-r2-cache-observer.yml': 'performance-diagnostics',
    'war-room-r2-cache-rule.yml': 'infra-assets',
    'war-room-blender-art.yml': 'art-generation',
    'war-room-v3-blender-art.yml': 'art-generation',
    'war-room-v4-blender-art.yml': 'art-generation',
    'war-room-published-geometry.yml': 'performance-diagnostics',
    'war-room-v3-r2-pin.yml': 'infra-assets-integrity',
    'war-room-v4-r2-pin.yml': 'infra-assets-integrity',
}

BUDGETS = (
    Budget('.github/workflows/production-promote.yml', 35200),
    Budget('.github/workflows/cicd.yml', 19454),
    # Deliberate +448-byte allowance: rc=87 supersession now fails closed for accreditation without a false deploy failure.
    Budget('.github/workflows/staging-deploy.yml', 18240),
    Budget('.github/workflows/oci-resend-bootstrap.yml', 4601),
    Budget('.github/workflows/staging-deploy-continuity.yml', 7390),
    Budget('.github/workflows/staging-pawn-slug-visual.yml', 3919),
    Budget('.github/workflows/staging-pvp-compositor-ab.yml', 8450),
    Budget('.github/workflows/staging-ai-worker.yml', 7227),
    Budget('.github/workflows/cloudflare-prometheus-exporter.yml', 5964),
    Budget('.github/workflows/oci-readiness.yml', 2840),
    # The only remaining App visual gate belongs to Chess Studio itself.
    Budget('.github/workflows/app-visual-artifact.yml', 1500),
)


# Incident 2026-12-10: the legacy nested DNS name failed TLS while the
# synthetic monitor observed the healthy flat alias. Keep public consumers
# and monitors pinned to one explicit contract; JWT issuers are independent.
PRODUCTION_API = 'https://chess-studio-api.shadowops.dpdns.org/api'
PRODUCTION_BUILD_WORKFLOWS = (
    'production-promote.yml', 'production-rollback.yml',
    'production-frontend-watchdog.yml',
)
PRODUCTION_MONITOR_WORKFLOWS = (
    'production-target-smoke.yml', 'synthetic-health.yml',
)


def production_endpoint_errors(root: Path) -> list[str]:
    errors: list[str] = []
    directory = root / '.github' / 'workflows'
    for name in PRODUCTION_BUILD_WORKFLOWS + PRODUCTION_MONITOR_WORKFLOWS:
        path = directory / name
        key = 'PRODUCTION_API_URL' if name in PRODUCTION_BUILD_WORKFLOWS else 'CHESS_SYNTHETIC_BASE_URL'
        if not path.is_file():
            errors.append(f'{name}: missing production endpoint consumer')
            continue
        lines = [line.strip() for line in path.read_text(encoding='utf-8').splitlines()]
        values = [line.partition(':')[2].strip() for line in lines if line.startswith(key + ':')]
        if values != [PRODUCTION_API]:
            errors.append(f'{name}: {key} must be exactly {PRODUCTION_API}, without overrides')
        if name in PRODUCTION_BUILD_WORKFLOWS:
            build = [line for line in lines if line.startswith('VITE_API_URL:')]
            if build != ['VITE_API_URL: ${{ env.PRODUCTION_API_URL }}']:
                errors.append(f'{name}: frontend build must use the canonical production API')
    return errors


def production_repair_boundary_errors(root: Path) -> list[str]:
    directory = root / '.github' / 'workflows'
    repair = (directory / 'production-frontend-watchdog.yml').read_text(encoding='utf-8')
    synthetic = (directory / 'synthetic-health.yml').read_text(encoding='utf-8')
    errors = []
    triggers = repair.split('on:\n', 1)[-1].split('\npermissions:', 1)[0]
    if any(line.startswith('  ') and not line.startswith('    ') and
           line.strip() != 'workflow_dispatch:' for line in triggers.splitlines()):
        errors.append('production frontend repair must be workflow_dispatch only')
    if '  workflow_dispatch:' not in triggers:
        errors.append('production frontend manual repair is missing')
    prefix, _, privileged = repair.partition('\n  watchdog:\n')
    required = ("github.event_name == 'workflow_dispatch'",
                "github.repository == 'evilsysadmin/chess-studio'",
                "github.ref == 'refs/heads/main'", "inputs.force_repair == true")
    if not privileged or not all(item in privileged.split('\n    runs-on:', 1)[0] for item in required):
        errors.append('production repair must require explicit protected-main consent')
    if 'secrets.' in prefix or 'pages deploy' in prefix or 'cloudflare_production_pages.py' in prefix:
        errors.append('manual health must not have Cloudflare mutation capability')
    if 'group: chess-studio-production-promote' not in repair:
        errors.append('production repair must serialize with promotion')
    _, _, frontend = synthetic.partition('\n  frontend:\n')
    frontend = frontend.split('\n  probe:\n', 1)[0]
    if (not frontend or 'production_frontend_health.py --self-test' not in frontend
            or '--base-url https://chess-studio.shadowops.dpdns.org --attempts 2 --poll-seconds 3' not in frontend
            or 'secrets.' in frontend or 'needs:' in frontend):
        errors.append('independent secret-free frontend probe is required')
    if ('workflow_run:' not in synthetic or 'Production · frontend watchdog' not in synthetic
            or "github.event.workflow_run.event == 'workflow_dispatch'" not in synthetic
            or 'pages deploy' in synthetic or 'cloudflare_production_pages.py' in synthetic
            or 'cron:' not in synthetic):
        errors.append('synthetic must keep periodic and post-repair observation without deploys')
    target = (directory / 'production-target-smoke.yml').read_text(encoding='utf-8')
    _, _, pr = target.partition('\n  pr-contract:\n')
    pr = pr.split('\n  smoke:\n', 1)[0]
    if (not pr or "if: github.event_name == 'pull_request'" not in pr
            or 'secrets.' in pr or 'export-synthetic-invite' in pr
            or 'oci_production_tunnel.py status' in pr
            or 'oci_production_tunnel.py --self-test' not in pr
            or 'pvp_public_transport_probe.py --self-test' not in pr):
        errors.append('production target PR contracts must be unprivileged')
    for job in ('smoke', 'browser-login'):
        _, _, section = target.partition(f'\n  {job}:\n')
        guard = section.split('\n    runs-on:', 1)[0]
        if not all(token in guard for token in (
            "github.repository == 'evilsysadmin/chess-studio'",
            "github.ref == 'refs/heads/main'",
            "github.event.workflow_run.conclusion == 'success'",
            "github.event.workflow_run.head_repository.full_name == github.repository",
            "github.event.workflow_run.head_branch == 'main'",
            "github.event.workflow_run.event == 'schedule'",
            "github.event.workflow_run.event == 'workflow_dispatch'",
        )) or "github.event_name != 'pull_request'" in guard:
            errors.append(f'production target {job} must require trusted main events')
    return errors


def workflow_names(root: Path) -> set[str]:
    directory = root / '.github' / 'workflows'
    if not directory.is_dir():
        raise FileNotFoundError('missing workflow directory: .github/workflows')
    return {path.name for path in directory.glob('*.yml') if path.is_file()}


def inventory_drift(root: Path, inventory: dict[str, str] = INVENTORY) -> tuple[list[str], list[str]]:
    actual = workflow_names(root)
    expected = set(inventory)
    return sorted(actual - expected), sorted(expected - actual)


def documentation_drift(root: Path, inventory: dict[str, str] = INVENTORY) -> list[str]:
    readme = root / '.github' / 'workflows' / 'README.md'
    if not readme.is_file():
        raise FileNotFoundError('missing workflow operating map: .github/workflows/README.md')
    text = readme.read_text(encoding='utf-8')
    return sorted(name for name in inventory if f'`{name}`' not in text)


def budget_rows(root: Path, budgets: tuple[Budget, ...] = BUDGETS) -> list[tuple[Budget, int]]:
    rows: list[tuple[Budget, int]] = []
    for budget in budgets:
        target = root / budget.path
        if not target.is_file():
            raise FileNotFoundError(f'missing workflow: {budget.path}')
        rows.append((budget, target.stat().st_size))
    return rows


def budget_errors(rows: list[tuple[Budget, int]]) -> list[str]:
    return [
        f'{budget.path}: {size} bytes exceeds ratchet {budget.max_bytes} by {size - budget.max_bytes}'
        for budget, size in rows
        if size > budget.max_bytes
    ]


def render(inventory: dict[str, str], rows: list[tuple[Budget, int]]) -> str:
    lines = [
        '### Workflow ownership inventory',
        '',
        '| Workflow | Domain |',
        '| --- | --- |',
    ]
    for name, domain in sorted(inventory.items()):
        lines.append(f'| `{name}` | `{domain}` |')

    lines.extend([
        '',
        '### Workflow debt ratchet',
        '',
        '| Workflow | Bytes | Budget | Delta |',
        '| --- | ---: | ---: | ---: |',
    ])
    for budget, size in rows:
        lines.append(f'| `{budget.path}` | {size} | {budget.max_bytes} | {size - budget.max_bytes:+d} |')
    return '\n'.join(lines) + '\n'


def self_test() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        workflow_dir = root / '.github' / 'workflows'
        workflow_dir.mkdir(parents=True)
        (workflow_dir / 'a.yml').write_bytes(b'123')
        (workflow_dir / 'b.yml').write_bytes(b'123456')

        inventory = {'a.yml': 'quality', 'b.yml': 'delivery'}
        (workflow_dir / 'README.md').write_text(
            '| `a.yml` | quality |\n| `b.yml` | delivery |\n',
            encoding='utf-8',
        )
        budgets = (
            Budget('.github/workflows/a.yml', 3),
            Budget('.github/workflows/b.yml', 5),
        )
        assert inventory_drift(root, inventory) == ([], [])
        assert documentation_drift(root, inventory) == []
        rows = budget_rows(root, budgets)
        assert rows[0][1] == 3 and rows[1][1] == 6
        assert budget_errors(rows) == [
            '.github/workflows/b.yml: 6 bytes exceeds ratchet 5 by 1'
        ]
        report = render(inventory, rows)
        assert '`a.yml` | `quality`' in report
        assert '| 6 | 5 | +1 |' in report

        (workflow_dir / 'rogue.yml').write_text('name: rogue\n', encoding='utf-8')
        assert inventory_drift(root, inventory) == (['rogue.yml'], [])
        (workflow_dir / 'README.md').write_text('| `a.yml` | quality |\n', encoding='utf-8')
        assert documentation_drift(root, inventory) == ['b.yml']
        (workflow_dir / 'rogue.yml').unlink()
        (workflow_dir / 'b.yml').unlink()
        assert inventory_drift(root, inventory) == ([], ['b.yml'])

        for name in PRODUCTION_BUILD_WORKFLOWS:
            (workflow_dir / name).write_text(
                f'  PRODUCTION_API_URL: {PRODUCTION_API}\n'
                '  VITE_API_URL: ${{ env.PRODUCTION_API_URL }}\n', encoding='utf-8')
        for name in PRODUCTION_MONITOR_WORKFLOWS:
            (workflow_dir / name).write_text(
                f'  CHESS_SYNTHETIC_BASE_URL: {PRODUCTION_API}\n', encoding='utf-8')
        assert production_endpoint_errors(root) == []
        (workflow_dir / PRODUCTION_MONITOR_WORKFLOWS[0]).write_text(
            '  CHESS_SYNTHETIC_BASE_URL: https://wrong.example/api\n', encoding='utf-8')
        assert len(production_endpoint_errors(root)) == 1
        (workflow_dir / PRODUCTION_BUILD_WORKFLOWS[0]).unlink()
        assert len(production_endpoint_errors(root)) == 2

        try:
            budget_rows(root, (Budget('.github/workflows/missing.yml', 1),))
        except FileNotFoundError as exc:
            assert 'missing workflow' in str(exc)
        else:
            raise AssertionError('missing budgeted workflows must fail closed')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', default='.', help='repository root')
    parser.add_argument('--self-test', action='store_true')
    args = parser.parse_args(argv)

    if args.self_test:
        self_test()
        print('workflow debt self-test: OK')
        return 0

    root = Path(args.root).resolve()
    try:
        unknown, missing = inventory_drift(root)
        undocumented = documentation_drift(root)
        rows = budget_rows(root)
    except FileNotFoundError as exc:
        print(f'::error::{exc}', file=sys.stderr)
        return 2

    report = render(INVENTORY, rows)
    print(report, end='')
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with Path(summary).open('a', encoding='utf-8') as fh:
            fh.write(report)

    errors: list[str] = []
    if unknown:
        errors.append(
            'Unowned workflows: ' + ', '.join(unknown) +
            '. Add each workflow to INVENTORY with an explicit domain before merging.'
        )
    if missing:
        errors.append(
            'Stale workflow inventory entries: ' + ', '.join(missing) +
            '. Remove inventory entries when workflows are retired.'
        )
    if undocumented:
        errors.append(
            'Undocumented workflows: ' + ', '.join(undocumented) +
            '. Every owned workflow must appear in .github/workflows/README.md.'
        )
    errors.extend(budget_errors(rows))
    errors.extend(production_endpoint_errors(root))
    errors.extend(production_repair_boundary_errors(root))

    for error in errors:
        print(f'::error::{error}', file=sys.stderr)
    if errors:
        if any('exceeds ratchet' in error for error in errors):
            print(
                'Reduce the workflow or deliberately lower a ratchet after an extraction; '
                'do not raise it to make CI green.',
                file=sys.stderr,
            )
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
