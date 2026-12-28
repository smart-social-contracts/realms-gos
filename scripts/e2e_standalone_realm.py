#!/usr/bin/env python3
"""Deploy one standalone realm (a realm_backend, a realm_frontend and a test token ledger) on the replica of a local
`scripts/up.sh -e local` product install, the way an installer does, without Casals.

The script plays the installer: it creates the canisters, writes the frontend's
``canister_ids.js``, lets the backend publish into the frontend, then runs the installer's setup
steps: ``install`` (network ``local``, the founder), ``realm`` (the name) and ``infrastructure`` (the
product's file registry and marketplace), and names the realm registry that lists the realm. The founder is a fresh Ed25519 key: its 32-byte seed goes into the output
file so the browser test can sign as the founder. Marketplace approval stays on. Still in setup, it chooses that one
officer decides for the root department, and makes the invite code the specs' people join with (``invite_code``).

Then it installs the extensions, as an operator does with `realms extension install`: the core ones
and the ``--codex``'s dependencies, each at the version and digest the list of the realm's release gives
(``extension_install``), with their registry ``frontend/`` files served from the frontend under
``/ext/<id>/<version>/``. On a local network the script first writes the list of this checkout, as `realms local`
does: without it the realm's page runs no extension inside itself. The realm pins the list's digests.
``extension_install`` keeps only the manifest and backend; the bundles are the installer's job.

    python3 scripts/e2e_standalone_realm.py --out /tmp/e2e/realm.json

Inputs (all optional): ``--casals-home`` (default ``$CASALS_HOME`` or ``~/casals-home``), the
``--identity`` that pays (default ``local-dev``, the one `up.sh -e local` funds), ``--name``.
Needs the build `up.sh` leaves behind: ``.basilisk/realm_backend/realm_backend.wasm`` and
``src/realm_frontend/dist``.
"""

import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "cli"))

from realms.cli.commands.extension import _dfx_call, _upload_one_file  # noqa: E402
from realms.cli.commands.files import checkout_packages  # noqa: E402
from realms.cli.package_digest import (LOCK_NAME, bare_version, build_lock, is_local_network, lock_entries,  # noqa: E402
                                      lock_namespace, read_lock, registry_caller, registry_lock,
                                      registry_package_digest)
from realms.cli.realm_api import call_op  # noqa: E402
from token_ledger import LEDGER_WASM, fetch_ledger_wasm  # noqa: E402

ORCHESTRA = "realms-product"
# The realm's own list, so every extension the wizard's launch installs is installed here with its frontend.
CORE_EXTENSIONS = tuple(json.loads((ROOT / "core-extensions.json").read_text())["core_extensions"])
# The modules of the made-up releases that proposals.spec.ts and extensions-ops.spec.ts have the realm accept.
RELEASES_OF_THE_SPECS = [f"sha256:{byte * 32}" for byte in ("ab", "cd")]
# The ledger the realm's treasury pays through is the test token ledger (scripts/token_ledger.py pins its release); to test
# another, change it there and its candid init argument here.
LEDGER_INIT = (
    '(record { name = "E2E token"; symbol = "E2E"; decimals = 8 : nat8; total_supply = 0 : nat; '
    "fee = 10_000 : nat; test = opt true })"
)
# What people accept before they join, as a realm registry gives it (gos-as-a-service, core/legal_texts.py).
JOIN_TEXT = {"success": True, "doc": "join", "version": 1, "text": "# Before you join the test\n…", "versions": [1], "blocks": [
    {"kind": "title", "text": "Before you join the test"},
    {"kind": "text", "runs": [{"text": "This is a test. "}, {"text": "Be kind.", "bold": True}, {"text": " <b>No</b> markup."}]},
    {"kind": "box", "runs": [{"text": "I accept the "}, {"text": "test terms", "href": "https://example.org/terms"}]},
    {"kind": "button", "text": "Go on"}]}
ED25519_DER_PREFIX = bytes.fromhex("302a300506032b6570032100")
ICP_YAML = """\
# Written by scripts/e2e_standalone_realm.py: a standalone realm on the product's local replica.
networks:
  - name: local
    mode: connected
    url: {url}
    root-key: fetch

environments:
  - name: local
    network: local

canisters:
  - name: realm_backend
    recipe:
      type: "@dfinity/prebuilt@v2.0.0"
      configuration:
        path: artifacts/realm_backend.wasm
    init_args: '("")'
  - name: test_ledger
    recipe:
      type: "@dfinity/prebuilt@v2.0.0"
      configuration:
        path: artifacts/ledger.wasm
    init_args: '{ledger_init}'
  - name: realm_registry
    recipe:
      type: "@dfinity/prebuilt@v2.0.0"
      configuration:
        path: artifacts/realm_registry.wasm
  - name: realm_frontend
    recipe:
      type: "@dfinity/asset-canister@v2.2.0"
      configuration:
        dir: frontend
"""


