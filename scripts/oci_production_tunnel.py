#!/usr/bin/env python3
"""Prepare or attest the OCI production API route; releases never retarget DNS."""
from __future__ import annotations

import argparse
import json
import os
import re
import time
import urllib.parse
import urllib.error
import urllib.request

import oci_cloudflare_tunnel as tunnel
import pvp_public_transport_probe as pvp_transport

PRODUCTION_API_HOSTNAME = "api.chess-studio.shadowops.dpdns.org"
PRODUCTION_FRONTEND_ORIGIN = "https://chess-studio.shadowops.dpdns.org"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
MAX_PUBLIC_JSON = 65536


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def validate_sha(value: str) -> str:
    sha = value.strip().lower()
    if not SHA_RE.fullmatch(sha):
        raise SystemExit("expected immutable 40-character lowercase SHA")
    return sha


def tunnel_cname(tunnel_id: str) -> str:
    if not tunnel.UUID_RE.fullmatch(tunnel_id):
        raise SystemExit("invalid Cloudflare tunnel id")
    return f"{tunnel_id}.cfargotunnel.com"


def write_output(name: str, value: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT", "").strip()
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(f"{name}={value}\n")


def current_dns_target(hostname: str = PRODUCTION_API_HOSTNAME) -> str:
    zid = tunnel.zone_id()
    query = urllib.parse.urlencode({"name": hostname, "per_page": "100"})
    result = tunnel.cf_request("GET", f"/zones/{zid}/dns_records?{query}")
    rows = [row for row in (result if isinstance(result, list) else []) if isinstance(row, dict)]
    if len(rows) != 1:
        raise SystemExit(
            f"Expected exactly one DNS record for {hostname}; found {len(rows)}"
        )
    row = rows[0]
    if row.get("type") != "CNAME" or not bool(row.get("proxied")):
        raise SystemExit("Production API route must be one proxied CNAME")
    target = str(row.get("content") or "").rstrip(".")
    if not target:
        raise SystemExit("Production API CNAME target is empty")
    return target


def assert_configured_route(target: str) -> str:
    if target != "oci":
        raise SystemExit("OCI is the only supported production target")
    rows = tunnel.list_tunnels()
    if len(rows) != 1:
        raise SystemExit("Expected exactly one active OCI tunnel")
    expected = tunnel_cname(str(rows[0].get("id") or ""))
    for host in (PRODUCTION_API_HOSTNAME, tunnel.PRODUCTION_API_ALIAS):
        if current_dns_target(host) != expected:
            raise SystemExit("Production API DNS ownership mismatch")
    print("Production API route OK: target=oci")
    return expected


def attest_public_current(hostname: str = PRODUCTION_API_HOSTNAME) -> str:
    ready = read_json(f"https://{hostname}/api/ready")
    release = read_json(f"https://{hostname}/api/release")
    build = str(release.get("build") or "").strip().lower()
    if ready.get("ok") is not True or ready.get("storage") != "mongo":
        raise SystemExit(f"Production API readiness failed: {ready!r}")
    if not SHA_RE.fullmatch(build):
        raise SystemExit(f"Production API release identity is not an immutable SHA: {build!r}")
    print(f"Production API public health OK: sha={build}")
    return build


def status(target: str) -> None:
    assert_configured_route(target)
    build = attest_public_current(tunnel.PRODUCTION_API_ALIAS)
    print(f"CHESS_STUDIO_PRODUCTION_TARGET_SMOKE_OK target={target} sha={build}")


def prepare() -> str:
    tunnel_id = tunnel.ensure_tunnel()
    tunnel.configure_tunnel(tunnel_id)
    tunnel.wait_connection(tunnel_id)
    cname = tunnel_cname(tunnel_id)
    write_output("api_cname_target", cname)
    write_output("tunnel_id", tunnel_id)
    print(f"OCI production tunnel prepared without DNS mutation: {cname}")
    return cname


def read_json(url: str) -> dict:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "Cache-Control": "no-cache",
            "User-Agent": "chess-studio-production-cutover/1",
        },
    )
    opener = urllib.request.build_opener(NoRedirect())
    with opener.open(request, timeout=10) as response:
        if response.status != 200 or response.geturl() != url:
            raise ValueError("unexpected public API response")
        raw = response.read(MAX_PUBLIC_JSON + 1)
        if len(raw) > MAX_PUBLIC_JSON:
            raise ValueError("public API JSON exceeds size limit")
        payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise ValueError("public API response must be an object")
    return payload


def wait_public_sha(expected_sha: str, timeout: int = 180) -> None:
    expected_sha = validate_sha(expected_sha)
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        try:
            ready = read_json(f"https://{tunnel.PRODUCTION_API_ALIAS}/api/ready")
            release = read_json(
                f"https://{tunnel.PRODUCTION_API_ALIAS}/api/release?sha={expected_sha}"
            )
            ok = (
                ready.get("ok") is True
                and ready.get("storage") == "mongo"
                and str(release.get("build") or "").lower() == expected_sha
            )
            if ok:
                print(
                    f"Production API public attestation OK: host={tunnel.PRODUCTION_API_ALIAS} sha={expected_sha}"
                )
                return
            last = "readiness or release SHA mismatch"
        except (OSError, ValueError, urllib.error.URLError) as exc:
            last = type(exc).__name__
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(3, remaining))
    raise SystemExit(f"Production API public attestation did not converge: {last[:300]}")


