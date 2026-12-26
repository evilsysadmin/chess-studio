#!/usr/bin/env python3
"""One tested home for the staging-generation checks used by Deploy to staging.

Before this script the workflow carried the same ideas as inline bash/Python in
four different styles: "is this still main HEAD?", "does surface X serve this
SHA yet?", the N/N/N backend/frontend/Worker parity and the prebuilt-dist
identity. Each subcommand here is small, deterministic and self-tested.

  main-head       --sha SHA [--github-output F]         superseded=true|false
  dist-identity   --sha SHA [--path frontend/dist/release.json]
  wait            --sha SHA --surfaces frontend,backend,worker [--root]
  watch-committed --sha SHA [--github-output F]          converged=true|false

URLs come from STAGING_URL, STAGING_API_URL and STAGING_AI_URL.
"""
from __future__ import annotations

import argparse
import json
import hashlib
import os
import pathlib
import re
import subprocess
import sys
import time
import tempfile
import unicodedata
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from cloudflare_health_contract import validate_health_payload  # noqa: E402

SHA_RE = re.compile(r"^[0-9a-f]{40}$")
DEFAULT_URLS = {
    "STAGING_URL": "https://staging.chess-studio.shadowops.dpdns.org",
    "STAGING_API_URL": "https://chess-studio-api-staging.shadowops.dpdns.org/api",
    "STAGING_AI_URL": "https://ai-staging.shadowops.dpdns.org",
}
SURFACES = ("backend", "frontend", "worker")

# fetch(url) -> (status, body text); status 0 on transport errors.
Fetcher = Callable[[str], "tuple[int, str]"]


class GenerationError(RuntimeError):
    pass


def url(name: str) -> str:
    return (os.environ.get(name) or DEFAULT_URLS[name]).rstrip("/")


def valid_sha(value: str) -> str:
    sha = str(value or "").strip().lower()
    if not SHA_RE.match(sha):
        raise GenerationError(f"SHA no es un commit completo: {value!r}")
    return sha


def http_fetch(target: str, *, accept: str = "application/json", timeout: float = 15.0) -> tuple[int, str]:
    # Cloudflare's bot rules reject urllib's default User-Agent with 403.
    request = Request(target, headers={
        "Accept": accept,
        "Cache-Control": "no-cache, no-store",
        "User-Agent": "chess-studio-staging-generation/1",
    })
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", errors="replace")
    except HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace")
    except (URLError, TimeoutError, OSError):
        return 0, ""


def build_of(body: str) -> str:
    try:
        payload = json.loads(body)
    except (TypeError, json.JSONDecodeError):
        return "unreadable"
    if not isinstance(payload, dict):
        return "unreadable"
    return str(payload.get("build") or "missing").lower()


def surface_url(surface: str, sha: str) -> str:
    if surface == "backend":
        return f"{url('STAGING_API_URL')}/release?sha={sha}"
    if surface == "frontend":
        return f"{url('STAGING_URL')}/release.json?sha={sha}"
    if surface == "worker":
        return f"{url('STAGING_AI_URL')}/health"
    raise GenerationError(f"superficie desconocida: {surface}")


def observe(surface: str, sha: str, fetch: Fetcher) -> tuple[bool, str]:
    """(ok, human description) for one surface serving ``sha``."""
    status, body = fetch(surface_url(surface, sha))
    build = build_of(body) if status == 200 else "unreachable"
    ok = status == 200 and build == sha
    if ok and surface == "worker":
        errors = validate_health_payload(json.loads(body))
        if errors:
            return False, f"worker={build} (contrato /health: {'; '.join(errors)})"
    return ok, f"{surface}={build} (HTTP {status or 'error'})"