def leb(number: int) -> bytes:
    """Signed LEB128, which is also unsigned LEB128 for the lengths below."""
    out = []
    while number > 63:
        out.append(number & 127 | 128)
        number >>= 7
    return bytes([*out, number])


def registry_wasm(answer: str) -> bytes:
    """A canister whose only method, the query ``get_legal_text``, always replies ``answer``."""
    def sized(data):
        return leb(len(data)) + data

    text = answer.encode()
    reply = b"DIDL\0\1\x71" + sized(text)
    imports = [("msg_reply_data_append", 0), ("msg_reply", 1)]
    sections = {
        1: b"\2" + b"\x60\2\x7f\x7f\0" + b"\x60\0\0",
        2: b"\2" + b"".join(sized(b"ic0") + sized(name.encode()) + b"\0" + bytes([kind]) for name, kind in imports),
        3: b"\1\1",
        5: b"\1\0\1",
        7: b"\1" + sized(b"canister_query get_legal_text") + b"\0\2",
        10: b"\1" + sized(b"\0\x41\0\x41" + leb(len(reply)) + b"\x10\0\x10\1\x0b"),
        11: b"\1\0\x41\0\x0b" + sized(reply),
    }
    return b"\0asm\1\0\0\0" + b"".join(bytes([number]) + sized(data) for number, data in sections.items())


def principal_text(blob: bytes) -> str:
    raw = zlib.crc32(blob).to_bytes(4, "big") + blob
    text = base64.b32encode(raw).decode().lower().rstrip("=")
    return "-".join(text[i:i + 5] for i in range(0, len(text), 5))


def founder_key():
    key = Ed25519PrivateKey.generate()
    seed = key.private_bytes_raw()
    public = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    principal = principal_text(hashlib.sha224(ED25519_DER_PREFIX + public).digest() + b"\x02")
    return seed.hex(), principal


