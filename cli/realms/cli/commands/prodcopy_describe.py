"""``realms prodcopy describe``: read production into one JSON manifest.

A *minimum copy of prod* starts from exactly what prod runs: the same release of
every canister, the same sheet, the same settings. ``describe`` writes that down,
with anonymous reads only:

- **membership** of each orchestra from the Casals monitor's
  ``/v1/<conductor>/cycles`` (the conductor's own ``orchestra_get`` refuses
  anonymous callers). A monitor that asks for a key gets the one in
  ``CASALS_MONITOR_KEY``: the operator's token, which reads every orchestra, or
  one conductor's read key (``monitor_key_get``, or Settings → Monitor in
  Casals), which reads that orchestra only. It is sent as a bearer, never
  recorded, and a monitor that refuses says which is missing;
- **what runs** from ``icp canister status --public`` (module hash, controllers);
- **what the sheet pins** from the sheet itself, and **which published artifact
  produces the live hash**, from the releases' ``checksums.txt``. The IC reports
  the sha256 of whatever bytes ``install_code`` received, so a live hash is
  matched against both the module (decompressed) and the ``.wasm.gz`` digest;
- the realm registry's **configuration, flags and version catalog**, from its
  public queries.

Nothing personal is read: no members, credits, vouchers or invitation codes.

``ProdReader(record=...)`` keeps every reply it receives, and ``ReplayReader``
answers from such a recording, so ``describe`` runs offline in the tests.
``realms prodcopy apply`` (``prodcopy_local``) builds a copy from the manifest.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import requests

MANIFEST_VERSION = 1
MONITOR_URL = "https://service.ic-casals.tech"
# The environment variable that holds the key the monitor asks for on its per-instance routes.
MONITOR_KEY_ENV = "CASALS_MONITOR_KEY"
HTTP_TIMEOUT = 30
# How many of a repository's releases to search, newest first, for a live hash
# that the sheet's own release does not produce (an upgrade made from a copy of
# the sheet leaves the sheet behind).
RELEASE_SEARCH_DEPTH = 40
# Registry queries that answer one text value holding JSON, safe to read anonymously.
REGISTRY_TEXT_QUERIES = ("get_env_config", "get_runtime_flags", "list_versions")
REGISTRY_CANISTER = "realm-registry-backend"
# The conductor's canisters as the sheet declares them, under their canister names.
CONDUCTOR_CANISTERS = {"backend": "casals-backend", "frontend": "casals-frontend", "store": "casals-store"}


# ── reading ──────────────────────────────────────────────────────────────────


class MonitorKeyMissing(RuntimeError):
    """The monitor refused ``/v1/<conductor>/cycles``: without a key, or with one it does not take for that orchestra."""

    def __init__(self, conductor: str, sent: bool):
        if sent:
            text = (f"the Casals monitor refused the key in {MONITOR_KEY_ENV} for {conductor}: a conductor's read key "
                    "reads only its own orchestra and stops working once rotated; set the operator's token, or the "
                    "current read key of this conductor")
        else:
            text = (f"the Casals monitor asks for a key to read {conductor}: set {MONITOR_KEY_ENV} to the operator's "
                    "token, or to this conductor's read key (the query monitor_key_get, or Settings → Monitor in "
                    "Casals)")
        super().__init__(text)


class ProdReader:
    """Anonymous reads of mainnet, and of GitHub releases.

    Every reply is also stored in ``self.record`` under the same keys
    ``ReplayReader`` answers from, so one live run makes a test fixture."""

    def __init__(self, monitor_url: str = MONITOR_URL, monitor_key: Optional[str] = None):
        self.monitor_url = monitor_url.rstrip("/")
        self.monitor_key = os.environ.get(MONITOR_KEY_ENV, "") if monitor_key is None else monitor_key
        self.record: dict = {"monitor": {}, "status": {}, "query": {}, "checksums": {}, "releases": {}}

    def monitor(self, conductor: str) -> dict:
        """The monitor's ``/cycles`` of ``conductor``, with the key (``MONITOR_KEY_ENV``) as a bearer when there is one.
        A refusal says what is missing; the key is in no record."""
        headers = {"Authorization": f"Bearer {self.monitor_key}"} if self.monitor_key else {}
        resp = requests.get(f"{self.monitor_url}/v1/{conductor}/cycles", headers=headers, timeout=HTTP_TIMEOUT)
        if resp.status_code in (401, 403):
            raise MonitorKeyMissing(conductor, bool(self.monitor_key))
        resp.raise_for_status()
        self.record["monitor"][conductor] = reply = resp.json()
        return reply

    def status(self, canister_id: str) -> dict:
        out = _icp(["canister", "status", canister_id, "--public", "--json", "-n", "ic", "--identity", "anonymous"])
        self.record["status"][canister_id] = reply = json.loads(out)
        return reply

    def query(self, canister_id: str, method: str) -> str:
        """The reply's Candid bytes, hex. Always a query call, always as ``anonymous``."""
        out = _icp(["canister", "call", canister_id, method, "()", "-n", "ic", "--identity", "anonymous",
                    "--query", "--json"])
        self.record["query"][f"{canister_id} {method}"] = reply = json.loads(out)["response_bytes"]
        return reply

    def releases(self, repo: str) -> list[str]:
        """Tags of the repository's published releases, newest first (drafts excluded)."""
        out = _gh(["api", f"repos/{repo}/releases?per_page=100",
                   "--jq", "[.[] | select(.draft | not) | .tag_name]"])
        self.record["releases"][repo] = reply = json.loads(out)
        return reply

    def checksums(self, repo: str, tag: str) -> Optional[str]:
        """Every checksum file of the release, one after the other, or None if it has none.

        Releases name them three ways: ``checksums.txt``, ``checksums-<tag>.txt``
        (realms-gos from v0.6.1) and one ``<asset>.sha256`` per asset (ic-frontend)."""
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.run(["gh", "release", "download", tag, "-R", repo, "-D", tmp,
                                   "-p", "checksums*.txt", "-p", "*.sha256"],
                                  capture_output=True, text=True, timeout=120)
            files = sorted(Path(tmp).iterdir())
            reply = "".join(f.read_text() for f in files) if proc.returncode == 0 and files else None
        self.record["checksums"][f"{repo}@{tag}"] = reply
        return reply