def wait_for_surfaces(
    sha: str,
    surfaces: list[str],
    *,
    attempts: int,
    interval: float,
    fetch: Fetcher = http_fetch,
    sleep: Callable[[float], None] = time.sleep,
    root: bool = False,
) -> bool:
    for attempt in range(1, attempts + 1):
        results = [observe(surface, sha, fetch) for surface in surfaces]
        if all(ok for ok, _ in results):
            if not root:
                print(f"Staging sirve {sha} en {', '.join(surfaces)}")
                return True
            status, _ = fetch(f"{url('STAGING_URL')}/")
            if status == 200:
                print(f"Staging sirve {sha} en {', '.join(surfaces)} con raíz HTTP 200")
                return True
            # The release receipt may propagate before the Pages root. A
            # transient 503/transport error must consume the remaining polling
            # budget, not fail a correctly deployed SHA on the first mismatch.
            detail = f"frontend raíz HTTP {status or 'error'} (esperado 200)"
        else:
            detail = ", ".join(text for _, text in results)
        print(f"Aún no converge: {detail}; esperado {sha} (intento {attempt}/{attempts})")
        if attempt < attempts:
            sleep(interval)
    print(f"::error::{'/'.join(surfaces)} no sirvió {sha} con raíz HTTP 200 tras {attempts} intentos" if root
          else f"::error::{'/'.join(surfaces)} no sirvió {sha} tras {attempts} intentos")
    return False


