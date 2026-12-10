#!/usr/bin/env python3
"""Promote exactly one staging-approved Git SHA to Render production.

This helper is intentionally fail-closed: it resolves the production service
using the existing repository/Mongo guardrails, requires Render auto-deploy to
remain disabled, refuses the staging database and waits until Render marks the
requested commit live. ``--check-only`` performs all production configuration
validation without creating a deploy, so the promotion can fail before touching
Cloudflare. Secrets are only read by the shared Render API client.
"""
from __future__ import annotations

import argparse
import os
import time

import render_staging_bootstrap as render
from oci_cloudflare_tunnel import PRODUCTION_API_ALIAS, PRODUCTION_API_HOSTNAME

PRODUCTION_DB = "chess_study"
STAGING_DB = "chess_study_staging"
TERMINAL_FAILURES = {
    "build_failed",
    "update_failed",
    "pre_deploy_failed",
    "canceled",
    "deactivated",
}


def unwrap_service(payload: object) -> dict:
    if not isinstance(payload, dict):
        return {}
    nested = payload.get("service")
    return nested if isinstance(nested, dict) else payload


def unwrap_deploy(payload: object) -> dict:
    if not isinstance(payload, dict):
        return {}
    nested = payload.get("deploy")
    return nested if isinstance(nested, dict) else payload


def deploy_commit(deploy: dict) -> str:
    commit = deploy.get("commit")
    if isinstance(commit, dict):
        return str(commit.get("id") or "").strip().lower()
    return str(deploy.get("commitId") or "").strip().lower()


def validate_sha(value: str) -> str:
    sha = value.strip().lower()
    if len(sha) != 40 or any(ch not in "0123456789abcdef" for ch in sha):
        raise SystemExit(f"DEPLOY_SHA no es un commit completo: {value!r}")
    return sha


def validate_production_service(service: dict, service_id: str) -> None:
    name = str(service.get("name") or "").strip()
    if not name or name == render.SERVICE_NAME or name.endswith("-staging"):
        raise SystemExit(f"Servicio Render de producción inesperado: {name or '<sin nombre>'}")

    auto_deploy = str(service.get("autoDeploy") or "").strip().lower()
    if auto_deploy != "no":
        raise SystemExit(f"Render production autoDeploy={auto_deploy or '<sin dato>'}; debe ser no antes de promocionar")

    db_name = (render.read_env(service_id, "MONGO_DB_NAME") or "").strip()
    if db_name == STAGING_DB:
        raise SystemExit("Producción apunta a la base de staging; aborto fail-closed")
    if db_name != PRODUCTION_DB:
        raise SystemExit(f"Producción debe usar MONGO_DB_NAME={PRODUCTION_DB}; actual={db_name or '<ausente>'}")


def resolve_and_validate() -> tuple[str, str]:
    production = render.find_production_service()
    service_id = str(production.get("id") or "").strip()
    if not service_id:
        raise SystemExit("No se pudo resolver de forma segura el backend Render de producción")
    service = unwrap_service(render.api("GET", f"/services/{service_id}"))
    validate_production_service(service, service_id)
    service_name = str(service.get("name") or production.get("name") or "production").strip()
    return service_id, service_name


def promote(sha: str, *, poll_seconds: int = 5, max_attempts: int = 180) -> tuple[str, str]:
    service_id, _ = resolve_and_validate()
    created = unwrap_deploy(
        render.api(
            "POST",
            f"/services/{service_id}/deploys",
            {"clearCache": "do_not_clear", "commitId": sha},
        )
    )
    deploy_id = str(created.get("id") or "").strip()
    if not deploy_id:
        raise SystemExit("Render no devolvió deploy id para producción")

    for attempt in range(1, max_attempts + 1):
        deploy = unwrap_deploy(render.api("GET", f"/services/{service_id}/deploys/{deploy_id}"))
        status = str(deploy.get("status") or "unknown").strip().lower()
        actual_sha = deploy_commit(deploy)
        print(f"Render production: {status} · {actual_sha or 'commit-pendiente'} (intento {attempt}/{max_attempts})")

        if status == "live":
            if actual_sha and actual_sha != sha:
                raise SystemExit(f"Render marcó live {actual_sha}, esperaba {sha}")
            return service_id, deploy_id
        if status in TERMINAL_FAILURES:
            raise SystemExit(f"Deploy de producción terminó en {status}")
        time.sleep(poll_seconds)

    raise SystemExit(f"Render production no llegó a live tras {max_attempts * poll_seconds} segundos")


