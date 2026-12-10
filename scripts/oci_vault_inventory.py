"""OCI-only Vault key and secret metadata discovery. No secret values or mutations."""
from __future__ import annotations

from typing import Any

KEY_NAME = "chess-studio-staging-secrets"


def resolve_key_id(
    oci: Any,
    config: dict[str, str],
    compartment_id: str,
    vault_id: str,
) -> str:
    vault_client = oci.key_management.KmsVaultClient(config)
    vault = vault_client.get_vault(
        vault_id,
        retry_strategy=oci.retry.DEFAULT_RETRY_STRATEGY,
    ).data
    endpoint = str(getattr(vault, "management_endpoint", "") or "").strip()
    if not endpoint:
        raise SystemExit("staging Vault does not expose a management endpoint")
    key_client = oci.key_management.KmsManagementClient(config, endpoint)
    rows = oci.pagination.list_call_get_all_results(
        key_client.list_keys,
        compartment_id,
    ).data
    matches = [
        row
        for row in rows
        if str(getattr(row, "display_name", "") or "") == KEY_NAME
        and str(getattr(row, "lifecycle_state", "") or "").upper() == "ENABLED"
    ]
    if len(matches) != 1:
        raise SystemExit(f"Expected exactly one ENABLED key named {KEY_NAME}; found {len(matches)}")
    return str(matches[0].id)


def existing_secret_names(
    oci: Any,
    client: Any,
    compartment_id: str,
    vault_id: str,
) -> set[str]:
    rows = oci.pagination.list_call_get_all_results(
        client.list_secrets,
        compartment_id,
        vault_id=vault_id,
    ).data
    ignored_states = {"DELETED", "PENDING_DELETION"}
    return {
        str(getattr(row, "secret_name", None) or getattr(row, "name", None) or "")
        for row in rows
        if str(getattr(row, "lifecycle_state", "") or "").upper() not in ignored_states
        and str(getattr(row, "secret_name", None) or getattr(row, "name", None) or "")
    }


def self_test() -> None:
    from types import SimpleNamespace as NS
    from unittest.mock import Mock

    key = NS(display_name=KEY_NAME, lifecycle_state="ENABLED", id="key-one")
    kms = Mock()
    kms.get_vault.return_value = NS(data=NS(management_endpoint="https://vault.example.test"))
    management = Mock()
    rows = Mock()
    oci = NS(
        key_management=NS(KmsVaultClient=Mock(return_value=kms),
                          KmsManagementClient=Mock(return_value=management)),
        retry=NS(DEFAULT_RETRY_STRATEGY=object()),
        pagination=NS(list_call_get_all_results=rows),
    )
    rows.return_value = NS(data=[key, NS(display_name=KEY_NAME, lifecycle_state="DISABLED", id="disabled")])
    assert resolve_key_id(oci, {}, "compartment", "vault") == "key-one"
    oci.key_management.KmsManagementClient.assert_called_once_with({}, "https://vault.example.test")
    for candidates in ([], [key, key]):
        rows.return_value = NS(data=candidates)
        try:
            resolve_key_id(oci, {}, "compartment", "vault")
        except SystemExit:
            pass
        else:
            raise AssertionError("ambiguous or missing key accepted")
    kms.get_vault.return_value = NS(data=NS(management_endpoint=""))
    try:
        resolve_key_id(oci, {}, "compartment", "vault")
    except SystemExit:
        pass
    else:
        raise AssertionError("missing management endpoint accepted")
    client = Mock()
    rows.return_value = NS(data=[
        NS(secret_name="present", lifecycle_state="ACTIVE"),
        NS(name="fallback-name", lifecycle_state="CREATING"),
        NS(secret_name="deleted", lifecycle_state="DELETED"),
        NS(secret_name="pending-delete", lifecycle_state="PENDING_DELETION"),
        NS(secret_name="", lifecycle_state="ACTIVE"),
    ])
    assert existing_secret_names(oci, client, "compartment", "vault") == {"present", "fallback-name"}
    rows.assert_called_with(client.list_secrets, "compartment", vault_id="vault")
    print("OCI Vault inventory self-test: OK")


if __name__ == "__main__":
    self_test()
