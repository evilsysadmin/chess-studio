# 2026-12-10 — Production login TLS incident

Status: service restored; user confirmed real browser login after recovery.
Times UTC. Impact: browser login unavailable through the legacy nested public API host. The flat OCI API alias and backend remained reachable; the incident start time and total affected population are unknown.

## Evidence and timeline

- 22:07: operator L14 curl: legacy `api.chess-studio.shadowops.dpdns.org` TLS handshake failure; flat `chess-studio-api.shadowops.dpdns.org/api/health` HTTP 200.
- PR #6352 aligned promotion, rollback and watchdog public API URLs. The watchdog resolved the deployed backend SHA and passed readiness, but its Python urllib login OPTIONS probe returned 403; publication stopped.
- 22:19: L14 curl login OPTIONS returned 200, canonical ACAO, POST and required headers via Go. The exact reason for the earlier 403 is not established.
- PR #6354 used curl for the same preflight while retaining fail-closed checks. [Watchdog run 48661473813](https://github.com/evilsysadmin/chess-studio/actions/runs/48661473813) passed readiness, CORS, exact-SHA rebuild, Pages publication, cache purge and public artifact verification at approximately 22:22.
- The operator then confirmed working browser login. Backend SHA preserved: `692d006eaf96623eea6efd7bc2fd901048b55468`. No backend, database, DNS, issuer, credential or WAF changes were made by the recovery watchdog.

## Cause and detection gap

The production frontend build, rollback and self-heal were configured for a TLS-failing legacy hostname while synthetic monitoring had migrated to the healthy flat alias. A healthy synthetic response therefore did not establish that the browser's actual API was reachable. Certificate coverage is a likely explanation for the handshake failure, not independently proven here.

## Prevention

- Pin the production consumer/monitor URLs in the required workflow contract; reject endpoint overrides and divergent Vite build inputs.
- Trigger authenticated production synthetic checks after successful push/manual watchdog runs without adding traffic for scheduled no-ops. Keep the existing periodic checks.
- Preserve the exact canonical browser origin, fail-closed login preflight and immutable SHA repair gates.
- Follow-up: browser-driven automated production login with a disposable identity and reliable cleanup; do not describe the API synthetic as browser E2E. Add actual published-client endpoint attestation independently of source configuration.
- Do not globally replace the legacy hostname: signed issuer and historical DNS custody are separate contracts.

Recovery proof is the successful watchdog plus operator-confirmed login; preventive CI and ongoing monitoring must be checked separately.