def domain_inventory(payload):
    """Fixed known hostnames only; no provider identifiers or payloads in logs."""
    if not isinstance(payload, list) or len(payload) >= 100:
        raise ValueError("Incomplete Render domain inventory")
    states = {}
    seen = set()
    for entry in payload:
        if not isinstance(entry, dict):
            raise ValueError("Invalid Render domain entry")
        row = entry.get("customDomain", entry)
        if not isinstance(row, dict):
            raise ValueError("Invalid Render domain entry")
        name = row.get("name")
        if not isinstance(name, str) or not name or name in seen:
            raise ValueError("Ambiguous Render domain inventory")
        seen.add(name)
        if name in (PRODUCTION_API_HOSTNAME, PRODUCTION_API_ALIAS):
            # Registration alone is not public TLS or origin readiness.
            verification = row.get("verificationStatus")
            states[name] = "verified" if verification == "verified" else "registered-unconfirmed"
    return {name: states.get(name, "absent")
            for name in (PRODUCTION_API_HOSTNAME, PRODUCTION_API_ALIAS)}


def observe_domains():
    """Only GETs, with the existing production service/database ownership gate."""
    try:
        service_id, _ = resolve_and_validate()
        states = domain_inventory(render.api("GET", f"/services/{service_id}/custom-domains?limit=100"))
    except (Exception, SystemExit):
        print("CHESS_RENDER_DOMAIN_INVENTORY_BLOCKED")
        raise SystemExit(1) from None
    print("CHESS_RENDER_DOMAIN_INVENTORY legacy=" + states[PRODUCTION_API_HOSTNAME]
          + " flat=" + states[PRODUCTION_API_ALIAS])
    print("CHESS_RENDER_ROLLBACK_CUTOVER_PENDING public_tls=unverified")


def self_test() -> None:
    assert validate_sha("a" * 40) == "a" * 40
    assert deploy_commit({"commit": {"id": "B" * 40}}) == "b" * 40
    assert deploy_commit({"commitId": "C" * 40}) == "c" * 40
    assert unwrap_deploy({"deploy": {"id": "dep-1"}})["id"] == "dep-1"
    assert domain_inventory([{"customDomain": {"name": PRODUCTION_API_HOSTNAME, "verificationStatus": "verified"}}]) == {
        PRODUCTION_API_HOSTNAME: "verified", PRODUCTION_API_ALIAS: "absent"}
    assert domain_inventory([{"name": PRODUCTION_API_ALIAS, "verificationStatus": "unverified"}])[PRODUCTION_API_ALIAS] == "registered-unconfirmed"
    for payload in ({}, [{}], [{"name": PRODUCTION_API_ALIAS}] * 2, [{"name": str(i)} for i in range(100)]):
        try:
            domain_inventory(payload)
        except ValueError:
            pass
        else:
            raise AssertionError("ambiguous Render domain inventory accepted")
    from unittest.mock import patch
    with patch(__name__ + ".resolve_and_validate", return_value=("fixture", "production")), \
         patch.object(render, "api", return_value=[]) as api:
        observe_domains()
        api.assert_called_once_with("GET", "/services/fixture/custom-domains?limit=100")
    print("render-production-deploy self-test OK · SHA y payloads normalizados")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sha", default=os.environ.get("DEPLOY_SHA", ""))
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--observe-domains", action="store_true")
    args = parser.parse_args()

    if args.self_test:
        self_test()
        return
    if args.observe_domains:
        observe_domains()
        return
    if args.check_only:
        service_id, service_name = resolve_and_validate()
        output = os.environ.get("GITHUB_OUTPUT")
        if output:
            with open(output, "a", encoding="utf-8") as handle:
                handle.write(f"service_id={service_id}\n")
        print(f"Render production preflight OK: {service_name} · autoDeploy=no · MONGO_DB_NAME={PRODUCTION_DB}")
        return

    sha = validate_sha(args.sha)
    service_id, deploy_id = promote(sha)
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"service_id={service_id}\n")
            handle.write(f"deploy_id={deploy_id}\n")
    print(f"Render production promocionado: {sha} · deploy={deploy_id}")


if __name__ == "__main__":
    main()