class ReplayReader:
    """Answers from a ``ProdReader.record``. A read it has no reply for raises
    ``KeyError``: a describe that cannot read its evidence must fail, not guess."""

    def __init__(self, record: dict):
        self._r = record

    def monitor(self, conductor: str) -> dict:
        return self._r["monitor"][conductor]

    def status(self, canister_id: str) -> dict:
        return self._r["status"][canister_id]

    def query(self, canister_id: str, method: str) -> str:
        return self._r["query"][f"{canister_id} {method}"]

    def releases(self, repo: str) -> list[str]:
        return self._r["releases"][repo]

    def checksums(self, repo: str, tag: str) -> Optional[str]:
        return self._r["checksums"][f"{repo}@{tag}"]


def _icp(args: list[str]) -> str:
    proc = subprocess.run(["icp", *args], capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"icp {' '.join(args[:3])} failed: {proc.stderr.strip()[-400:]}")
    return proc.stdout


def _gh(args: list[str]) -> str:
    proc = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:2])} failed: {proc.stderr.strip()[-400:]}")
    return proc.stdout


# ── Candid replies ───────────────────────────────────────────────────────────


def decode_text_reply(hex_bytes: str) -> str:
    """The value of a Candid reply that is exactly one ``text``. Anything else is refused."""
    data = bytes.fromhex(hex_bytes)
    head = b"DIDL\x00\x01\x71"  # magic, no type table, one value, of type text (-15)
    if not data.startswith(head):
        raise ValueError("reply is not a single text value")
    length, pos = _uleb128(data, len(head))
    if pos + length != len(data):
        raise ValueError("reply has bytes after its text value")
    return data[pos:pos + length].decode("utf-8")