def icp(project: Path, *args: str, timeout: int = 900) -> str:
    proc = subprocess.run(["icp", *args], cwd=project, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        sys.exit(f"icp {' '.join(args)} failed:\n{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}")
    return proc.stdout


def codex_dependencies(codex: str) -> list:
    manifest = ROOT / "codices" / "codices" / codex / "manifest.json"
    if not manifest.exists():
        sys.exit(f"{manifest} is missing: check out the codices submodule")
    return list(json.loads(manifest.read_text()).get("dependencies") or [])


def write_list(registry: str, version: str, url: str, identity: str) -> dict:
    data = build_lock(lock_entries(checkout_packages(ROOT)), version)
    with tempfile.NamedTemporaryFile() as file:
        file.write(data)
        file.flush()
        if _upload_one_file(registry, lock_namespace(version), LOCK_NAME, file.name, url, identity) == "failed":
            sys.exit(f"the list of {version} did not reach the registry")
    return read_lock(data, version)


def published_digest(call, namespace: str, expected: str, wait: int) -> str:
    until = time.monotonic() + wait
    while True:
        try:
            return registry_package_digest(call, namespace, expected=expected)
        except ValueError as e:
            if time.monotonic() > until:
                sys.exit(str(e))
        time.sleep(3)


def copy_frontend(registry: str, ext: str, version: str, dest: Path, url: str, identity: str) -> int:
    """Write the registry's ``ext/<ext>/<version>/frontend/**`` files under ``dest``; return the count."""
    namespace = f"ext/{ext}/{version}"
    query = json.dumps(json.dumps({"namespace": namespace}))
    files = json.loads(_dfx_call(registry, "list_files", f"({query})", url, identity, is_query=True))
    count = 0
    for entry in files:
        path = entry["path"]
        if not path.startswith("frontend/"):
            continue
        data, offset, eof = b"", 0, False
        while not eof:  # get_file runs out of instructions on large bundles; read in chunks
            arg = json.dumps(json.dumps({"namespace": namespace, "path": path, "offset": offset,
                                         "length": 512 * 1024}))
            reply = json.loads(_dfx_call(registry, "get_file_chunk", f"({arg})", url, identity, is_query=True))
            if "error" in reply:
                sys.exit(f"{namespace}/{path}: {reply['error']}")
            data += base64.b64decode(reply["content_b64"])
            offset, eof = offset + reply["length"], reply["eof"] or reply["length"] == 0
        target = dest / "ext" / ext / version / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        count += 1
    return count


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--casals-home", default=os.environ.get("CASALS_HOME") or str(Path.home() / "casals-home"))
    parser.add_argument("--identity", default="local-dev")
    parser.add_argument("--name", default="E2E Realm")
    parser.add_argument("--project", default="/tmp/e2e/standalone-realm", help="icp project directory (recreated)")
    parser.add_argument("--out", default="/tmp/e2e/realm.json")
    parser.add_argument("--codex", default="syntropia", help="install this codex's dependencies ('' for none)")
    parser.add_argument("--wait", type=int, default=0, help="seconds to wait for a package still being published")
    parser.add_argument("--realm-registry", default="", help="the realm registry that lists the realm (by default a small one of "
                        "its own, which only answers what people accept before they join)")
    parser.add_argument("--no-extensions", action="store_true", help="leave the realm without extensions")
    opts = parser.parse_args()

    orch = Path(opts.casals_home) / ORCHESTRA
    bindings = json.loads((orch / f"{ORCHESTRA}.local.json").read_text())
    payload = json.loads((orch / f"{ORCHESTRA}.local.export.json").read_text())
    export = payload.get("bindings") or {
        c["name"]: c["canister_id"]
        for section in payload.get("sections", []) for stand in section.get("stands", [])
        for c in stand.get("canisters", []) if c.get("canister_id")}
    url = bindings.get("network_url") or "http://127.0.0.1:8000"
    port = url.rsplit(":", 1)[-1]
    registry, marketplace = (export.get(n, "") for n in ("fleet-file-registry", "marketplace-backend"))
    if not registry or not marketplace:
        sys.exit(f"the product export has no fleet-file-registry / marketplace-backend: {sorted(export)}")

    wasm = ROOT / ".basilisk" / "realm_backend" / "realm_backend.wasm"
    ledger_wasm = ROOT / LEDGER_WASM
    dist = ROOT / "src" / "realm_frontend" / "dist"
    fetch_ledger_wasm(ledger_wasm)
    for path in (wasm, ledger_wasm, dist / "index.html"):
        if not path.exists():
            sys.exit(f"{path} is missing: run scripts/up.sh -e local (or its build) first")

    project = Path(opts.project)
    shutil.rmtree(project, ignore_errors=True)
    (project / "artifacts").mkdir(parents=True)
    shutil.copy2(wasm, project / "artifacts" / "realm_backend.wasm")
    shutil.copy2(ledger_wasm, project / "artifacts" / "ledger.wasm")
    (project / "artifacts" / "realm_registry.wasm").write_bytes(registry_wasm(json.dumps(JOIN_TEXT, ensure_ascii=False)))
    shutil.copytree(dist, project / "frontend")
    (project / "icp.yaml").write_text(ICP_YAML.format(url=url, ledger_init=LEDGER_INIT))

    ids = {}
    for name in ("realm_backend", "test_ledger", "realm_registry", "realm_frontend"):
        out = icp(project, "canister", "create", name, "-e", "local", "--identity", opts.identity, "-q")
        ids[name] = out.strip().splitlines()[-1].strip()
    print(f"created {ids}")

    canister_ids = {
        "realm_backend": ids["realm_backend"],
        "file_registry": registry,
        "internet_identity": f"http://id.ai.localhost:{port}",
        "derivation_origin": "",
        "portal_url": "",
        "test_mode_ii_bypass": False,
    }
    (project / "frontend" / "canister_ids.js").write_text(
        f"globalThis.__CANISTER_IDS = {json.dumps(canister_ids)};\n")

    print("icp deploy realm_backend test_ledger realm_registry realm_frontend")
    icp(project, "deploy", "-e", "local", "--identity", opts.identity, "--yes")

    # The backend writes installed extension frontends into the asset canister.
    icp(project, "canister", "call", ids["realm_frontend"], "grant_permission",
        f'(record {{ to_principal = principal "{ids["realm_backend"]}"; permission = variant {{ Commit }} }})',
        "-e", "local", "--identity", opts.identity)

    seed, founder = founder_key()

    def step(**values):
        reply = call_op(ids["realm_backend"], "setup_step", values, network=url, identity=opts.identity,
                        timeout=300)
        if not reply.get("ok"):
            sys.exit(f"setup_step {values.get('step')}: {reply.get('error')}")
        print(f"setup_step {values['step']}: {reply.get('done')}")

    step(step="install", network="local", founder=founder)
    # The passport extension checks with an outside service; its test flag makes the check pass for the UI e2e.
    step(step="realm", name=opts.name, test_flags={"test_mode_skip_passport_zkproof": True})
    step(step="infrastructure", frontend_canister_id=ids["realm_frontend"], file_registry_canister_id=registry,
         marketplace_canister_id=marketplace)
    # Approval stays on: each install names the digest of what the registry holds, which the setup authority approves.

    def setup_op(name, args):
        reply = call_op(ids["realm_backend"], name, args, network=url, identity=opts.identity, timeout=300)
        if not reply.get("ok") or reply.get("requires_vote"):
            sys.exit(f"{name}: {reply.get('error') or reply}")
        return reply

    # The journeys are about land, budgets and courts, not about who decides: in setup one officer is chosen to decide
    # for the root department, as a founder may choose, and that choice stands over the policy the codex declares
    # when the wizard installs it (api.orgs.bring_policies). root-vote.spec.ts puts the root to a vote and back.
    setup_op("host_registry", {"registry": opts.realm_registry or ids["realm_registry"]})
    root = setup_op("setup_state", {})["root_policy"]["department"]
    setup_op("department_set_policy", {"department": root, "m": 1, "n": 1})
    print(f"department_set_policy {root} 1 of 1")
    # The realm takes members by invitation (syntropia): one code, made in setup, for the people the specs make.
    invite_code = setup_op("invite_create", {"max_uses": 50})["invite"]["code"]

    installed = {}
    if not opts.no_extensions:
        wanted = list(CORE_EXTENSIONS) + [e for e in (codex_dependencies(opts.codex) if opts.codex else [])
                                          if e not in CORE_EXTENSIONS]
        status = call_op(ids["realm_backend"], "status", {}, network=url, identity=opts.identity, read=True)
        release = bare_version(status["version"])
        call = registry_caller(registry, url, opts.identity)
        listed = write_list(registry, release, url, opts.identity) if is_local_network(url) else registry_lock(call, release)
        if listed is None:
            sys.exit(f"release {release} lists no packages, and {url} is no local replica: this checkout's list "
                     "would vouch for nothing")
        step(step="trust_policy",
             trusted_approvers=sorted({entry["digest"] for entry in listed.values()}) + RELEASES_OF_THE_SPECS)
        for ext in wanted:
            entry = listed.get(ext)
            if entry is None:
                sys.exit(f"{ext} is not in the list of release {release}")
            version = entry["version"]
            checksum = published_digest(call, f"ext/{ext}/{version}", entry["digest"], opts.wait)
            print(f"extension {ext} {version}: {checksum}")
            reply = call_op(ids["realm_backend"], "extension_install",
                            {"extension": ext, "version": version, "checksum": checksum},
                            network=url, identity=opts.identity, timeout=300)
            if not reply.get("ok") or reply.get("proposal"):
                sys.exit(f"extension_install {ext} {version}: {reply}")
            files = copy_frontend(registry, ext, version, project / "frontend", url, opts.identity)
            installed[ext] = version
            print(f"extension {ext} {version}: installed, {files} frontend files")
        print("icp deploy realm_frontend (extension frontends)")
        icp(project, "deploy", "realm_frontend", "-e", "local", "--identity", opts.identity, "--yes")

    out = {
        "network_url": url,
        "realm_url": f"http://{ids['realm_frontend']}.localhost:{port}",
        "realm_backend": ids["realm_backend"],
        "realm_frontend": ids["realm_frontend"],
        "file_registry": registry,
        "marketplace": marketplace,
        "token_ledger": ids["test_ledger"],
        "founder": founder,
        "founder_seed": seed,
        "invite_code": invite_code,
        "join_text": JOIN_TEXT,
        "name": opts.name,
        "identity": opts.identity,
        "codex": opts.codex,
        "extensions": installed,
    }
    Path(opts.out).parent.mkdir(parents=True, exist_ok=True)
    Path(opts.out).write_text(json.dumps(out, indent=2) + "\n")
    print(f"standalone realm {out['realm_url']}  (founder {founder}) -> {opts.out}")


if __name__ == "__main__":
    main()
