#!/usr/bin/env python3
"""Add a first-level API hostname to the already active OCI production route.

No connector restart, token retrieval, change to legacy DNS, issuer, workload,
or production target. Refuse divergent ingress/DNS instead of overwriting it.
"""
import base64
import copy
import json
import re
import socket
import ssl
import urllib.error
import sys
import time
import urllib.parse
import urllib.request
from unittest.mock import patch

import oci_cloudflare_tunnel as tunnel
import production_deploy_target as deploy

ALIAS = tunnel.PRODUCTION_API_ALIAS
LEGACY = tunnel.PRODUCTION_API_HOSTNAME
ORIGIN = "https://chess-studio.shadowops.dpdns.org"


def require(condition):
    if not condition:
        raise SystemExit("alias admission refused")


def with_alias(config):
    """Preserve all top-level config fields and every existing ingress rule."""
    require(isinstance(config, dict))
    rules = config.get("ingress")
    require(isinstance(rules, list))
    canonical = tunnel.desired_ingress()["config"]["ingress"]
    legacy = [rule for rule in canonical if rule.get("hostname") != ALIAS]
    aliases = [rule for rule in canonical if rule.get("hostname") == ALIAS]
    require(len(aliases) == 1 and aliases[0]["service"] == legacy[1]["service"])
    new = copy.deepcopy(aliases[0])
    # Cloudflare may omit empty originRequest or supply it on the fallback.
    def normalized(items):
        result = copy.deepcopy(items)
        for rule in result:
            require(isinstance(rule, dict))
            if rule.get("originRequest") == {}:
                rule.pop("originRequest")
        return result
    # The staging alias has its own lifecycle. Accept exactly the known
    # layouts with or without it, and never add/remove it here.
    has_staging = any(rule.get("hostname") == tunnel.STAGING_API_ALIAS for rule in rules)
    if not has_staging:
        canonical = [rule for rule in canonical if rule.get("hostname") != tunnel.STAGING_API_ALIAS]
        legacy = [rule for rule in legacy if rule.get("hostname") != tunnel.STAGING_API_ALIAS]
    require(normalized(rules) in (normalized(legacy), normalized(canonical)))
    if normalized(rules) == normalized(canonical):
        return config
    updated = copy.deepcopy(config)
    position = next(i for i, rule in enumerate(canonical) if rule.get("hostname") == ALIAS)
    updated["ingress"].insert(position, new)
    return updated


def records(zone, name):
    query = urllib.parse.urlencode({"name": name, "per_page": 100})
    rows = tunnel.cf_request("GET", f"/zones/{zone}/dns_records?{query}")
    require(isinstance(rows, list) and all(isinstance(r, dict) for r in rows))
    return rows


def matches(rows, target):
    return (len(rows) == 1 and rows[0].get("type") == "CNAME"
            and rows[0].get("proxied") is True
            and str(rows[0].get("content", "")).rstrip(".") == target)


def provision():
    tunnel.assert_ssh_hostname_tls_shape(ALIAS)
    require(deploy.parse_config(deploy.DEFAULT_CONFIG) == "oci")
    rows = tunnel.list_tunnels()
    require(len(rows) == 1)
    tid = str(rows[0].get("id", ""))
    require(tunnel.UUID_RE.fullmatch(tid))
    target = tid + ".cfargotunnel.com"
    zone = tunnel.zone_id()
    require(matches(records(zone, LEGACY), target))
    prior = records(zone, ALIAS)
    require(not prior or matches(prior, target))
    path = f"/accounts/{tunnel.account_id()}/cfd_tunnel/{tid}/configurations"
    result = tunnel.cf_request("GET", path)
    require(isinstance(result, dict))
    config = result.get("config")
    desired = with_alias(config)
    if desired != config:
        # Refuse concurrent control-plane changes before replacing config.
        require(tunnel.cf_request("GET", path).get("config") == config)
        tunnel.cf_request("PUT", path, {"config": desired})
    observed = tunnel.cf_request("GET", path).get("config")
    require(with_alias(observed) == observed)
    require(matches(records(zone, LEGACY), target))
    current = records(zone, ALIAS)
    require(not current or matches(current, target))
    if not current:
        tunnel.cf_request("POST", f"/zones/{zone}/dns_records", {
            "type": "CNAME", "name": ALIAS, "content": target,
            "proxied": True, "ttl": 1, "comment": "Chess Studio production API TLS alias",
        })
    require(matches(records(zone, ALIAS), target))
    print("CHESS_API_ALIAS_ROUTE_OK legacy=preserved backend=unchanged")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read(path):
    url = "https://" + ALIAS + path
    req = urllib.request.Request(url, headers={"Accept": "application/json",
                                               "Cache-Control": "no-cache"})
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=10) as res:
        require(res.status == 200 and res.geturl() == url)
        raw = res.read(65537)
    require(len(raw) <= 65536)
    obj = json.loads(raw)
    require(isinstance(obj, dict))
    return obj


def check():
    probe("ready", check_ready)
    probe("release", check_release)
    probe("jwks", check_jwks)
    print("CHESS_API_ALIAS_PUBLIC_OK tls=verified ready=mongo release=verified jwks=public")
    print("CHESS_API_ALIAS_CUTOVER_PENDING issuer=unchanged consumers=unchanged")