def _uleb128(data: bytes, pos: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            return value, pos


# ── sheets ───────────────────────────────────────────────────────────────────


def sheet_wasm_keys(sheet: dict) -> dict[str, str]:
    """Canister name → the ``wasm`` key the sheet gives it (``family`` or ``family@version``)."""
    keys: dict[str, str] = {}
    for role, name in CONDUCTOR_CANISTERS.items():
        spec = (sheet.get("conductor") or {}).get(role)
        if spec:
            keys[name] = spec["wasm"]
    multisig = (sheet.get("governance") or {}).get("multisig")
    if multisig:
        keys["multisig"] = multisig["wasm"]
    for section in sheet.get("sections") or []:
        for stand in section.get("stands") or []:
            for canister in stand.get("canisters") or []:
                keys[canister["name"]] = canister["wasm"]
    return keys


def registry_row(sheet: dict, wasm_key: str) -> Optional[dict]:
    """The ``registry.wasms`` row a wasm key resolves to, or None (a wasm Casals ships itself)."""
    family, _, version = wasm_key.partition("@")
    rows = [r for r in (sheet.get("registry") or {}).get("wasms") or [] if r.get("family") == family]
    if version:
        rows = [r for r in rows if r.get("version") == version]
    return rows[0] if len(rows) == 1 else None


def release_sources(sheet: dict) -> list[tuple[str, str]]:
    """(repo, tag) of every ``release:owner/repo@tag:asset`` wasm source in the sheet, in order."""
    seen: list[tuple[str, str]] = []
    for row in (sheet.get("registry") or {}).get("wasms") or []:
        parsed = parse_release_source(row.get("source") or "")
        if parsed and parsed[:2] not in seen:
            seen.append(parsed[:2])
    return seen


def parse_release_source(source: str) -> Optional[tuple[str, str, str]]:
    m = re.fullmatch(r"release:([^@:]+/[^@:]+)@([^:]+):(.+)", source)
    return (m.group(1), m.group(2), m.group(3)) if m else None


def github_repo(remote: str) -> Optional[str]:
    """``owner/repo`` of a GitHub remote URL (https or ssh), else None."""
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", remote)
    return m.group(1) if m else None


def sheet_origin(sheet_path: Path) -> dict:
    """Where the sheet came from: its git repository and commit when it has one, and its own digest."""
    origin = {"path": sheet_path.name, "sha256": hashlib.sha256(sheet_path.read_bytes()).hexdigest()}
    git = ["git", "-C", str(sheet_path.parent)]
    head = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True)
    if head.returncode == 0:
        remote = subprocess.run([*git, "remote", "get-url", "origin"], capture_output=True, text=True)
        changed = subprocess.run([*git, "status", "--porcelain", "--", sheet_path.name], capture_output=True, text=True)
        origin.update(repo=remote.stdout.strip(), commit=head.stdout.strip(), modified=bool(changed.stdout.strip()))
    return origin


# ── artifacts ────────────────────────────────────────────────────────────────


def parse_checksums(text: str, repo: str, tag: str) -> dict[str, dict]:
    """Live hash → artifact, for every wasm a release's checksum files list.

    A plain ``<hash>  x.wasm.gz`` line gives the asset's digest (what a gzipped install
    reports); ``<hash>  x.wasm.gz (module)`` and ``<hash>  x.wasm`` give the decompressed
    module's (what a raw install reports)."""
    digests: dict[str, str] = {}
    modules: dict[str, str] = {}
    for line in text.splitlines():
        m = re.fullmatch(r"([0-9a-f]{64})\s+\*?(\S+?)(?: \((module|bundle)\))?", line.strip())
        if not m:
            continue
        digest, asset, label = m.groups()
        if asset.endswith(".wasm"):
            modules[asset + ".gz"] = digest
        elif asset.endswith(".wasm.gz"):
            (modules if label == "module" else digests)[asset] = digest
    index: dict[str, dict] = {}
    for asset in set(digests) | set(modules):
        artifact = {"source": f"release:{repo}@{tag}:{asset}",
                    "module_sha256": modules.get(asset), "gzip_sha256": digests.get(asset)}
        for digest in (modules.get(asset), digests.get(asset)):
            if digest:
                index.setdefault(digest, artifact)
    return index


