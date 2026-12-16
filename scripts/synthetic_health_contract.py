#!/usr/bin/env python3
"""Cheap no-network contract for the synthetic registration probes."""
from pathlib import Path

from synthetic_health_check import _check, _call, _transport_record, SyntheticTransportError, api_base, env_enabled, ephemeral_credentials, game_state_matches
from unittest.mock import patch
from urllib.error import URLError

assert api_base("https://api.example.test") == "https://api.example.test/api"
assert api_base("https://api.example.test/api/") == "https://api.example.test/api"
assert api_base("api.example.test") == "https://api.example.test/api"

try:
    api_base("")
except ValueError:
    pass
else:
    raise AssertionError("empty synthetic base URL must fail")

assert env_enabled("1")
assert env_enabled("TRUE")
assert not env_enabled("0")
assert not env_enabled(None)

ephemeral_user, ephemeral_password = ephemeral_credentials()
assert ephemeral_user.startswith("ci_smoke_")
assert len(ephemeral_user) == len("ci_smoke_") + 16
assert all(ch in "0123456789abcdef" for ch in ephemeral_user.removeprefix("ci_smoke_"))
assert ephemeral_password.startswith("CS!")
assert len(ephemeral_password) >= 32

continuity_probe = Path("scripts/staging_deploy_continuity_probe.py").read_text(encoding="utf-8")
continuity_workflow = Path(".github/workflows/staging-deploy-continuity.yml").read_text(encoding="utf-8")
assert 'parser.add_argument("--max-seconds", type=float, default=600)' in continuity_probe
assert '--max-seconds 600' in continuity_workflow
# The sentinel reads must stay inside the API's 120/minute per-account limit.
assert 'MIN_INTERVAL_S = 0.6' in continuity_probe
assert '--interval 0.6 ' in continuity_workflow

for path in (
    "scripts/staging_deploy_continuity_probe.py",
    "scripts/synthetic_health_check.py",
    "scripts/production_capacity_probe.py",
    "scripts/virtual_player_capacity_probe.py",
):
    source = Path(path).read_text(encoding="utf-8")
    assert '@example.invalid' in source, f"{path} must include a non-deliverable synthetic registration email"

created = {"id": "game-1", "fen": "fen-after-create", "moves": []}
loaded = {"id": "game-1", "fen": "fen-after-create", "moves": []}
assert game_state_matches("game-1", created, loaded)
assert not game_state_matches("game-1", created, {**loaded, "moves": ["e4"]})
assert not game_state_matches("game-2", created, loaded)
assert not game_state_matches("game-1", {"id": "game-1", "moves": []}, loaded)

assert _check("slo-pass", 200, {}, 99.0, "req-1", slo_ms=100.0)
assert not _check("slo-fail", 200, {}, 101.0, "req-2", slo_ms=100.0)
assert not _check("status-fail", 503, {"detail": "down"}, 1.0, "req-3", slo_ms=100.0)

# A transport reset must preserve correlation without logging credentials or request body.
with patch("synthetic_health_check.urlopen", side_effect=URLError("secret-token")):
    try:
        _call("https://api.example.test/api", "/auth/register", method="POST", body={"password": "secret-password"})
    except SyntheticTransportError as exc:
        record = _transport_record("transport", exc)
        assert record["method"] == "POST"
        assert record["path"] == "/auth/register"
        assert record["request_id"].startswith("synthetic-")
        assert record["cause"] == "URLError"
        assert "secret" not in str(record)
    else:
        raise AssertionError("transport failure must fail closed")

# The public frontend probe checks out only its actual two Python sources.
synthetic_workflow = Path(".github/workflows/synthetic-health.yml").read_text(encoding="utf-8")
frontend_job, backend_job = synthetic_workflow.split("\n  probe:\n", 1)
assert "sparse-checkout-cone-mode: false" in frontend_job
assert "sparse-checkout-cone-mode: false" in backend_job
assert "            /scripts/\n" in backend_job
assert "            /.github/actions/setup-oci-sdk/\n" in backend_job
assert "persist-credentials: false" in backend_job
assert "uses: ./.github/actions/setup-oci-sdk" in backend_job
assert "scripts/oci_production_runtime.py export-synthetic-invite" in backend_job
for source in ("scripts/production_frontend_health.py", "scripts/frontend_asset_convergence.py"):
    assert "            /" + source + "\n" in frontend_job
    assert "      - " + source + "\n" in frontend_job
# Prove the self-test works with precisely the checkout's available files.
from tempfile import TemporaryDirectory
import subprocess
import sys
with TemporaryDirectory() as tmp:
    for source in ("scripts/production_frontend_health.py", "scripts/frontend_asset_convergence.py"):
        (Path(tmp) / Path(source).name).write_bytes(Path(source).read_bytes())
    subprocess.run([sys.executable, "-S", str(Path(tmp) / "production_frontend_health.py"), "--self-test"],
                   cwd=tmp, check=True, timeout=30)

# Check the Vault fallback module and public transport without network or OCI secrets.
# All of these files are covered by the backend checkout's scripts directory.
with TemporaryDirectory() as tmp:
    for source in ("oci_production_runtime.py", "oci_run_command.py",
                   "oci_vault_runtime.py", "oci_runtime_config.py",
                   "pvp_public_transport_probe.py", "synthetic_health_check.py"):
        (Path(tmp) / source).write_bytes((Path("scripts") / source).read_bytes())
    for source in ("oci_production_runtime.py", "pvp_public_transport_probe.py"):
        subprocess.run([sys.executable, "-S", str(Path(tmp) / source), "--self-test"],
                       cwd=tmp, check=True, timeout=30)

print("synthetic-health-contract OK")