def check_ready():
    ready = read("/api/ready")
    require(ready.get("ok") is True and ready.get("storage") == "mongo")


def check_release():
    release = read("/api/release")
    require(re.fullmatch(r"[a-f0-9]{40}", str(release.get("build", ""))))


def check_jwks():
    keys = read("/api/identity/jwks").get("keys")
    require(isinstance(keys, list) and 1 <= len(keys) <= 32)
    kids = set()
    for key in keys:
        require(isinstance(key, dict) and "d" not in key)
        require(key.get("kty") == "OKP" and key.get("crv") == "Ed25519"
                and key.get("alg", "EdDSA") == "EdDSA")
        kid, x = key.get("kid"), key.get("x")
        require(isinstance(kid, str) and 1 <= len(kid) <= 128 and kid not in kids)
        require(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9_-]{43}", x))
        raw = base64.urlsafe_b64decode(x + "=")
        require(len(raw) == 32 and base64.urlsafe_b64encode(raw).decode().rstrip("=") == x)
        kids.add(kid)



class ProbeFailed(Exception):
    pass


def reason(exc):
    if isinstance(exc, urllib.error.HTTPError):
        code = exc.code
        return f"http-{code}" if type(code) is int and 100 <= code <= 599 else "http-error"
    if isinstance(exc, urllib.error.URLError):
        exc = exc.reason
    if isinstance(exc, ssl.SSLCertVerificationError):
        return "tls-certificate"
    if isinstance(exc, ssl.SSLError):
        return "tls-handshake"
    if isinstance(exc, socket.gaierror):
        return "dns"
    if isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, OSError):
        return "network"
    if isinstance(exc, (ValueError, TypeError, SystemExit)):
        return "invalid-response"
    return "unavailable"


def probe(stage, action):
    try:
        action()
    except (Exception, SystemExit) as exc:
        # Fixed stage and reason only; never log a response body or exception text.
        raise ProbeFailed(stage + " reason=" + reason(exc)) from None


def self_test():
    canonical = tunnel.desired_ingress()["config"]
    base = copy.deepcopy(canonical)
    base["ingress"] = [rule for rule in base["ingress"] if rule.get("hostname") != ALIAS]
    candidate = with_alias(base)
    assert candidate == canonical
    assert [rule for rule in candidate["ingress"] if rule.get("hostname") != ALIAS] == base["ingress"]
    assert candidate["ingress"][3]["hostname"] == ALIAS
    assert candidate["ingress"][3]["service"] == "http://127.0.0.1:4100"
    before_staging = copy.deepcopy(base)
    before_staging["ingress"] = [rule for rule in base["ingress"] if rule.get("hostname") != tunnel.STAGING_API_ALIAS]
    assert with_alias(before_staging)["ingress"] == [rule for rule in canonical["ingress"] if rule.get("hostname") != tunnel.STAGING_API_ALIAS]
    assert candidate["ingress"][-1] == base["ingress"][-1]
    assert with_alias(candidate) == candidate
    wrong = copy.deepcopy(base)
    wrong["ingress"][1]["service"] = "http://127.0.0.1:9999"
    for config in (wrong, {"ingress": []}):
        try:
            with_alias(config)
        except SystemExit:
            pass
        else:
            raise AssertionError("divergent route admitted")
    target = "01234567-89ab-cdef-0123-456789abcdef.cfargotunnel.com"
    assert matches([{"type": "CNAME", "proxied": True, "content": target}], target)
    assert not matches([{"type": "CNAME", "proxied": False, "content": target}], target)
    assert not matches([], target)
    x = base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip("=")
    with patch(__name__ + ".read", side_effect=[{"ok": True, "storage": "mongo"},
               {"build": "a" * 40}, {"keys": [{"kty": "OKP", "crv": "Ed25519",
               "kid": "fixture", "x": x}]}]):
        check()
    for exc, expected in ((urllib.error.URLError(ssl.SSLError("secret")), "tls-handshake"),
                          (urllib.error.HTTPError("https://example.invalid", 502, "secret", {}, None), "http-502"),
                          (SystemExit("secret"), "invalid-response")):
        try:
            def fail():
                raise exc
            probe("jwks", fail)
        except ProbeFailed as error:
            assert str(error) == "jwks reason=" + expected
        else:
            raise AssertionError("failed probe admitted")
    print("CHESS_API_ALIAS_CONTRACT_OK")


def main():
    if sys.argv[1:] == ["--self-test"]:
        self_test()
        return 0
    if sys.argv[1:] != ["provision"]:
        return 64
    try:
        provision()
    except (Exception, SystemExit):
        print("CHESS_API_ALIAS_BLOCKED stage=route", file=sys.stderr)
        return 1
    deadline = time.monotonic() + 120
    while True:
        try:
            check()
            return 0
        except ProbeFailed as exc:
            if time.monotonic() >= deadline:
                print("CHESS_API_ALIAS_BLOCKED stage=" + str(exc), file=sys.stderr)
                return 1
            time.sleep(3)
        except (Exception, SystemExit):
            print("CHESS_API_ALIAS_BLOCKED stage=internal", file=sys.stderr)
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