def local_artifacts(sheet: dict, sheet_dir: Path) -> dict[str, dict]:
    """Live hash → artifact for the sheet's ``local:`` wasm files that exist beside it."""
    index: dict[str, dict] = {}
    for row in (sheet.get("registry") or {}).get("wasms") or []:
        source = row.get("source") or ""
        path = sheet_dir / source[len("local:"):]
        if not source.startswith("local:") or not path.is_file():
            continue
        data = path.read_bytes()
        artifact = {"source": source, "gzip_sha256": hashlib.sha256(data).hexdigest(),
                    "module_sha256": hashlib.sha256(gzip.decompress(data)).hexdigest()
                    if data[:2] == b"\x1f\x8b" else hashlib.sha256(data).hexdigest()}
        for digest in (artifact["module_sha256"], artifact["gzip_sha256"]):
            index.setdefault(digest, artifact)
    return index


class ArtifactIndex:
    """Finds the published artifact that produces a live module hash.

    It reads the releases the sheet names first, then the same repositories'
    other releases, newest first, only when a hash is still unexplained."""

    def __init__(self, reader, sheet: dict, sheet_dir: Optional[Path], own_repo: Optional[str] = None):
        self.reader = reader
        self.index: dict[str, dict] = {}
        self.read: set[tuple[str, str]] = set()
        # The sheet's own repository too: a sheet built from local files (Casals's) has no release sources.
        self.repos = list(dict.fromkeys([repo for repo, _ in release_sources(sheet)] + ([own_repo] if own_repo else [])))
        for repo, tag in release_sources(sheet):
            self._read_release(repo, tag)
        if sheet_dir is not None:
            for digest, artifact in local_artifacts(sheet, sheet_dir).items():
                self.index.setdefault(digest, artifact)

    def _read_release(self, repo: str, tag: str) -> None:
        if (repo, tag) in self.read:
            return
        self.read.add((repo, tag))
        text = self.reader.checksums(repo, tag)
        for digest, artifact in parse_checksums(text or "", repo, tag).items():
            self.index.setdefault(digest, artifact)

    def find(self, module_hash: str, prefer_repo: Optional[str] = None) -> Optional[dict]:
        if module_hash in self.index:
            return self.index[module_hash]
        repos = sorted(self.repos, key=lambda r: r != prefer_repo)
        for repo in repos:
            for tag in self.reader.releases(repo)[:RELEASE_SEARCH_DEPTH]:
                self._read_release(repo, tag)
                if module_hash in self.index:
                    return self.index[module_hash]
        return None


# ── describe ─────────────────────────────────────────────────────────────────


def describe_orchestra(reader, sheet: dict, sheet_dir: Optional[Path], conductor: str,
                       deployer: Optional[str] = None, own_repo: Optional[str] = None) -> dict:
    """One orchestra: every member the monitor lists, with its pin, live hash, drift and artifact."""
    members = reader.monitor(conductor)["canisters"]
    names_by_id = {m["canister_id"]: m["name"] for m in members}
    wasm_keys = sheet_wasm_keys(sheet)
    artifacts = ArtifactIndex(reader, sheet, sheet_dir, own_repo)
    canisters = []
    for member in sorted(members, key=lambda m: (m["section"], m["stand"], m["name"])):
        status = reader.status(member["canister_id"])
        module_hash = (status.get("module_hash") or "").removeprefix("0x")
        wasm_key = wasm_keys.get(member["name"])
        row = registry_row(sheet, wasm_key) if wasm_key else None
        pin = {"source": row.get("source"), "sha256": row.get("sha256")} if row else None
        pinned_repo = (parse_release_source(pin["source"] or "") or (None,))[0] if pin else None
        shipped_by_casals = wasm_key is not None and row is None  # the conductor's frontend: not ours to find
        artifact = artifacts.find(module_hash, prefer_repo=pinned_repo) if module_hash and not shipped_by_casals else None
        canisters.append({
            "section": member["section"],
            "stand": member["stand"],
            "name": member["name"],
            "kind": member["kind"],
            "canister_id": member["canister_id"],
            "wasm": wasm_key,
            "pin": pin,
            "module_hash": module_hash or None,
            "drift": drift(wasm_key, pin, module_hash, artifact),
            "artifact": artifact,
            "controllers": [controller_role(c, conductor, names_by_id, deployer)
                            for c in status.get("controllers") or []],
            "freezing_threshold": member.get("freezing_threshold"),
        })
    return {"name": sheet["name"], "conductor": conductor, "canisters": canisters}


