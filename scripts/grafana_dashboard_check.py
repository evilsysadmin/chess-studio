#!/usr/bin/env python3
"""Static contract for Grafana dashboards, API publishing and Tempo tracing."""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORTABLE_LOGS = ROOT / "ops" / "grafana" / "chess-studio-logs.json"
INFRA = ROOT / "infra" / "grafana"
WORKFLOW = ROOT / ".github" / "workflows" / "grafana-dashboards.yml"
PUBLISHER = ROOT / "scripts" / "grafana_publish.py"
LIVE_CHECK = ROOT / "scripts" / "grafana_live_check.py"
LIVE_WORKFLOW = ROOT / ".github" / "workflows" / "observability-live.yml"
EXPORTER_WORKFLOW = ROOT / ".github" / "workflows" / "cloudflare-prometheus-exporter.yml"
EXPORTER_CONFIG = ROOT / "scripts" / "cloudflare_exporter_config.py"
EXPORTER_HEALTH = ROOT / "scripts" / "cloudflare_exporter_health.py"
ALLOY_EXAMPLE = INFRA / "alloy" / "cloudflare-exporter.alloy.example"
BILLING_WORKFLOW = ROOT / ".github" / "workflows" / "billing-cost-export.yml"
BILLING_EXPORTER = ROOT / "scripts" / "billing_cost_export.py"


def fail(message: str) -> None:
    raise SystemExit(f"grafana-dashboard-check FAIL · {message}")


def load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        fail(f"{path.relative_to(ROOT)} JSON inválido: {exc}")


