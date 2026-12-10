#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
stack="$root/infra/oci/bootstrap"
container="chess-studio-floci-oci"
key_file="$(mktemp)"
plan_file="$stack/floci.plan"
plan_json="$stack/floci.plan.json"
destroy_log="$stack/floci.destroy.log"
trap 'docker rm -f "$container" >/dev/null 2>&1 || true; rm -f "$key_file" "$plan_file" "$plan_json" "$destroy_log" "$stack/.terraform.lock.hcl" "$stack/terraform.tfstate" "$stack/terraform.tfstate.backup"; rm -rf "$stack/.terraform"' EXIT

docker run -d --rm --name "$container" -p 4599:4599 floci/floci-oci:latest >/dev/null
for _ in $(seq 1 30); do
  curl --fail --silent http://127.0.0.1:4599/_floci-oci/health >/dev/null && break
  sleep 1
done
curl --fail --silent http://127.0.0.1:4599/_floci-oci/health >/dev/null

openssl genrsa -out "$key_file" 2048 >/dev/null 2>&1
export OCI_TENANCY_OCID="ocid1.tenancy.oc1..flocilocaltenancy0000000000000000000000000000000000000000"
export OCI_USER_OCID="ocid1.user.oc1..flociiacuser00000000000000000000000000000000000000000000000"
export OCI_FINGERPRINT="aa:bb:cc:dd:ee:ff:00:11:22:33:44:55:66:77:88:99"
export OCI_PRIVATE_KEY_PATH="$key_file"
export TF_VAR_tenancy_ocid="$OCI_TENANCY_OCID"
export TF_VAR_state_bucket_name="chess-studio-floci-state"
export TF_VAR_CLIENT_HOST_OVERRIDES="oci_identity.IdentityClient=http://127.0.0.1:4599;oci_object_storage.ObjectStorageClient=http://127.0.0.1:4599"
export TF_IN_AUTOMATION=true
export TF_INPUT=false

terraform -chdir="$stack" init
terraform -chdir="$stack" apply -auto-approve -no-color

set +e
terraform -chdir="$stack" plan -out="$plan_file" -detailed-exitcode -no-color
plan_rc=$?
set -e
case "$plan_rc" in
  0)
    echo "Floci reports zero drift"
    ;;
  2)
    terraform -chdir="$stack" show -json "$plan_file" > "$plan_json"
    python3 - "$plan_json" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as fh:
    plan = json.load(fh)
changes = [
    item for item in plan.get("resource_changes", [])
    if item.get("change", {}).get("actions") != ["no-op"]
]
# Recovery data sources initially see no compartments, then discover the
# compartments created by apply. Terraform reports a state-output-only diff.
# Accept only those two named transitions, bound to the managed outputs.
# Any real resource mutation still follows the strict versioning check below.
if not changes:
    import re
    outputs = plan.get("output_changes", {})
    allowed = {
        "existing_infra_compartment_ocid": "infra_compartment_ocid",
        "existing_staging_compartment_ocid": "staging_compartment_ocid",
    }
    effective = {name: delta for name, delta in outputs.items()
                 if delta.get("actions") != ["no-op"]}
    if not effective or not set(effective) <= set(allowed):
        raise SystemExit("unexpected Floci output-only drift")
    planned = plan.get("planned_values", {}).get("outputs", {})
    resources = plan.get("planned_values", {}).get("root_module", {}).get("resources", [])
    managed = {item.get("address"): item.get("values", {})
               for item in resources}
    for name, delta in effective.items():
        value = delta.get("after")
        expected_output = allowed[name]
        address = "oci_identity_compartment." + expected_output.split("_")[0]
        resource = managed.get(address) or {}
        # Terraform can omit after_unknown for a known scalar. Bind the
        # result directly to the managed compartment as well as its output.
        checks = {
            "action": delta.get("actions") == ["update"],
            "before": delta.get("before") == "",
            "format": isinstance(value, str) and bool(re.fullmatch(
                r"ocid1\.compartment\.oc1\.\.[a-z0-9]+", value)),
            "managed": value == resource.get("id"),
            "known": delta.get("after_unknown", False) is False,
            "output": expected_output not in planned or
                value == planned[expected_output].get("value"),
        }
        failed = sorted(key for key, ok in checks.items() if not ok)
        if failed:
            raise SystemExit("unexpected Floci recovery output transition: " +
                             name + " checks=" + ",".join(failed))
    print("Accepted Floci recovery output discovery: zero resource changes")
    sys.exit(0)
if len(changes) != 1:
    summary = [(item.get("address"), item.get("change", {}).get("actions")) for item in changes]
    raise SystemExit(f"unexpected Floci drift: effective changes={summary}")
change = changes[0]
delta = change.get("change", {})
before = delta.get("before") or {}
after = delta.get("after") or {}
if change.get("address") != "oci_objectstorage_bucket.terraform_state":
    raise SystemExit(f"unexpected Floci drift resource: {change.get('address')}")
if delta.get("actions") != ["update"]:
    raise SystemExit(f"unexpected Floci drift actions: {delta.get('actions')}")
changed_keys = {key for key in set(before) | set(after) if before.get(key) != after.get(key)}
if changed_keys != {"versioning"} or before.get("versioning") != "Disabled" or after.get("versioning") != "Enabled":
    raise SystemExit(f"unexpected Floci drift payload: changed={sorted(changed_keys)} before={before.get('versioning')} after={after.get('versioning')}")
print("Accepted known Floci limitation: bucket versioning reads back Disabled after creation")
PY
    ;;
  *)
    echo "terraform plan failed with exit code $plan_rc" >&2
    exit "$plan_rc"
    ;;
esac

set +e
terraform -chdir="$stack" plan -destroy -no-color >"$destroy_log" 2>&1
destroy_rc=$?
set -e
if [[ "$destroy_rc" -eq 0 ]]; then
  echo "bootstrap destroy unexpectedly succeeded despite prevent_destroy" >&2
  cat "$destroy_log" >&2
  exit 1
fi
if ! grep -Eq 'prevent_destroy|cannot be destroyed' "$destroy_log"; then
  echo "bootstrap destroy failed for an unexpected reason" >&2
  cat "$destroy_log" >&2
  exit "$destroy_rc"
fi
echo "Bootstrap foundation destroy guard verified"

echo "OCI bootstrap Floci apply/drift-guard/destroy-guard smoke passed"