def drift(wasm_key: Optional[str], pin: Optional[dict], module_hash: str, artifact: Optional[dict]) -> str:
    """How the live module stands against the sheet.

    ``none``: it runs the pinned artifact. ``differs``: the sheet pins something else.
    ``not-in-sheet``: the sheet has no such canister. ``no-pin``: the sheet pins no hash:
    a wasm Casals ships itself (the conductor's frontend), or one it builds from source."""
    if wasm_key is None:
        return "not-in-sheet"
    if pin is None or not pin.get("sha256"):
        return "no-pin"
    pinned = {pin["sha256"]}
    if artifact and pin["sha256"] in (artifact.get("module_sha256"), artifact.get("gzip_sha256")):
        pinned |= {artifact.get("module_sha256"), artifact.get("gzip_sha256")}
    return "none" if module_hash in pinned else "differs"


def controller_role(principal: str, conductor: str, names_by_id: dict[str, str], deployer: Optional[str]) -> str:
    """A controller as the sheet would write it, so a copy's controllers compare with prod's."""
    if principal == conductor:
        return "$self"
    if names_by_id.get(principal) == "multisig":
        return "$multisig"
    if principal in names_by_id:
        return f"$canister:{names_by_id[principal]}"
    if deployer and principal == deployer:
        return "$deployer"
    return principal


def describe_registry(reader, orchestras: list[dict]) -> Optional[dict]:
    """The realm registry's public configuration, flags, version catalog and realm count."""
    found = [c for o in orchestras for c in o["canisters"] if c["name"] == REGISTRY_CANISTER]
    if not found:
        return None
    canister_id = found[0]["canister_id"]
    registry = {"canister": REGISTRY_CANISTER, "canister_id": canister_id}
    for method in REGISTRY_TEXT_QUERIES:
        registry[method] = json.loads(decode_text_reply(reader.query(canister_id, method)))
    count = bytes.fromhex(reader.query(canister_id, "realm_count"))
    if not count.startswith(b"DIDL\x00\x01\x78") or len(count) != 15:  # one nat64
        raise ValueError("realm_count reply is not one nat64")
    registry["realm_count"] = int.from_bytes(count[7:], "little")
    return registry


def describe(reader, orchestras: list[dict], now: Optional[datetime] = None) -> dict:
    """The manifest. ``orchestras``: ``{"sheet": dict, "origin": dict, "sheet_dir": Path|None,
    "conductor": id, "deployer": principal|None}`` per orchestra."""
    described = []
    for spec in orchestras:
        origin = spec.get("origin") or {}
        entry = describe_orchestra(reader, spec["sheet"], spec.get("sheet_dir"), spec["conductor"],
                                   spec.get("deployer"), github_repo(origin.get("repo") or ""))
        entry["sheet"] = {"origin": origin, "document": spec["sheet"]}
        described.append(entry)
    return {
        "manifest_version": MANIFEST_VERSION,
        "read_at": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "network": "ic",
        "read_as": "anonymous",
        "orchestras": described,
        "registry": describe_registry(reader, described),
    }


def summary_rows(manifest: dict) -> list[tuple[str, ...]]:
    """(orchestra, canister, id, wasm, live hash, drift, artifact) for a terminal table."""
    rows = []
    for orchestra in manifest["orchestras"]:
        for c in orchestra["canisters"]:
            artifact = (c["artifact"] or {}).get("source") or "-"
            rows.append((orchestra["name"], c["name"], c["canister_id"], c["wasm"] or "-",
                         (c["module_hash"] or "-")[:12], c["drift"], artifact))
    return rows