def activate(expected_sha: str) -> None:
    expected_sha = validate_sha(expected_sha)
    assert_configured_route("oci")
    wait_public_sha(expected_sha)
    ok, detail = pvp_transport.probe_public_pvp_transport(
        f"https://{tunnel.PRODUCTION_API_ALIAS}/api",
        PRODUCTION_FRONTEND_ORIGIN,
        timeout=12.0,
        require_go=True,
    )
    print(json.dumps(detail, separators=(",", ":"), sort_keys=True))
    if not ok:
        raise SystemExit("production PvP public browser transport did not converge after OCI cutover")
    print(f"CHESS_STUDIO_PRODUCTION_ROUTE_OK target=oci sha={validate_sha(expected_sha)}")


def self_test() -> None:
    sample = "01234567-89ab-cdef-0123-456789abcdef"
    assert tunnel_cname(sample) == sample + ".cfargotunnel.com"
    assert validate_sha("a" * 40) == "a" * 40
    try:
        validate_sha("main")
    except SystemExit:
        pass
    else:
        raise AssertionError("floating refs must be rejected")

    rules = tunnel.desired_ingress()["config"]["ingress"]  # type: ignore[index]
    assert rules[0]["hostname"] == tunnel.API_HOSTNAME
    assert rules[0]["service"] == "http://127.0.0.1:4000"
    assert rules[1]["hostname"] == PRODUCTION_API_HOSTNAME
    assert rules[1]["service"] == "http://127.0.0.1:4100"
    assert rules[-1]["service"] == "http_status:404"
    assert PRODUCTION_FRONTEND_ORIGIN == "https://chess-studio.shadowops.dpdns.org"
    from unittest.mock import patch
    with patch.object(tunnel, "list_tunnels", return_value=[{"id": sample}]), \
         patch(__name__ + ".current_dns_target", return_value=tunnel_cname(sample)) as dns, \
         patch(__name__ + ".attest_public_current", return_value="a" * 40) as attest:
        status("oci")
        assert dns.call_count == 2
        attest.assert_called_once_with(tunnel.PRODUCTION_API_ALIAS)
        dns.return_value = "different"
        for target in ("oci", "render"):
            try:
                status(target)
            except SystemExit:
                pass
            else:
                raise AssertionError("foreign route or retired provider accepted")
        assert attest.call_count == 1
    # A single strict public poll replaces the duplicate shell poll.
    from unittest.mock import Mock, call
    url = f"https://{tunnel.PRODUCTION_API_ALIAS}/api/ready"
    response = Mock()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.status = 200
    response.geturl.return_value = url
    response.read.return_value = b'{"ok":true,"storage":"mongo"}'
    opener = Mock()
    opener.open.return_value = response
    with patch.object(urllib.request, "build_opener", return_value=opener) as factory:
        assert read_json(url)["ok"] is True
        assert isinstance(factory.call_args.args[0], NoRedirect)
        assert factory.call_args.args[0].redirect_request(None, None, 302, "", {}, url) is None
        for code, final_url, raw in (
            (302, url, b'{}'), (201, url, b'{}'),
            (200, url + "/other", b'{}'), (200, url, b'[]'),
            (200, url, b' ' * (MAX_PUBLIC_JSON + 1)),
        ):
            response.status, response.geturl.return_value, response.read.return_value = code, final_url, raw
            try:
                read_json(url)
            except ValueError:
                pass
            else:
                raise AssertionError("invalid public response accepted")
    sha = "a" * 40
    release_url = f"https://{tunnel.PRODUCTION_API_ALIAS}/api/release?sha={sha}"
    ready = {"ok": True, "storage": "mongo"}
    with patch(__name__ + ".read_json", side_effect=[ready, {"build": "b" * 40}, ready, {"build": sha}]) as read, \
         patch.object(time, "sleep"):
        wait_public_sha(sha)
        assert read.call_args_list == [call(url), call(release_url), call(url), call(release_url)]
    with patch(__name__ + ".read_json", return_value={"ok": False}), \
         patch.object(time, "monotonic", side_effect=[0, 0, 181, 181]):
        try:
            wait_public_sha(sha)
        except SystemExit:
            pass
        else:
            raise AssertionError("unready backend accepted")
    with patch(__name__ + ".assert_configured_route") as route, \
         patch(__name__ + ".wait_public_sha") as wait, \
         patch.object(pvp_transport, "probe_public_pvp_transport", return_value=(False, {})) as probe:
        try:
            activate(sha)
        except SystemExit:
            pass
        else:
            raise AssertionError("failed PvP transport accepted")
        route.assert_called_once_with("oci")
        wait.assert_called_once_with(sha)
        assert probe.call_args.kwargs["require_go"] is True
    print("OCI production tunnel self-test: OK")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", nargs="?", choices=("prepare", "activate", "route-check", "status"))
    parser.add_argument("--sha", default="")
    parser.add_argument("--target", choices=("oci",), default="")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()

    if args.self_test:
        self_test()
        return 0
    if not args.operation:
        parser.error("operation is required unless --self-test is used")
    if args.operation == "activate" and not args.sha:
        parser.error("--sha is required for activate")
    if args.operation in {"status", "route-check"} and not args.target:
        parser.error("--target is required for status/route-check")
    if args.operation == "prepare":
        prepare()
    elif args.operation == "activate":
        activate(args.sha)
    elif args.operation == "route-check":
        assert_configured_route(args.target)
    else:
        status(args.target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