def main() -> int:
    portable = load_json(PORTABLE_LOGS)
    if portable.get("uid") != "chess-studio-logs":
        fail("UID estable ausente en dashboard portable de logs")
    portable_raw = PORTABLE_LOGS.read_text(encoding="utf-8")
    if 'chess-studio-backend-go' not in portable_raw:
        fail("dashboard portable debe seleccionar el backend Go canónico")
    panels = portable.get("panels") or []
    titles = {str(row.get("title") or "") for row in panels}
    required_titles = {"404 accionables · request_path", "5xx por ruta", "p95 por ruta · top 10", "Errores recientes · correlación", "Errores CI / synthetic · aislados", "Frontend telemetry · 15 min", "Frontend telemetry · flujo reciente", "Auth IP bans · 1 h", "Biggest offenders · 401/403", "Tráfico legítimo por país · hits"}
    missing = sorted(required_titles - titles)
    if missing:
        fail(f"faltan paneles accionables: {', '.join(missing)}")
    expressions = "\n".join(str(target.get("expr") or "") for panel in panels for target in (panel.get("targets") or []))
    for token in ("request_path", "request_id", "status = 404", "status >= 500", "duration_ms", "client_release", "frontend_telemetry", "auth_ip_ban_activated", "client_ip", 'status=~"401|403"', 'status=~"2..|3.."', 'username != ""', "client_country", "sum by (client_country) (count_over_time", 'route!~"/api/(ready|health|release|internal/.*)"'):
        if token not in expressions:
            fail(f"las queries no cubren {token}")
    inputs = portable.get("__inputs") or []
    if not any(row.get("name") == "DS_LOKI" and row.get("pluginId") == "loki" for row in inputs):
        fail("el dashboard portable debe seguir siendo importable contra cualquier datasource Loki")

    required_dashboards = {
        "chess-studio-overview.json": "chess-studio-api-overview",
        "chess-studio-logs.json": "chess-studio-logs",
        "chess-studio-log-explorer.json": "chess-studio-log-explorer",
        "chess-studio-traces.json": "chess-studio-traces",
        "chess-studio-edge.json": "chess-studio-edge",
        "chess-studio-security.json": "chess-studio-security",
        "chess-studio-oci-host.json": "chess-studio-oci-host",
    }
    for filename, uid in required_dashboards.items():
        path = INFRA / "dashboards" / filename
        raw = path.read_text(encoding="utf-8") if path.exists() else ""
        data = load_json(path) if raw else fail(f"falta {path.relative_to(ROOT)}")
        if data.get("uid") != uid:
            fail(f"{filename}: UID esperado {uid}")
    logs_data = load_json(INFRA / "dashboards" / "chess-studio-logs.json")
    logs_raw = (INFRA / "dashboards" / "chess-studio-logs.json").read_text(encoding="utf-8")
    for token in (
        'production : {service_name=\\"chess-studio-backend-go\\"}',
        'staging : {service_name=\\"chess-studio-backend-staging-go\\"}',
        '{service_name=~\\"chess-studio-backend(-staging)?-go\\"}',
    ):
        if token not in logs_raw:
            fail(f"logs dashboard no usa OTLP canónico por entorno: {token}")
    if 'staging OCI stdout :' in logs_raw:
        fail("logs dashboard no debe usar stdout OCI como fuente canónica")
    logs_titles = {str(row.get("title") or "") for row in (logs_data.get("panels") or [])}
    for required_logs_title in ("Biggest offenders · 401/403", "Tráfico legítimo por país · hits", "Errores CI / synthetic · aislados"):
        if required_logs_title not in logs_titles:
            fail(f"logs dashboard perdió panel: {required_logs_title}")
    logs_exprs = "\n".join(
        str(target.get("expr") or "")
        for panel in (logs_data.get("panels") or [])
        for target in (panel.get("targets") or [])
    )
    for token in ('status=~"401|403"', "client_ip", 'status=~"2..|3.."', 'username != ""', "client_country", "sum by (client_country) (count_over_time", 'username!~"ci_smoke_[0-9a-f]{16}"', 'username=~"ci_smoke_[0-9a-f]{16}"', 'synthetic_source=~"staging-(smoke-cleanup|browser-smoke)"', 'route!~"/api/(ready|health|release|internal/.*)"'):
        if token not in logs_exprs:
            fail(f"logs dashboard perdió señal accionable: {token}")

    explorer_data = load_json(INFRA / "dashboards" / "chess-studio-log-explorer.json")
    explorer_variables = {str(row.get("name") or "") for row in ((explorer_data.get("templating") or {}).get("list") or [])}
    required_explorer_variables = {"selector", "event", "status", "method", "route", "path", "release", "request_id", "trace_id", "text"}
    missing_explorer_variables = sorted(required_explorer_variables - explorer_variables)
    if missing_explorer_variables:
        fail(f"log explorer perdió filtros: {', '.join(missing_explorer_variables)}")
    explorer_exprs = "\n".join(
        str(target.get("expr") or "")
        for panel in (explorer_data.get("panels") or [])
        for target in (panel.get("targets") or [])
    )
    explorer_titles = {str(row.get("title") or "") for row in (explorer_data.get("panels") or [])}
    if "Biggest offenders · 401/403" not in explorer_titles:
        fail("log explorer perdió ranking 401/403")
    for token in ('status=~"401|403"', "client_ip"):
        if token not in explorer_exprs:
            fail(f"log explorer perdió query de offenders: {token}")
    explorer_raw = (INFRA / "dashboards" / "chess-studio-log-explorer.json").read_text(encoding="utf-8")
    for token in (
        'production OCI stdout : {service_name=',
        'staging OCI stdout : {service_name=',
        'chess-studio-oci-backend-production-stdout',
        'chess-studio-oci-backend-staging-stdout',
        'Raw logs · texto/regex',
        'auth_login_failed : auth_login_failed',
        'auth_ip_ban_activated : auth_ip_ban_activated',
        'auth_login_identity_ban_activated : auth_login_identity_ban_activated',
        '401 login · bot forensics',
        'username_attempted',
        'password_fingerprint',
        'password_length',
        'password_classes',
        'user_agent',
    ):
        if token not in explorer_raw:
            fail(f"log explorer no expone OCI stdout/auth forensics: {token}")
    if '{{.password}}' in explorer_raw:
        fail("log explorer no debe renderizar contraseñas")
    for token in ('request_id=~"$request_id"', 'trace_id=~"$trace_id"', 'client_release=~"$release"', 'request_path=~"$path"', 'route=~"$route"', '|~ "$text"'):
        if token not in explorer_exprs:
            fail(f"log explorer no aplica {token}")
    if '$selector' in explorer_exprs:
        fail("log explorer no debe interpolar un selector LogQL sin formato raw")
    if '${selector:raw}' not in explorer_exprs:
        fail("log explorer debe interpolar selector LogQL con ${selector:raw}")
    oci_host_dash = (INFRA / "dashboards" / "chess-studio-oci-host.json").read_text(encoding="utf-8")
    for token in (
        'chess-studio-oci-host',
        'deployment_environment',
        '"label": "Entorno OCI"',
        '"query": "staging"',
        'node_cpu_seconds_total',
        'node_memory_MemAvailable_bytes',
        'node_load1',
        'node_disk_read_bytes_total',
        'node_network_receive_bytes_total',
        'node_network_receive_errs_total',
        'node_network_receive_drop_total',
    ):
        if token not in oci_host_dash:
            fail(f"dashboard OCI host no cubre {token}")

    if '"query": "production,staging"' in oci_host_dash:
        fail("dashboard OCI host no debe ofrecer production mientras el collector físico sea sólo staging")

    trace_dash = (INFRA / "dashboards" / "chess-studio-traces.json").read_text(encoding="utf-8")
    for token in ('traceql', 'chess-studio-backend-go', '${traces_datasource_uid}', 'trace_id', 'trace_sampled'):
        if token not in trace_dash:
            fail(f"dashboard Tempo no cubre {token}")
    for token in ('chess-studio-backend-staging-go', 'backend_service', '"label": "Entorno"', 'production : chess-studio-backend-go', 'staging : chess-studio-backend-staging-go'):
        if token not in trace_dash:
            fail(f"dashboard Tempo no permite separar producción/staging: {token}")

    edge_path = INFRA / "dashboards" / "chess-studio-edge.json"
    edge_dash = edge_path.read_text(encoding="utf-8")
    edge_data = load_json(edge_path)
    edge_titles = {str(row.get("title") or "") for row in (edge_data.get("panels") or [])}
    required_edge_titles = {
        "Exporter Cloudflare · up",
        "Zonas Free · analytics omitidas",
        "Exporter errors · 1 h",
        "Workers · requests/s",
        "Workers · errors/s",
        "Certificados · estado",
    }
    missing_edge_titles = sorted(required_edge_titles - edge_titles)
    if missing_edge_titles:
        fail(f"dashboard Cloudflare Free perdió paneles: {', '.join(missing_edge_titles)}")
    edge_exprs = "\n".join(
        str(target.get("expr") or "")
        for panel in (edge_data.get("panels") or [])
        for target in (panel.get("targets") or [])
    )
    allowed_cloudflare_metrics = {
        "cloudflare_exporter_up",
        "cloudflare_exporter_errors_total",
        "cloudflare_zones_skipped_free_tier",
        "cloudflare_worker_requests_total",
        "cloudflare_worker_errors_total",
        "cloudflare_zone_certificate_validation_status",
    }
    used_cloudflare_metrics = set(re.findall(r"\\bcloudflare_[A-Za-z0-9_]+\\b", edge_exprs))
    forbidden_cloudflare_metrics = sorted(used_cloudflare_metrics - allowed_cloudflare_metrics)
    if forbidden_cloudflare_metrics:
        fail(
            "dashboard Cloudflare Free usa métricas fuera de allowlist: "
            + ", ".join(forbidden_cloudflare_metrics)
        )
    for token in ('${metrics_datasource_uid}', *sorted(allowed_cloudflare_metrics)):
        if token not in edge_dash and token not in edge_exprs:
            fail(f"dashboard Cloudflare Free no cubre {token}")

    security_path = INFRA / "dashboards" / "chess-studio-security.json"
    security_raw = security_path.read_text(encoding="utf-8")
    security_data = load_json(security_path)
    security_titles = {str(row.get("title") or "") for row in (security_data.get("panels") or [])}
    required_security_titles = {
        "Auth IP bans · 15 min",
        "Auth identity blocks · 15 min",
        "Requests backend · 15 min",
        "Presión backend · requests/s vs baseline 1 h",
        "Tráfico chungo por IP · hits",
        "IPs ofensivas únicas · por país",
        "Auth forensics reciente · sin contraseñas",
    }
    missing_security_titles = sorted(required_security_titles - security_titles)
    if missing_security_titles:
        fail(f"dashboard Security perdió paneles: {', '.join(missing_security_titles)}")
    security_exprs = "\n".join(
        str(target.get("expr") or "")
        for panel in (security_data.get("panels") or [])
        for target in (panel.get("targets") or [])
    )
    for token in (
        '${metrics_datasource_uid}',
        '${logs_datasource_uid}',
        'auth_ip_ban_activated',
        'auth_login_identity_ban_activated',
        'auth_login_failed',
        'status=~"401|403|429"',
        '${backend_service:raw}',
        'chess_studio_http_server_requests_total',
        'client_ip',
        'synthetic_source!~"staging-(smoke-cleanup|browser-smoke)"',
        'user_agent!="chess-studio-staging-smoke-cleanup/2"',
        'username_attempted!~"ci_smoke_[0-9a-f]{16}"',
        'client_country',
        'count by (client_country) (sum by (client_country, client_ip)',
    ):
        if token not in security_raw and token not in security_exprs:
            fail(f"dashboard Security no cubre {token}")
    for forbidden_security_expr in (
        'cloudflare_',
        '${selector:raw}',
    ):
        if forbidden_security_expr in security_exprs:
            fail(f"dashboard Security usa telemetría engañosa/legacy: {forbidden_security_expr}")
    legit_panel = next(
        (row for row in (logs_data.get("panels") or []) if row.get("title") == "Tráfico legítimo por país · hits"),
        None,
    )
    if not legit_panel:
        fail("logs dashboard perdió panel geográfico de tráfico legítimo")
    if legit_panel.get("type") != "table":
        fail("tráfico legítimo por país debe usar tabla con gauge por fila para mostrar siempre país + hits")
    legit_transforms = legit_panel.get("transformations") or []
    if not any(
        row.get("id") == "labelsToFields" and (row.get("options") or {}).get("mode") == "columns"
        for row in legit_transforms
    ):
        fail("tráfico legítimo por país debe materializar client_country como columna")
    organize = next((row for row in legit_transforms if row.get("id") == "organize"), None)
    rename = ((organize or {}).get("options") or {}).get("renameByName") or {}
    if rename.get("client_country") != "País" or (
        rename.get("Value") != "Hits" and rename.get("Value #A") != "Hits"
    ):
        fail("tráfico legítimo por país debe exponer columnas País + Hits")
    legit_overrides = (legit_panel.get("fieldConfig") or {}).get("overrides") or []
    hits_override = next(
        (
            row for row in legit_overrides
            if ((row.get("matcher") or {}).get("id") == "byName"
                and (row.get("matcher") or {}).get("options") == "Hits")
        ),
        None,
    )
    hits_props = {
        row.get("id"): row.get("value")
        for row in ((hits_override or {}).get("properties") or [])
    }
    hit_cell = hits_props.get("custom.cellOptions") or {}
    if hit_cell.get("type") != "gauge" or hit_cell.get("valueDisplayMode") != "text":
        fail("columna Hits debe renderizar barra horizontal con número visible")

    hostile_panel = next(
        (row for row in (security_data.get("panels") or []) if row.get("title") == "Tráfico chungo por IP · hits"),
        None,
    )
    if not hostile_panel:
        fail("dashboard Security perdió tabla de hits por IP")
    if hostile_panel.get("type") != "table":
        fail("tráfico chungo por IP debe renderizarse como tabla")
    hostile_exprs = "\n".join(
        str(target.get("expr") or "") for target in (hostile_panel.get("targets") or [])
    )
    for token in (
        "auth_login_failed",
        "sum by (client_ip)",
        'client_ip != ""',
        'synthetic_source!~"staging-(smoke-cleanup|browser-smoke)"',
        'username_attempted!~"ci_smoke_[0-9a-f]{16}"',
    ):
        if token not in hostile_exprs:
            fail(f"tráfico chungo por IP perdió filtro/señal: {token}")
    hostile_transformations = hostile_panel.get("transformations") or []
    if not hostile_transformations or hostile_transformations[0].get("id") != "labelsToFields":
        fail("tráfico chungo por IP debe materializar client_ip como columna")
    hostile_organize = next(
        (row for row in hostile_transformations if row.get("id") == "organize"),
        None,
    )
    hostile_rename = ((hostile_organize or {}).get("options") or {}).get("renameByName") or {}
    if hostile_rename.get("client_ip") != "IP" or (
        hostile_rename.get("Value") != "Hits" and hostile_rename.get("Value #A") != "Hits"
    ):
        fail("tráfico chungo por IP debe exponer columnas IP + Hits")
    hostile_overrides = (hostile_panel.get("fieldConfig") or {}).get("overrides") or []
    hostile_hits_override = next(
        (
            row for row in hostile_overrides
            if ((row.get("matcher") or {}).get("id") == "byName"
                and (row.get("matcher") or {}).get("options") == "Hits")
        ),
        None,
    )
    hostile_hits_props = {
        row.get("id"): row.get("value")
        for row in ((hostile_hits_override or {}).get("properties") or [])
    }
    hostile_hit_cell = hostile_hits_props.get("custom.cellOptions") or {}
    if hostile_hit_cell.get("type") != "gauge" or hostile_hit_cell.get("valueDisplayMode") != "text":
        fail("Security Hits debe renderizar barra horizontal con número visible")

    security_panel = next(
        (row for row in (security_data.get("panels") or []) if row.get("title") == "IPs ofensivas únicas · por país"),
        None,
    )
    if not security_panel:
        fail("dashboard perdió panel geográfico: IPs ofensivas únicas · por país")
    if security_panel.get("type") != "bargauge":
        fail("panel geográfico Security debe seguir siendo bargauge horizontal")
    security_options = security_panel.get("options") or {}
    if security_options.get("orientation") != "horizontal" or security_options.get("showUnfilled") is not False:
        fail("panel geográfico Security perdió presentación compacta horizontal")
    security_defaults = (security_panel.get("fieldConfig") or {}).get("defaults") or {}
    if (security_defaults.get("color") or {}).get("mode") != "palette-classic":
        fail("panel geográfico Security perdió paleta por país")

    if '{{.password}}' in security_raw:
        fail("dashboard Security no debe renderizar contraseñas")

    if (INFRA / "terraform").exists():
        fail("Grafana dashboards no deben volver a Terraform/state/import/apply; usa scripts/grafana_publish.py")

    workflow = WORKFLOW.read_text(encoding="utf-8") if WORKFLOW.exists() else ""
    for token in (
        'infra/grafana/dashboards/**',
        'scripts/grafana_publish.py',
        'GRAFANA_URL',
        'GRAFANA_AUTH',
        'GRAFANA_METRICS_DATASOURCE_UID',
        'GRAFANA_LOGS_DATASOURCE_UID',
        'GRAFANA_TRACES_DATASOURCE_UID',
        'grafanacloud-prom',
        'grafanacloud-logs',
        'grafanacloud-traces',
        'python3 -S scripts/grafana_publish.py --self-test',
        'python3 -S scripts/grafana_publish.py',
        'ubuntu-24.04',
    ):
        if token not in workflow:
            fail(f"workflow Grafana incompleto: {token}")
    for forbidden in ('terraform ', 'hashicorp/setup-terraform', 'infra/grafana/terraform', 'ubuntu-latest'):
        if forbidden in workflow:
            fail(f"workflow Grafana resucita plumbing innecesario: {forbidden}")

    live_check = LIVE_CHECK.read_text(encoding="utf-8") if LIVE_CHECK.exists() else ""
    live_workflow = LIVE_WORKFLOW.read_text(encoding="utf-8") if LIVE_WORKFLOW.exists() else ""
    for token in (
        '/api/datasources/proxy/uid/',
        'api.get_list("/api/datasources")',
        '"oci_host_staging"',
        'deployment_environment="staging"',
        'service_version=~".+"',
        '/loki/api/v1/query',
        '/api/search',
        'chess-studio-oci-host',
        'backend_production_metrics',
        'backend_production_logs',
        'backend_production_traces',
        'backend_staging_metrics',
        'backend_staging_logs',
        'loki_service_inventory',
        'oci_otlp_direct_log_probe',
        'chess-studio-oci-log-probe-staging',
        'oci_filelog_probe',
        'oci_backend_stdout_logs',
        'oci_backend_production_stdout_logs',
        'chess-studio-oci-backend-staging-stdout',
        'chess-studio-oci-backend-production-stdout',
        'EXPECTED_STAGING_SHA',
        'log_explorer_default_query',
        '| json | __error__=""',
        'backend_staging_traces',
        'backend_production_environment_isolation',
        'backend_staging_environment_isolation',
        'host_node_inventory',
        'backend_5xx_percent',
        'backend_staging_5xx_percent',
        'backend_p95_ms',
        'backend_staging_p95_ms',
        'oci_host_ram_percent',
        'http_route!="/api/ready"',
        'GRAFANA_SLO_MAX_5XX_PERCENT',
        '--self-test',
    ):
        if token not in live_check:
            fail(f"live check Grafana incompleto: {token}")
    for token in (
        "cron: '41 * * * *'",
        'GRAFANA_URL',
        'GRAFANA_AUTH',
        'GRAFANA_METRICS_DATASOURCE_UID',
        'GRAFANA_LOGS_DATASOURCE_UID',
        'GRAFANA_TRACES_DATASOURCE_UID',
        'GRAFANA_SLO_MAX_5XX_PERCENT',
        'GRAFANA_SLO_MAX_P95_MS',
        'GRAFANA_SLO_MAX_HOST_RAM_PERCENT',
        'GRAFANA_SLO_MIN_REQUESTS_15M',
        'STAGING_API_URL',
        'github.event.workflow_run.head_sha',
        'ref: ${{ github.event_name == \'workflow_run\' && github.event.workflow_run.head_sha || github.sha }}',
        'python3 -S scripts/grafana_live_check.py --self-test',
        'workflows: ["Observability · Grafana dashboards"]',
        'Warm production + staging telemetry',
        'chess-studio-api.shadowops.dpdns.org/api/ready',
        'chess-studio-api-staging.shadowops.dpdns.org/api/ready',
        'chess-studio-api-staging.shadowops.dpdns.org/api/release',
        'python3 -S scripts/grafana_live_check.py',
    ):
        if token not in live_workflow:
            fail(f"workflow live Grafana incompleto: {token}")
    live_job = live_workflow.split("\n  verify:\n", 1)[1]
    guard = live_job.split("\n    runs-on:", 1)[0]
    for token in (
        "github.repository == 'evilsysadmin/chess-studio'",
        "github.ref == 'refs/heads/main'",
        "github.event.workflow_run.conclusion == 'success'",
        "github.event.workflow_run.head_repository.full_name == github.repository",
        "github.event.workflow_run.head_branch == 'main'",
        "(github.event.workflow_run.event == 'push' || github.event.workflow_run.event == 'workflow_dispatch')",
    ):
        if token not in guard:
            fail(f"workflow live Grafana: origen privilegiado no protegido: {token}")
    for token in ("persist-credentials: false",
                  "sparse-checkout: /scripts/grafana_live_check.py",
                  "sparse-checkout-cone-mode: false"):
        if live_workflow.count(token) != 2:
            fail(f"workflow live Grafana: checkout mínimo incompleto: {token}")
    if "github.event.workflow_run.event == 'pull_request'" in guard:
        fail("workflow live Grafana: no ejecutar código de PR con credenciales")

    if 'workflows: ["Deploy to staging"' in live_workflow or '"Deploy to staging", "Observability · Grafana dashboards"' in live_workflow:
        fail("workflow live Grafana no debe colgar de cada Deploy to staging")


    publisher = PUBLISHER.read_text(encoding="utf-8") if PUBLISHER.exists() else ""
    for token in (
        '/api/folders?limit=1000',
        '/api/folders',
        '/api/datasources',
        '_resolve_datasource_uid',
        'Datasource UID recovered',
        '/api/dashboards/db',
        '/api/dashboards/uid/',
        'chess-studio-oci-host.json',
        'chess-studio-log-explorer.json',
        'chess-studio-security.json',
        'runtime_variables = {"backend_service", "selector", "environment"}',
        '"overwrite": True',
        'urllib.request',        'stdlib only',
    ):
        if token not in publisher:
            fail(f"publisher Grafana incompleto: {token}")
    for forbidden in ('import requests', 'import httpx', 'subprocess', 'terraform'):
        if forbidden in publisher:
            fail(f"publisher Grafana debe ser stdlib/state-less: {forbidden}")

    exporter_workflow = EXPORTER_WORKFLOW.read_text(encoding="utf-8") if EXPORTER_WORKFLOW.exists() else ""
    exporter_config = EXPORTER_CONFIG.read_text(encoding="utf-8") if EXPORTER_CONFIG.exists() else ""
    exporter_health = EXPORTER_HEALTH.read_text(encoding="utf-8") if EXPORTER_HEALTH.exists() else ""
    for token in (
        'cloudflare/cloudflare-prometheus-exporter',
        'c98fd6772a4ff806e40ba08cb5d4edb002ef13dc',
        'CLOUDFLARE_EXPORTER_API_TOKEN',
        'CLOUDFLARE_EXPORTER_BASIC_AUTH_USER',
        'CLOUDFLARE_EXPORTER_BASIC_AUTH_PASSWORD',
        'python3 -S chess-studio/scripts/cloudflare_exporter_config.py --self-test',
        'python3 -S chess-studio/scripts/cloudflare_exporter_health.py --self-test',
        'python3 -S chess-studio/scripts/cloudflare_exporter_config.py --root upstream-exporter',
        'python3 -S chess-studio/scripts/cloudflare_exporter_health.py',
    ):
        if token not in exporter_workflow:
            fail(f"workflow exporter Cloudflare incompleto: {token}")
    for token in (
        'DISABLE_UI',
        'DISABLE_CONFIG_API',
        'CF_FREE_TIER_ACCOUNTS',
        'workers_dev',
    ):
        if token not in exporter_config:
            fail(f"config exporter Cloudflare incompleta: {token}")
    for forbidden_assignment in (
        '"HOST_METRICS_ALLOWLIST":',
        '"CF_HTTP_STATUS_GROUP":',
    ):
        if forbidden_assignment in exporter_config:
            fail(f"exporter Cloudflare resucita configuración de métricas de pago: {forbidden_assignment}")
    if 'CLOUDFLARE_EXPORTER_FREE_TIER' in exporter_config or 'CLOUDFLARE_EXPORTER_FREE_TIER' in exporter_workflow:
        fail("exporter Cloudflare resucita toggle de métricas de pago")
    for token in (
        'attempts: int = 60',
        'delay_seconds: float = 5',
        'health.status == 200',
        'metrics.status == 200',
        'line.startswith(b"cloudflare_")',
        'unauth.status != 401',
        'esperaba 401',
        'HTTP Basic Auth',
    ):
        if token not in exporter_health:
            fail(f"health exporter Cloudflare incompleta: {token}")
    if 'printf \'%s\' "$CLOUDFLARE_API_TOKEN"' in exporter_workflow:
        fail("exporter no debe reutilizar el token write-capable de CI como token runtime")

    alloy = ALLOY_EXAMPLE.read_text(encoding="utf-8") if ALLOY_EXAMPLE.exists() else ""
    for token in (
        'metrics.shadowops.dpdns.org',
        'prometheus.scrape "chess_studio_cloudflare"',
        'CLOUDFLARE_EXPORTER_BASIC_AUTH_USER',
        'CLOUDFLARE_EXPORTER_BASIC_AUTH_PASSWORD',
        'prometheus.remote_write.metrics_service.receiver',
    ):
        if token not in alloy:
            fail(f"Alloy Cloudflare incompleto: {token}")

    tracing = (ROOT / "backend-python" / "tracing.py").read_text(encoding="utf-8")
    requirements = (ROOT / "backend-python" / "requirements.txt").read_text(encoding="utf-8")
    structured = (ROOT / "backend-python" / "structured_logging.py").read_text(encoding="utf-8")
    for token in ('OTEL_EXPORTER_OTLP_ENDPOINT', 'OTLPSpanExporter', 'OTLPMetricExporter', 'OTLPLogExporter', 'FastAPIInstrumentor'):
        if token not in tracing:
            fail(f"exportación OTLP incompleta: {token}")
    for token in ('FastAPIInstrumentor.instrument_app(app, tracer_provider=provider)', 'HTTPXClientInstrumentor().instrument(tracer_provider=provider)', '_TRACE_PROVIDER.get_tracer("chess-studio.admin-probe")'):
        if token not in tracing:
            fail(f"Tempo puede volver a usar un provider global sin exporter: {token}")
    for token in ('TrackingOTLPSpanExporter', 'lastHttpStatus', 'successCount', 'exportedSpanCount', 'chess-studio.startup', 'startupTraceId'):
        if token not in tracing:
            fail(f"Tempo perdió diagnóstico real de entrega OTLP: {token}")
    for token in ('TrackingOTLPLogExporter', 'exportedLogCount', 'logExporter', '_log_export_error'):
        if token not in tracing:
            fail(f"Loki perdió diagnóstico real de entrega OTLP: {token}")
    if tracing.count('headers=exporter_headers or None') < 3:
        fail('OTLP debe pasar las cabeceras explícitamente a traces, metrics y logs')
    # Validate the actual OCI runtime defaults, not a retired provider blueprint.
    # Vault may override these values; live export checks remain authoritative.
    from oci_production_runtime import PRODUCTION_DEFAULTS, PRODUCTION_ALLOWED_KEYS
    if PRODUCTION_DEFAULTS.get("OTEL_TRACES_SAMPLER") != "parentbased_traceidratio":
        fail("OCI production must retain parent-based trace sampling")
    try:
        ratio = float(PRODUCTION_DEFAULTS["OTEL_TRACES_SAMPLER_ARG"])
    except (KeyError, TypeError, ValueError):
        fail("OCI production trace sampling default is invalid")
    if not 0 < ratio <= 1:
        fail("OCI production trace sampling default must be positive and bounded")
    if not {"OTEL_TRACES_SAMPLER", "OTEL_TRACES_SAMPLER_ARG"}.issubset(PRODUCTION_ALLOWED_KEYS):
        fail("OCI production must preserve explicit Vault sampling overrides")
    if '"query": "{ resource.service.name =~ \\"${backend_service:regex}\\" }"' not in trace_dash:
        fail('dashboard Tempo debe aplicar el selector Entorno también a la búsqueda de trazas recientes')
    if 'resource.service.name' not in trace_dash or 'trace:duration > 500ms' not in trace_dash:
        fail('dashboard Tempo perdió los paneles diagnósticos filtrados por recurso/duración')
    if trace_dash.count('"tableType": "traces"') < 3 or trace_dash.count('"spanLimit": 3') < 3:
        fail('paneles Tempo deben fijar formato de tabla de trazas y límite de spans')
    trace_data = load_json(INFRA / 'dashboards' / 'chess-studio-traces.json')
    trace_search_panels = [row for row in trace_data.get('panels') or [] if row.get('id') in (1, 2, 3)]
    if len(trace_search_panels) != 3 or any(row.get('type') != 'table' for row in trace_search_panels):
        fail('búsquedas TraceQL deben renderizarse como tabla; el panel Traces es para el detalle de un único trace ID')
    if 'opentelemetry-exporter-otlp-proto-http' not in requirements:
        fail("falta dependencia OTLP HTTP")
    if 'payload["trace_id"]' not in structured:
        fail("los logs no correlacionan trace_id")
    for token in ('emit_auth_login_failed', 'auth_login_failed', 'password_fingerprint', 'password_classes', 'hmac.new'):
        if token not in structured:
            fail(f"logs 401 perdieron forensics segura: {token}")
    overview_path = INFRA / "dashboards" / "chess-studio-overview.json"
    overview = overview_path.read_text(encoding="utf-8")
    overview_data = load_json(overview_path)
    for token in ('${metrics_datasource_uid}', 'chess_studio_http_server_requests_total', 'chess_studio_http_server_duration_seconds_bucket', 'chess-studio-backend-go', '"label": "Entorno"', 'production : chess-studio-backend-go', 'staging : chess-studio-backend-staging-go'):
        if token not in overview:
            fail(f"overview no usa señal real: {token}")
    for panel in overview_data.get("panels") or []:
        panel_ds = (panel.get("datasource") or {}).get("type")
        if panel_ds == "prometheus":
            for target in panel.get("targets") or []:
                target_ds = (target.get("datasource") or {}).get("type")
                if target_ds and target_ds != "prometheus":
                    fail(f"{panel.get('title')}: panel Prometheus conserva target {target_ds}")
    billing_titles = {"P0 · OCI · coste mes", "P0 · Cloudflare · coste variable ciclo"}
    overview_titles = {str(row.get("title") or "") for row in overview_data.get("panels") or []}
    if billing_titles - overview_titles:
        fail("overview perdió los dos widgets P0 de billing")
    billing_exprs = "\n".join(
        str(target.get("expr") or "")
        for row in overview_data.get("panels") or []
        if str(row.get("title") or "").startswith("P0 ·")
        for target in (row.get("targets") or [])
    )
    for provider in ("oci", "cloudflare"):
        token = f'last_over_time(chess_studio_billing_cost_current_cycle{{provider="{provider}"}}[12h])'
        if token not in billing_exprs:
            fail(f"overview billing no cubre {provider} con ventana de frescura 12h")
    if 'or vector(0)' in "\n".join(
        str(target.get("expr") or "")
        for row in overview_data.get("panels") or []
        if str(row.get("title") or "").startswith("P0 ·")
        for target in (row.get("targets") or [])
    ):
        fail("billing P0 no debe convertir ausencia de datos en coste cero")

    billing_workflow = BILLING_WORKFLOW.read_text(encoding="utf-8") if BILLING_WORKFLOW.exists() else ""
    for token in (
        "workflow_dispatch:",
        "CLOUDFLARE_BILLING_API_TOKEN",
        "CLOUDFLARE_API_TOKEN",
        "OCI_TENANCY_OCID",
        "setup-oci-sdk",
        "billing_cost_export.py --self-test",
        "python3 scripts/billing_cost_export.py",
    ):
        if token not in billing_workflow:
            fail(f"workflow billing incompleto: {token}")
    # Keep automatic billing collection paused until multi-currency ingest is
    # supported end-to-end (#5404). A red cron every six hours is not monitoring.
    if re.search(r"(?m)^[ \\t]*schedule[ \\t]*:", billing_workflow):
        fail("billing cron must remain suspended until multi-currency support (#5404)")
    billing_exporter = BILLING_EXPORTER.read_text(encoding="utf-8") if BILLING_EXPORTER.exists() else ""
    for token in (
        "/billable-usage",
        "RequestSummarizedUsagesDetails",
        'query_type="COST"',
        "computed_amount",
        "BilledCost",
        "read_private_runtime_value",
        "CHESS_AI_SHARED_SECRET",
        "/api/internal/billing-costs",
        "X-Chess-Signature",
    ):
        if token not in billing_exporter:
            fail(f"exporter billing incompleto: {token}")

    system_api = (ROOT / "backend-python" / "system_api.py").read_text(encoding="utf-8")
    for token in ("/api/internal/billing-costs", "x-chess-signature", "record_billing_costs_otel"):
        if token not in system_api:
            fail(f"backend billing ingest incompleto: {token}")
    if "chess_studio_billing_cost_current_cycle" not in tracing or "create_observable_gauge" not in tracing:
        fail("backend perdió el gauge observable de billing")

    for panel_id in (2, 4, 5):
        panel = next((row for row in overview_data.get("panels") or [] if row.get("id") == panel_id), None)
        if not panel or "vector(0)" not in str((panel.get("targets") or [{}])[0].get("expr") or ""):
            fail(f"panel métrico {panel_id} debe representar ausencia de muestras como cero")

    infra_logs = (INFRA / "dashboards" / "chess-studio-logs.json").read_text(encoding="utf-8")
    if '"query": "{}"' in infra_logs:
        fail("Loki selector no puede volver a {}")
    if '$selector' in infra_logs:
        fail("dashboard logs no debe interpolar un selector LogQL sin formato raw")
    if '${selector:raw}' not in infra_logs:
        fail("dashboard logs debe interpolar selector LogQL con ${selector:raw}")

    for token in (
        'chess-studio-backend-go',
        'chess-studio-backend-staging-go',
        '"type": "custom"',
        '"label": "Entorno"',
        'production : {service_name=',
        'staging : {service_name=',
        'chess-studio-backend(-staging)?-go',
    ):
        if token not in infra_logs:
            fail(f"Loki debe usar OTLP directo por entorno: {token}")

    for cloudflare_pages_script in (
        ROOT / "scripts" / "cloudflare_staging_pages.py",
        ROOT / "scripts" / "cloudflare_production_pages.py",
    ):
        cloudflare_pages = cloudflare_pages_script.read_text(encoding="utf-8")
        for token in (
            "/settings/ip_geolocation",
            '{"value": "on"}',
            "ensure_ip_geolocation(zone_id)",
        ):
            if token not in cloudflare_pages:
                fail(f"{cloudflare_pages_script.name} no garantiza CF-IPCountry: {token}")

    oci_compose = (ROOT / "infra" / "oci" / "runtime" / "docker-compose.yml").read_text(encoding="utf-8")
    oci_alloy = (ROOT / "infra" / "oci" / "runtime" / "alloy.alloy").read_text(encoding="utf-8")
    oci_deploy = (ROOT / "scripts" / "oci_existing_a1_deploy.sh").read_text(encoding="utf-8")
    for token in (
        'grafana/alloy:v1.19.2',
        './alloy.alloy:/etc/alloy/config.alloy:ro',
        '/proc:/host/proc:ro',
        '/sys:/host/sys:ro',
        '--stability.level=public-preview',
        'OCI_LOG_SERVICE_NAME',
        '/observability:/var/lib/chess-studio/observability:ro',
        '/var/lib/docker/containers:/var/lib/docker/containers:ro',
    ):
        if token not in oci_compose:
            fail(f"OCI host telemetry incompleta: {token}")
    for token in (
        'sys.env("ENVIRONMENT")',
        'service_name',
        'chess-studio-oci-host',
        'prometheus.exporter.self "alloy_self"',
        'chess-studio-alloy-self',
        'otelcol.storage.file "oci_backend_stdout"',
        'otelcol.receiver.filelog "oci_backend_stdout"',
        '/var/lib/chess-studio/observability/backend-json.log',
        'otelcol.storage.file "oci_filelog_probe"',
        'otelcol.receiver.filelog "oci_filelog_probe"',
        '/var/lib/chess-studio/observability/alloy-probe-*-json.log',
        'start_at      = "beginning"',
        'sys.env("OCI_LOG_SERVICE_NAME")',
        '"deployment.environment.name"',
        'type = "container"',
        'retry_on_failure',
        'string.trim_suffix',
        '"/v1/traces"',
        '"/v1/metrics"',
        '"/v1/logs"',
        'otelcol.exporter.otlphttp "grafana_cloud"',
    ):
        if token not in oci_alloy:
            fail(f"OCI Alloy no etiqueta/exporta correctamente: {token}")
    if 'chmod 0644 "$tmp"  mv -f "$tmp" "$state_file"' in oci_deploy:
        fail("deploy OCI no debe concatenar chmod y mv al registrar deployed.sha")
    for token in (
        'chmod 0644 "$tmp"',
        'mv -f "$tmp" "$state_file"',
    ):
        if token not in oci_deploy:
            fail(f"deploy OCI no registra deployed.sha de forma atómica: {token}")

    for token in (
        'start_observability_best_effort',
        'prepare_backend_log_link',
        'CHESS_STUDIO_OCI_LOG_LINK_OK',
        'prepare_alloy_filelog_probe',
        'emit_alloy_filelog_probe',
        'oci_alloy_probe',
        'CHESS_STUDIO_ALLOY_PROBE_EMITTED',
        'backend-log-link-unavailable',
        'observability=${observability_summary:-unknown}',
        '--stability.level=public-preview',
        'OCI_ALLOY state=degraded',
        'CHESS_STUDIO_ALLOY_OK',
        'record_successful_backend "$sha"',
    ):
        if token not in oci_deploy:
            fail(f"deploy OCI perdió observabilidad fail-open: {token}")

    print(f"grafana-dashboard-check OK · {len(panels)} paneles logs · API publisher {len(required_dashboards)} dashboards · OTLP + Cloudflare edge/security")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())