def current_main(runner: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> str:
    # GitHub/DNS can stall a read-only probe indefinitely. This is a release
    # boundary: an unproven HEAD may not authorize Cloudflare or OCI mutations.
    try:
        result = runner(
            ["git", "ls-remote", "origin", "refs/heads/main"],
            capture_output=True, text=True, check=False, timeout=10,
        )
    except subprocess.TimeoutExpired as exc:
        raise GenerationError("Timeout consultando main HEAD (10s)") from exc
    if result.returncode != 0:
        raise GenerationError("git ls-remote main falló; no hay SHA acreditado")
    head = (result.stdout or "").split()[0] if (result.stdout or "").split() else ""
    if not SHA_RE.fullmatch(head):
        raise GenerationError(f"No pude resolver un main HEAD válido: {head or '<vacío>'}")
    return head


def write_output(path: str | None, **values: str) -> None:
    lines = "".join(f"{key}={value}\n" for key, value in values.items())
    if path:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(lines)
    sys.stdout.write(lines)


def dist_identity(sha: str, path: pathlib.Path) -> bool:
    try:
        return build_of(path.read_text(encoding="utf-8")) == sha
    except OSError:
        return False


def player_notes_identity(sha: str, path: pathlib.Path) -> bool:
    """Verify the exact staging artifact's optional metadata before publication."""
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        entry = manifest["files"]["release-notes.json"]
        notes = path.with_name("release-notes.json")
        if notes.is_symlink() or not notes.is_file() or type(entry["bytes"]) is not int:
            return False
        if not 0 < notes.stat().st_size == entry["bytes"] <= 4096:
            return False
        data = notes.read_bytes()
        def unique(pairs):
            obj = {}
            for key, value in pairs:
                if key in obj:
                    raise ValueError("duplicate notes key")
                obj[key] = value
            return obj
        value = json.loads(data, object_pairs_hook=unique)
        if (set(entry) != {"bytes", "sha256"} or manifest.get("build") != sha
                or set(value) != {"schema", "source_sha", "entries"}
                or value["source_sha"] != sha or type(value["schema"]) is not int or value["schema"] != 1
                or not isinstance(value["entries"], list) or len(value["entries"]) > 12
                or hashlib.sha256(data).hexdigest() != entry["sha256"]):
            return False
        seen = set()
        for row in value["entries"]:
            if (not isinstance(row, dict) or set(row) != {"id", "kind", "text"}
                    or not isinstance(row["id"], str) or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", row["id"])
                    or row["id"] in seen or row["kind"] not in ("new", "improvement", "fix")):
                return False
            text = row["text"]
            if (not isinstance(text, str) or not 1 <= len(text) <= 160 or text != text.strip()
                    or "<" in text or ">" in text or "://" in text
                    or any(unicodedata.category(c).startswith("C") for c in text)):
                return False
            seen.add(row["id"])
        return True
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False


def watch_committed(
    sha: str,
    *,
    attempts: int,
    interval: float,
    main_every: int,
    fetch: Callable[[str], "tuple[int, str]"],
    accredited: Callable[[], bool],
    main_head: Callable[[], str],
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """Zero-cost fast path: the host publishes /_deploy/committed only after its
    post-cutover attestations pass; a rollback restores the previous SHA."""
    for attempt in range(1, attempts + 1):
        status, body = fetch(f"{url('STAGING_API_URL')}/_deploy/committed?probe={attempt}")
        if status == 200 and body.strip().lower() == sha and accredited():
            # A marker/attestation can become stale when another PR lands
            # while the watcher polls. Never issue convergence credit for a
            # generation that is no longer the current main HEAD. An
            # unavailable HEAD is also not a valid authorization.
            try:
                return main_head() == sha
            except GenerationError:
                return False
        if attempt % main_every == 0:
            try:
                if main_head() != sha:
                    return False
            except GenerationError:
                pass
        if attempt < attempts:
            sleep(interval)
    return False


def backend_accredited(sha: str) -> bool:
    script = pathlib.Path(__file__).resolve().parent / "verify_backend_staging.py"
    result = subprocess.run(
        [sys.executable, str(script), "--api-url", url("STAGING_API_URL"), "--sha", sha,
         "--attempts", "1", "--interval", "0"],
        capture_output=True, text=True, check=False,
    )
    return result.returncode == 0


def needs_oci_fallback(sha: str, head: str, accredited: Callable[[], bool]) -> bool:
    """Only current main without full public accreditation may use OCI SDK."""
    return head == sha and not accredited()


def self_test() -> None:
    sha = "a" * 40
    other = "b" * 40
    health = {"ok": True, "service": "chess-studio-narrative-ai", "build": sha,
              "model": "@cf/qwen/qwen3-30b-a3b-fp8",
              "models": {k: "@cf/qwen/qwen3-30b-a3b-fp8" for k in ("comments", "player_portrait", "analysis")}}

    def fake(served: dict[str, str], *, root_status: int = 200) -> Fetcher:
        def fetch(target: str) -> tuple[int, str]:
            if target.endswith("/health"):
                return 200, json.dumps({**health, "build": served["worker"]})
            if "/release.json" in target:
                return 200, json.dumps({"build": served["frontend"]})
            if "/release?" in target:
                return 200, json.dumps({"build": served["backend"]})
            if target.endswith("/"):
                return root_status, ""
            return 404, ""
        return fetch

    quiet = lambda _seconds: None  # noqa: E731
    all_new = {"backend": sha, "frontend": sha, "worker": sha}
    assert wait_for_surfaces(sha, list(SURFACES), attempts=1, interval=0, fetch=fake(all_new), sleep=quiet)
    assert not wait_for_surfaces(sha, list(SURFACES), attempts=2, interval=0,
                                 fetch=fake({**all_new, "worker": other}), sleep=quiet)
    assert wait_for_surfaces(sha, ["frontend"], attempts=1, interval=0,
                             fetch=fake({**all_new, "backend": other}), sleep=quiet)
    assert not wait_for_surfaces(sha, ["frontend"], attempts=1, interval=0,
                                 fetch=fake(all_new, root_status=503), sleep=quiet, root=True)
    # Pages can publish the exact release.json receipt slightly before the
    # root CDN route. Retry the 503 but never accept it as green.
    root_hits = {"n": 0}
    def transient_root(target: str) -> tuple[int, str]:
        if target.endswith("/"):
            root_hits["n"] += 1
            return (503 if root_hits["n"] < 3 else 200), ""
        return fake(all_new)(target)
    assert wait_for_surfaces(sha, ["frontend"], attempts=3, interval=0,
                             fetch=transient_root, sleep=quiet, root=True)
    assert root_hits["n"] == 3
    root_hits["n"] = 0
    assert not wait_for_surfaces(sha, ["frontend"], attempts=2, interval=0,
                                 fetch=transient_root, sleep=quiet, root=True)
    assert root_hits["n"] == 2, "un root sin 200 nunca acredita el deploy"
    # A green root cannot conceal a stale frontend release receipt.
    assert not wait_for_surfaces(sha, ["frontend"], attempts=2, interval=0,
                                 fetch=fake({**all_new, "frontend": other}), sleep=quiet, root=True)
    # A Worker serving the SHA but with broken routing is not converged.
    broken = lambda target: (200, json.dumps({**health, "models": {}})) if target.endswith("/health") else fake(all_new)(target)  # noqa: E731
    assert not observe("worker", sha, broken)[0]
    # Converges on a later attempt.
    calls = {"n": 0}

    def late(target: str) -> tuple[int, str]:
        calls["n"] += 1
        return fake(all_new if calls["n"] > 3 else {**all_new, "backend": other})(target)
    assert wait_for_surfaces(sha, list(SURFACES), attempts=3, interval=0, fetch=late, sleep=quiet)

    assert build_of("not json") == "unreadable" and build_of("{}") == "missing"
    tmp = pathlib.Path(os.environ.get("RUNNER_TEMP") or "/tmp") / "staging-generation-selftest.json"
    tmp.write_text(json.dumps({"build": sha.upper()}), encoding="utf-8")
    assert dist_identity(sha, tmp) and not dist_identity(other, tmp)
    assert not dist_identity(sha, tmp.with_suffix(".missing"))
    with tempfile.TemporaryDirectory() as note_dir:
        path = pathlib.Path(note_dir) / "release.json"
        data = json.dumps({"schema": 1, "source_sha": sha, "entries": []}).encode()
        path.write_text(json.dumps({"build": sha, "files": {"release-notes.json":
            {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}}}))
        notes = path.with_name("release-notes.json")
        notes.write_bytes(data)
        assert player_notes_identity(sha, path)
        assert not player_notes_identity(other, path)
        notes.write_bytes(data + b"x")
        assert not player_notes_identity(sha, path)


    class Done:
        def __init__(self, out: str, returncode: int = 0) -> None:
            self.stdout = out
            self.returncode = returncode
    seen_kwargs = {}
    def good_head(*_args, **kwargs):
        seen_kwargs.update(kwargs)
        return Done(f"{sha}\trefs/heads/main\n")
    assert current_main(good_head) == sha
    assert seen_kwargs.get("timeout") == 10 and seen_kwargs.get("check") is False
    for failed in (Done(""), Done(f"{sha}\trefs/heads/main\n", 128)):
        try:
            current_main(lambda *a, **k: failed)
        except GenerationError:
            pass
        else:
            raise AssertionError("failed/empty git probe allowed a deploy")
    def stalled_git(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(cmd="git ls-remote", timeout=10)
    try:
        current_main(stalled_git)
    except GenerationError as exc:
        assert "Timeout" in str(exc)
    else:
        raise AssertionError("hanging Git main probe allowed a deploy")

    committed = lambda body: (lambda _target: (200, body))  # noqa: E731
    assert watch_committed(sha, attempts=2, interval=0, main_every=8, fetch=committed(sha + "\n"),
                           accredited=lambda: True, main_head=lambda: sha, sleep=quiet)
    assert not watch_committed(sha, attempts=2, interval=0, main_every=8, fetch=committed(sha),
                               accredited=lambda: False, main_head=lambda: sha, sleep=quiet)
    # The commit marker and backend proof alone cannot accredit an obsolete
    # generation. Verify main HEAD at the *moment of success*, not only at
    # the periodic stale checks; otherwise a newer merge can race the return.
    assert not watch_committed(sha, attempts=2, interval=0, main_every=8,
                               fetch=committed(sha), accredited=lambda: True,
                               main_head=lambda: other, sleep=quiet)
    def inaccessible_head() -> str:
        raise GenerationError("GitHub main unavailable")
    assert not watch_committed(sha, attempts=2, interval=0, main_every=8,
                               fetch=committed(sha), accredited=lambda: True,
                               main_head=inaccessible_head, sleep=quiet)
    def must_not_probe_head() -> str:
        raise AssertionError("HEAD probe on unaccredited watcher marker")
    assert not watch_committed(sha, attempts=2, interval=0, main_every=8,
                               fetch=committed(other), accredited=lambda: True,
                               main_head=must_not_probe_head, sleep=quiet)
    assert not watch_committed(sha, attempts=2, interval=0, main_every=8,
                               fetch=committed(sha), accredited=lambda: False,
                               main_head=must_not_probe_head, sleep=quiet)

    seen = {"n": 0}

    def head() -> str:
        seen["n"] += 1
        return other
    assert not watch_committed(sha, attempts=20, interval=0, main_every=2, fetch=committed(other),
                               accredited=lambda: True, main_head=head, sleep=quiet)
    assert seen["n"] == 1, "un main nuevo corta la espera en la primera comprobación"
    assert not needs_oci_fallback(sha, other, lambda: (_ for _ in ()).throw(AssertionError("stale probed")))
    assert not needs_oci_fallback(sha, sha, lambda: True)
    assert needs_oci_fallback(sha, sha, lambda: False)

    try:
        valid_sha("abc")
        raise AssertionError("SHA corto debería fallar")
    except GenerationError:
        pass
    # Strict HEAD probe is used just before an OCI command, never for admission.
    # The existing informational mode still exits zero for an old generation.
    from unittest.mock import patch
    with patch(f"{__name__}.current_main", return_value=other):
        assert main(["main-head", "--sha", sha]) == 0
        assert main(["main-head", "--sha", sha, "--fail-stale"]) == 87
    with patch(f"{__name__}.current_main", return_value=sha):
        assert main(["main-head", "--sha", sha, "--fail-stale"]) == 0
    print("staging-generation self-test OK")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--self-test", action="store_true")
    sub = parser.add_subparsers(dest="command")
    p = sub.add_parser("main-head")
    p.add_argument("--sha", required=True)
    p.add_argument("--probe-backend", action="store_true")
    p.add_argument("--fail-stale", action="store_true", help="return 87 for superseded main HEAD")
    p.add_argument("--github-output")
    p = sub.add_parser("dist-identity")
    p.add_argument("--sha", required=True)
    p.add_argument("--path", default="frontend/dist/release.json")
    p.add_argument("--require-player-notes", "--notes", action="store_true")
    p = sub.add_parser("wait")
    p.add_argument("--sha", required=True)
    p.add_argument("--surfaces", required=True)
    p.add_argument("--attempts", type=int, default=60)
    p.add_argument("--interval", type=float, default=5.0)
    p.add_argument("--root", action="store_true", help="exige también HTTP 200 en la raíz del frontend")
    p = sub.add_parser("watch-committed")
    p.add_argument("--sha", required=True)
    p.add_argument("--attempts", type=int, default=48)
    p.add_argument("--interval", type=float, default=1.0)
    p.add_argument("--main-every", type=int, default=8)
    p.add_argument("--github-output")
    args = parser.parse_args(argv)

    if args.self_test:
        self_test()
        return 0
    try:
        if args.command == "main-head":
            sha = valid_sha(args.sha)
            head = current_main()
            superseded = head != sha
            if superseded:
                print(f"::notice title=Staging superseded::{sha} != main {head}; sin mutación.")
            extra = {"requires_sdk": str(needs_oci_fallback(sha, head, lambda: backend_accredited(sha))).lower()} if args.probe_backend else {}
            write_output(args.github_output, superseded=str(superseded).lower(), current_main=head, **extra)
            return 87 if superseded and args.fail_stale else 0
        if args.command == "dist-identity":
            sha, path = valid_sha(args.sha), pathlib.Path(args.path)
            return 0 if dist_identity(sha, path) and (not args.require_player_notes or player_notes_identity(sha, path)) else 1
        if args.command == "wait":
            surfaces = [s.strip() for s in args.surfaces.split(",") if s.strip()]
            unknown = sorted(set(surfaces) - set(SURFACES))
            if not surfaces or unknown:
                raise GenerationError(f"superficies inválidas: {args.surfaces}")
            ok = wait_for_surfaces(valid_sha(args.sha), surfaces, attempts=args.attempts,
                                   interval=args.interval, root=args.root)
            return 0 if ok else 1
        if args.command == "watch-committed":
            sha = valid_sha(args.sha)
            converged = watch_committed(
                sha, attempts=args.attempts, interval=args.interval, main_every=args.main_every,
                fetch=lambda target: http_fetch(target, accept="text/plain", timeout=2.0),
                accredited=lambda: backend_accredited(sha), main_head=current_main,
            )
            if converged:
                print(f"::notice title=OCI zero-cost fast-path::{sha} acreditado completamente por watcher.")
            else:
                print("::warning title=OCI fallback::Watcher no quedó acreditado; uso Run Command.")
            write_output(args.github_output, converged=str(converged).lower())
            return 0
        parser.print_help()
        return 2
    except GenerationError as exc:
        print(f"::error::{exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
