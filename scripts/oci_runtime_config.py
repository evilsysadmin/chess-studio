#!/usr/bin/env python3
"""Shared OCI runtime configuration and private bundle metadata contracts.

Canonical runtime changes consume CURRENT Vault plus versioned Git configuration.
No external provider migration or runtime mutation operations are available.
"""
from __future__ import annotations

import argparse
import os
import re
from typing import Any

OCI_COMPARTMENT_NAME = "chess-studio-staging"
DEFAULT_BUCKET = "chess-studio-staging-runtime"
DEFAULT_OBJECT = "backend.env"
RUNTIME_INSTALLER = "/usr/local/sbin/chess-studio-install-runtime"
OCI_SDK_VERSION = "2.185.2"

REQUIRED_KEYS = (
    "MONGO_URL",
    "MONGO_DB_NAME",
    "JWT_SECRET",
    "ENVIRONMENT",
    "EXPOSE_API_DOCS",
    "ALLOW_REGISTRATION",
    "INVITE_CODE",
    "ENABLE_EMAIL_RECOVERY",
    "ADMIN_USERNAMES",
    "CF_AI_WORKER_URL",
    "CHESS_AI_SHARED_SECRET",
    "CORS_ORIGINS",
    "OTEL_SERVICE_NAME",
    "OTEL_TRACES_ENABLED",
    "OTEL_METRICS_ENABLED",
    "OTEL_LOGS_ENABLED",
    "OTEL_EXPORTER_OTLP_PROTOCOL",
)
OPTIONAL_KEYS = (
    "RESEND_API_KEY",
    "PASSWORD_RESET_URL",
    "PASSWORD_RESET_FROM",
    "OTEL_EXPORTER_OTLP_ENDPOINT",
    "OTEL_EXPORTER_OTLP_HEADERS",
    "CHESS_STUDIO_RUNTIME_SCHEMA",
    "CHESS_ENGINE_WORKERS",
)
ALLOWED_KEYS = REQUIRED_KEYS + OPTIONAL_KEYS
SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
SAFE_OBJECT_RE = re.compile(r"^[A-Za-z0-9._/-]+$")


def required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"Missing required environment variable: {name}")
    return value


def validate_storage_name(kind: str, value: str) -> str:
    normalized = value.strip()
    pattern = SAFE_OBJECT_RE if kind == "object" else SAFE_NAME_RE
    if not normalized or not pattern.fullmatch(normalized) or ".." in normalized.split("/"):
        raise SystemExit(f"Invalid OCI runtime {kind} name")
    return normalized


def validate_value(key: str, value: str, *, required: bool) -> str:
    if any(ch in value for ch in ("\x00", "\r", "\n")):
        raise SystemExit(f"Runtime value {key} contains forbidden control characters")
    if required and not value:
        raise SystemExit(f"OCI runtime value {key} is missing or empty")
    return value


def render_env_file(values: dict[str, str]) -> bytes:
    unknown = set(values) - set(ALLOWED_KEYS)
    missing = set(REQUIRED_KEYS) - set(values)
    if unknown:
        raise SystemExit(f"Refusing unexpected runtime keys: {', '.join(sorted(unknown))}")
    if missing:
        raise SystemExit(f"Missing required runtime keys: {', '.join(sorted(missing))}")
    ordered = [key for key in ALLOWED_KEYS if key in values]
    for key in ordered:
        validate_value(key, values[key], required=key in REQUIRED_KEYS)
    return ("".join(f"{key}={values[key]}\n" for key in ordered)).encode("utf-8")


def oci_config(oci: Any) -> dict[str, str]:
    config = {
        "tenancy": required_env("OCI_TENANCY_OCID"),
        "user": required_env("OCI_USER_OCID"),
        "fingerprint": required_env("OCI_FINGERPRINT"),
        "key_content": required_env("OCI_PRIVATE_KEY").replace("\r", ""),
        "region": os.environ.get("OCI_REGION", "eu-frankfurt-1").strip() or "eu-frankfurt-1",
    }
    oci.config.validate_config(config)
    return config


def resolve_staging_compartment(oci: Any, config: dict[str, str]) -> str:
    identity = oci.identity.IdentityClient(config)
    rows = oci.pagination.list_call_get_all_results(
        identity.list_compartments,
        config["tenancy"],
        access_level="ACCESSIBLE",
        compartment_id_in_subtree=True,
        name=OCI_COMPARTMENT_NAME,
        lifecycle_state="ACTIVE",
    ).data
    matches = [row for row in rows if row.name == OCI_COMPARTMENT_NAME]
    if len(matches) != 1:
        raise SystemExit(
            f"Expected exactly one active OCI compartment named {OCI_COMPARTMENT_NAME}; found {len(matches)}"
        )
    return str(matches[0].id)


def self_test() -> None:
    sample = {key: f"value-{index}" for index, key in enumerate(REQUIRED_KEYS, start=1)}
    sample["OTEL_EXPORTER_OTLP_ENDPOINT"] = "https://otel.example.test"
    rendered = render_env_file(sample).decode("utf-8")
    assert rendered.startswith("MONGO_URL=value-1\n")
    assert "OTEL_EXPORTER_OTLP_ENDPOINT=https://otel.example.test\n" in rendered
    assert "RENDER_API_KEY" not in ALLOWED_KEYS
    assert "OCI_PRIVATE_KEY" not in ALLOWED_KEYS
    assert "RESEND_API_KEY" in ALLOWED_KEYS

    try:
        validate_value("JWT_SECRET", "bad\nvalue", required=True)
    except SystemExit:
        pass
    else:
        raise AssertionError("multiline runtime values must be rejected")
    try:
        render_env_file({**sample, "SURPRISE_SECRET": "nope"})
    except SystemExit:
        pass
    else:
        raise AssertionError("unexpected runtime keys must be rejected")
    missing = dict(sample)
    missing.pop("JWT_SECRET")
    try:
        render_env_file(missing)
    except SystemExit:
        pass
    else:
        raise AssertionError("missing required runtime keys must be rejected")
    for kind, bad in (("bucket", "bad name"), ("object", "../backend.env")):
        try:
            validate_storage_name(kind, bad)
        except SystemExit:
            pass
        else:
            raise AssertionError("unsafe Object Storage names must be rejected")

    for retired in ("publish", "install", "install_command", "sync",
                    "render_api", "resolve_render_staging", "read_render_env",
                    "collect_render_values", "list_render_env_values"):
        assert retired not in globals(), f"retired runtime mutation helper: {retired}"
    print("OCI runtime config self-test: OK")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", action="store_true", required=True)
    parser.parse_args()
    self_test()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
