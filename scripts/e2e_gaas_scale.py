#!/usr/bin/env python3
"""Prepare the scaling e2e on a local GaaS stack (`scripts/local_up.sh --gaas`) and write its GAAS_JSON.

With ``--packages-lock`` it publishes the realm's version as a release does: its list of packages to the file registry,
and the version with the list's SHA-256 to the registry's catalog, without which the portal's wizard offers no version.

Through the GaaS multisig (the deployer is its signer on a local stack) it turns the portal's test mode on
(Internet Identity bypass: deterministic test identities), and issues two vouchers of 50 credits (the creator
identity is the same every run), which the spec redeems as the founder before launching a realm from the portal:
one for the journey, one for the #58 check.

    python3 scripts/e2e_gaas_scale.py --packages-lock /tmp/realms-gaas-e2e/packages.lock.json --out /tmp/e2e/gaas.json
    GAAS_JSON=/tmp/e2e/gaas.json npx playwright test -c playwright.gaas.config.ts scale.spec.ts   (src/realm_frontend)

Inputs: ``--casals-home`` (default ``$CASALS_HOME`` or ``~/casals-home``), ``--identity`` (default local-dev).
"""
import argparse
import hashlib
import json
import os
import re
import secrets
import subprocess
from pathlib import Path

REALMS_DIR = Path(__file__).resolve().parents[1]
# skip_terms is off, explicitly (the registry keeps the flags of an earlier run): members accept the Terms to join.
FLAGS = {"test_mode": True, "ii_bypass": True, "user_self_registration": True, "skip_terms": False,
         "disable_card_billing": True}


def bindings(home: Path, orchestra: str) -> dict:
    export = home / orchestra / f"{orchestra}.local.export.json"
    if export.exists():
        found = json.loads(export.read_text()).get("bindings") or {}
        if found:
            return found
    local = json.loads((home / orchestra / f"{orchestra}.local.json").read_text())
    return {k: v for k, v in local.items() if isinstance(v, str)} | (local.get("canisters") or {})


def call(project: Path, identity: str, canister: str, method: str, arg: str, query=False) -> str:
    cmd = ["icp", "canister", "call", canister, method, arg, "-e", "local", "--identity", identity]
    out = subprocess.run(cmd + (["--query"] if query else []), cwd=project, capture_output=True, text=True,
                         timeout=300)
    if out.returncode:
        raise SystemExit(f"{method} on {canister}: {(out.stderr or out.stdout).strip()[-400:]}")
    return out.stdout


def through_multisig(project: Path, identity: str, multisig: str, canister: str, method: str, payload: dict):
    arg_json = json.dumps(json.dumps(payload))[1:-1]
    call(project, identity, multisig, "propose",
         f'(variant {{ CallCanister = record {{ canister = principal "{canister}"; method = "{method}"; '
         f'arg_json = "{arg_json}" }} }}, null)')


def issue_voucher(project: Path, identity: str, multisig: str, registry: str) -> str:
    """A new voucher of 50 credits; returns its code."""
    code = secrets.token_hex(6).upper()
    checksum = "sha256:" + hashlib.sha256(code.encode()).hexdigest()
    through_multisig(project, identity, multisig, registry, "issue_voucher", {"checksum": checksum, "credits": 50})
    return code


def publish_version(project: Path, identity: str, multisig: str, registry: str, files: str, network_url: str,
                    lock: Path):
    data = lock.read_bytes()
    version = json.loads(data)["gos_version"]
    subprocess.run(["realms", "files", "publish-release", "--version", version, "--packages-lock", str(lock),
                    "--network", network_url, "--registry", files, "--identity", identity], cwd=REALMS_DIR, check=True)
    through_multisig(project, identity, multisig, registry, "publish_version",
                     {"version": version, "packages_lock_sha256": hashlib.sha256(data).hexdigest()})
    offered = call(project, identity, registry, "list_versions", "()", query=True)
    if f'\\"version\\":\\"{version}\\"' not in offered.replace(" ", ""):
        raise SystemExit(f"the portal does not offer {version}: {offered}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--casals-home", default=os.environ.get("CASALS_HOME") or str(Path.home() / "casals-home"))
    p.add_argument("--identity", default="local-dev")
    p.add_argument("--packages-lock", type=Path, help="publish the version of this list first")
    p.add_argument("--out", default="/tmp/e2e/gaas.json")
    args = p.parse_args()
    home = Path(args.casals_home)
    project = home / "gaas" / "projects" / "gaas.local"
    gaas, product = bindings(home, "gaas"), bindings(home, "realms-product")
    network_url = re.search(r"url: (\S+)", (project / "icp.yaml").read_text()).group(1)
    port = network_url.rsplit(":", 1)[-1].rstrip("/")
    registry, multisig = gaas["realm-registry-backend"], gaas["multisig"]

    if args.packages_lock:
        publish_version(project, args.identity, multisig, registry, gaas["file-registry"], network_url,
                        args.packages_lock.resolve())
    through_multisig(project, args.identity, multisig, registry, "set_canister_config_json",
                     {"network": "local", "test_flags": FLAGS})
    # Alpha mode (scripts/e2e_gaas_alpha.py) may be left on by an earlier run of the same stack: no invitation
    # needed, and no credits taken in test mode, as the local sheet sets them.
    through_multisig(project, args.identity, multisig, registry, "set_invitation_mode", False)
    through_multisig(project, args.identity, multisig, registry, "configure", {"can_test_mode": True})
    flags = call(project, args.identity, registry, "get_runtime_flags", "()", query=True)
    if '\\"test_mode_ii_bypass\\":true' not in flags:
        raise SystemExit(f"the portal's test mode did not turn on: {flags}")

    codes = [issue_voucher(project, args.identity, multisig, registry) for _ in range(2)]

    out = {
        "network_url": network_url,
        "portal_url": f"http://{gaas['realm-registry-frontend']}.localhost:{port}",
        "registry": registry,
        "installer": gaas["realm-installer"],
        "conductor": gaas.get("casals-backend", ""),
        "token_ledger": product.get("token-backend", ""),
        "voucher_code": codes[0],
        "live_voucher_code": codes[1],
        "realm_name": os.environ.get("SCALE_REALM", f"scale-{secrets.token_hex(2)}"),
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
