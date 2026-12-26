"""``realms local``: a realm on this machine — icp-cli + PocketIC, no Casals.

``start`` deploys the canisters of a Realms GitHub release (realm_backend,
realm_frontend) plus a file_registry onto icp-cli's managed local network,
``publish`` uploads extension / codex directories to that registry, and
``setup`` runs the founder setup (codex, treasury token, launch) the browser
wizard would run. ``start --codex`` does all three with a codex of the release.

Everything lives in ``~/.realms/local`` (override: ``REALMS_LOCAL_HOME``). The
identity is a throwaway plaintext icp-cli identity that only exists for this
local network.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import typer
from rich.console import Console

from ...scripts.safe_tar import UnsafeArchive, extract_tar

console = Console()

REALMS_REPO = "smart-social-contracts/realms-gos"
FILE_REGISTRY_REPO = "smart-social-contracts/file-registry"
FILE_REGISTRY_VERSION = "v0.1.1"
ICP_CLI_NPM = "@icp-sdk/icp-cli@1.3.0"
IC_WASM_NPM = "@icp-sdk/ic-wasm"
LOCAL_IDENTITY = "realms-local"
DEFAULT_PORT = 8000
CANISTERS = ("realm_backend", "realm_frontend", "file_registry")
# The ICP ledger and its index, which the local network runs at their mainnet ids: the token a local realm can launch
# with (a launch needs a treasury token), and the default of `realms local setup --token-canister`.
LOCAL_ICP_LEDGER = "ryjl3-tyaaa-aaaaa-aaaba-cai"
LOCAL_ICP_INDEX = "qhbym-qaaaa-aaaaa-aaafq-cai"


def realms_home() -> Path:
    return Path(os.environ.get("REALMS_HOME", "~/.realms")).expanduser()


def local_home() -> Path:
    return Path(os.environ.get("REALMS_LOCAL_HOME", str(realms_home() / "local"))).expanduser()


def tools_dir() -> Path:
    return realms_home() / "tools"


def _fail(message: str) -> None:
    console.print(f"Error: {message}", style="red", markup=False)
    raise typer.Exit(1)


# ── tools ────────────────────────────────────────────────────────────────


def ensure_icp(yes: bool = False) -> str:
    """Path to an ``icp`` binary; offers to npm-install one into ~/.realms/tools."""
    bin_dir = tools_dir() / "node_modules" / ".bin"
    if (bin_dir / "icp").exists():
        os.environ["PATH"] = f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"
    found = shutil.which("icp")
    if found:
        return found

    if shutil.which("npm") is None:
        _fail(
            "icp-cli is not installed and npm is not available to install it.\n"
            "  Install Node.js 20+ (https://nodejs.org), then rerun, or install icp-cli\n"
            "  yourself: https://github.com/dfinity/icp-cli"
        )
    console.print(
        f"icp-cli is not installed. realms can install {ICP_CLI_NPM} and {IC_WASM_NPM}\n"
        f"into {tools_dir()} (npm, no sudo)."
    )
    if not yes and not typer.confirm("Install now?", default=True):
        _fail("icp-cli is required for realms local")
    tools_dir().mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        ["npm", "install", "--no-audit", "--no-fund", "--prefix", str(tools_dir()),
         ICP_CLI_NPM, IC_WASM_NPM]
    )
    if result.returncode != 0 or not (bin_dir / "icp").exists():
        _fail("npm install of icp-cli failed")
    os.environ["PATH"] = f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"
    return str(bin_dir / "icp")


def icp(
    args: List[str],
    *,
    check: bool = True,
    capture: bool = True,
    timeout: int = 600,
    cwd: Optional[Path] = None,
) -> subprocess.CompletedProcess:
    cmd = ["icp", *args]
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd or local_home()),
            capture_output=capture,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        _fail(f"timed out after {timeout}s: {' '.join(cmd)}")
    if check and proc.returncode != 0:
        detail = ((proc.stderr or "") + (proc.stdout or "")).strip() if capture else ""
        _fail(f"{' '.join(cmd)} failed (exit {proc.returncode})\n{detail}")
    return proc


def ensure_identity() -> str:
    """Principal of the throwaway local identity, creating it if needed."""
    proc = icp(["identity", "principal", "--identity", LOCAL_IDENTITY], check=False, cwd=Path.home())
    if proc.returncode != 0:
        local_home().mkdir(parents=True, exist_ok=True)
        icp(
            ["identity", "new", LOCAL_IDENTITY, "--storage", "plaintext",
             "--output-seed", str(local_home() / f"{LOCAL_IDENTITY}.seed")],
            cwd=Path.home(),
        )
        proc = icp(["identity", "principal", "--identity", LOCAL_IDENTITY], cwd=Path.home())
    return proc.stdout.strip()


# ── release artifacts ────────────────────────────────────────────────────


def cli_release_tag() -> str:
    """The release matching this CLI: 0.7.0rc3 → v0.7.0-rc3."""
    from importlib.metadata import PackageNotFoundError, version

    try:
        raw = version("realms-gos")
    except PackageNotFoundError:
        return "latest"
    m = re.match(r"^(\d+\.\d+\.\d+)(?:(a|b|rc)(\d+))?", raw)
    if not m:
        return "latest"
    tag = f"v{m.group(1)}"
    if m.group(2):
        tag += f"-{m.group(2)}{m.group(3)}"
    return tag


def _open(req: urllib.request.Request, timeout: int):
    """``urlopen``, tried twice more when GitHub is busy (5xx) or the connection fails."""
    for wait in (5, 20, None):
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.URLError as e:
            if wait is None or getattr(e, "code", 500) < 500:
                raise
            console.print(f"  {e}: trying again in {wait} s")
            time.sleep(wait)


def latest_release_tag(repo: str) -> str:
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "realms-cli"},
    )
    with _open(req, 60) as resp:
        return json.loads(resp.read())["tag_name"]


def _download(url: str, dest: Path) -> Path:
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    console.print(f"  download {url}")
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "realms-cli"})
    try:
        with _open(req, 300) as resp, open(tmp, "wb") as fh:
            shutil.copyfileobj(resp, fh)
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        _fail(f"download failed: {url}: {exc}")
    tmp.rename(dest)
    return dest


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _verify_checksums(files: List[Path], checksums: Path) -> None:
    sums: Dict[str, str] = {}
    for line in checksums.read_text().splitlines():
        parts = line.split()
        if len(parts) == 2:
            sums[parts[1].lstrip("*")] = parts[0].lower()
    for path in files:
        expected = sums.get(path.name)
        if not expected:
            continue
        if _sha256(path) != expected:
            path.unlink(missing_ok=True)
            _fail(f"checksum mismatch for {path.name} (deleted; rerun to download again)")


def fetch_release(tag: str) -> Dict[str, Path]:
    """Download (and cache) the realm canisters of ``tag`` and the file registry."""
    cache = realms_home() / "cache"
    rel = cache / "realms-gos" / tag
    base = f"https://github.com/{REALMS_REPO}/releases/download/{tag}"
    backend = _download(f"{base}/realm-backend-{tag}.wasm.gz", rel / f"realm-backend-{tag}.wasm.gz")
    frontend = _download(f"{base}/realm-frontend-{tag}.tar.gz", rel / f"realm-frontend-{tag}.tar.gz")
    try:
        checksums = _download(f"{base}/checksums-{tag}.txt", rel / f"checksums-{tag}.txt")
        _verify_checksums([backend, frontend], checksums)
    except typer.Exit:
        raise
    except Exception:
        console.print("  [yellow]no checksums file in this release; skipping verification[/yellow]")

    fr = cache / "file-registry" / FILE_REGISTRY_VERSION
    fr_base = f"https://github.com/{FILE_REGISTRY_REPO}/releases/download/{FILE_REGISTRY_VERSION}"
    registry = _download(f"{fr_base}/file_registry.wasm.gz", fr / "file_registry.wasm.gz")
    return {"realm_backend": backend, "realm_frontend": frontend, "file_registry": registry}


# ── core extensions ──────────────────────────────────────────────────────
#
# Every codex install also installs the realm's core extensions (dashboards,
# settings, voting, vault, …), so the local registry needs them. They are not
# release assets: they come from the realms-extensions commit the release tag
# pins as its `extensions` submodule, and their frontend-rt bundles are built
# here once and cached.


def _github_get(url: str) -> bytes:
    headers = {"User-Agent": "realms-cli", "Accept": "application/vnd.github+json"}
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {token}"
    with _open(urllib.request.Request(url, headers=headers), 300) as resp:
        return resp.read()


def core_extension_ids(tag: str) -> List[str]:
    """The core extensions of the release ``tag``: its ``core-extensions.json``.

    A release before 0.8.0 has no such file; its list is CORE_EXTENSION_IDS in the realm
    backend's ``core/core_extensions.py``, which the 0.8 kernel deleted.
    """
    import ast

    raw = f"https://raw.githubusercontent.com/{REALMS_REPO}/{tag}/"
    url = raw + "core-extensions.json"
    try:
        listed = json.loads(_github_get(url)).get("core_extensions")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
    else:
        if isinstance(listed, list) and listed and all(isinstance(i, str) for i in listed):
            return sorted(listed)
        _fail(f"no core_extensions list in {url}")

    url = raw + "src/realm_backend/core/core_extensions.py"
    source = _github_get(url).decode("utf-8")
    for node in ast.walk(ast.parse(source)):
        targets = getattr(node, "targets", None) or [getattr(node, "target", None)]
        if any(getattr(t, "id", "") == "CORE_EXTENSION_IDS" for t in targets if t is not None):
            return sorted(
                n.value for n in ast.walk(node.value)
                if isinstance(n, ast.Constant) and isinstance(n.value, str)
            )
    _fail(f"CORE_EXTENSION_IDS not found in {url}")
    return []


def fetch_pinned_source(tag: str, packages: str) -> Path:
    """The folder ``packages`` (``extensions`` or ``codices``) of realms-extensions or realms-codices, at the commit
    ``tag`` pins (cached)."""
    meta = json.loads(_github_get(
        f"https://api.github.com/repos/{REALMS_REPO}/contents/{packages}?ref={tag}"
    ))
    sha = meta["sha"]
    repo = f"realms-{packages}"
    dest = realms_home() / "cache" / repo / sha
    if (dest / packages).is_dir():
        return dest / packages
    console.print(f"  download {repo}@{sha[:7]} (pinned by {tag})")
    data = _github_get(f"https://codeload.github.com/smart-social-contracts/{repo}/tar.gz/{sha}")
    with tempfile.TemporaryDirectory(prefix=f"{repo}-") as tmp:
        tarball = Path(tmp) / "src.tar.gz"
        tarball.write_bytes(data)
        try:
            extract_tar(tarball, Path(tmp) / "src")
        except (UnsafeArchive, tarfile.TarError) as exc:
            _fail(f"{repo}@{sha[:7]}: {exc}")
        top = next(p for p in (Path(tmp) / "src").iterdir() if p.is_dir())
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(top), str(dest))
    return dest / packages


def _build_frontend_rt(ext_dir: Path) -> Optional[str]:
    """Build ``frontend-rt/dist/index.js`` if the extension has one. Returns an error or None."""
    fe = ext_dir / "frontend-rt"
    if not (fe / "package.json").is_file() or (fe / "dist" / "index.js").is_file():
        return None
    for args in (["install", "--no-audit", "--no-fund"], ["run", "build"]):
        proc = subprocess.run(["npm", *args], cwd=str(fe), capture_output=True, text=True)
        if proc.returncode != 0:
            return f"npm {args[0]} failed: {(proc.stderr or proc.stdout).strip()[-400:]}"
    if not (fe / "dist" / "index.js").is_file():
        return "dist/index.js not produced"
    return None


def build_pages(src: Path, ids: List[str], what: str) -> None:
    """Build the frontend-rt bundles of the extensions ``ids`` in ``src`` that have none yet."""
    from concurrent.futures import ThreadPoolExecutor

    todo = [e for e in ids if (src / e / "frontend-rt" / "package.json").is_file()
            and not (src / e / "frontend-rt" / "dist" / "index.js").is_file()]
    if todo:
        console.print(f"  build frontend-rt bundles for {len(todo)} {what} (cached afterwards)")
        with ThreadPoolExecutor(max_workers=4) as pool:
            for ext_id, err in zip(todo, pool.map(lambda e: _build_frontend_rt(src / e), todo)):
                if err:
                    _fail(f"extension {ext_id}: {err}")


def seed_core_extensions(state: Dict[str, Any], build_ui: bool) -> List[str]:
    from .extension import publish_extension_command

    tag = state["version"]
    ids = core_extension_ids(tag)
    src = fetch_pinned_source(tag, "extensions")
    missing = [e for e in ids if not (src / e / "manifest.json").is_file()]
    if missing:
        _fail(f"core extensions missing from realms-extensions source: {', '.join(missing)}")

    if build_ui and shutil.which("npm"):
        build_pages(src, ids, "core extensions")
    elif build_ui:
        console.print("  [yellow]npm not found: core extensions are published without UI bundles[/yellow]")

    console.print(f"  publish {len(ids)} core extensions to the local registry")
    published = state.setdefault("published", {})
    for ext_id in ids:
        out = publish_extension_command(
            state["canisters"]["file_registry"],
            str(src / ext_id),
            network=network_url(state),
            identity=LOCAL_IDENTITY,
        )
        if out:
            published[ext_id] = {"kind": "extension", "version": out["version"], "dependencies": [],
                                 "path": str(src / ext_id), "digest": out["digest"]}
    return ids


# ── what this tool published, and installs that name it ──────────────────


def _publishes_its_page(path: Path, manifest: Dict[str, Any]) -> bool:
    """Whether a publish of the extension at ``path`` uploads ``frontend/dist/index.html``, the page a sandboxed
    extension opens: from frontend/dist, or from frontend-rt/dist, which a publish and a release's packing store under
    frontend/dist too (extension.extension_uploads)."""
    from .extension import extension_uploads

    specs, _ = extension_uploads(str(path), manifest, _package_id(manifest, path))
    return any(dest == "frontend/dist/index.html" for dest, _local in specs)


def write_local_list(state: Dict[str, Any]) -> None:
    """Write the list of the packages this tool published (package_digest.build_lock) to the local registry, at
    release/<the realm's status version, without its v>/packages.lock.json: the tool is the local realm's installer,
    so its setup wizard installs from a list and the digests pinned with it, as on a realm an installer made. A codex
    whose dependencies this tool has not published is not listed, and the tool says to publish them first. Nothing to
    do on a realm started with ``--local-no-approval``."""
    import tempfile

    from ..package_digest import LOCK_NAME, bare_version, build_lock, lock_namespace
    from .extension import _publish_namespace, _upload_one_file

    if state.get("local_no_approval"):
        return
    version = bare_version(str(op(state, "status", read=True, timeout=60).get("version") or ""))
    if not version:
        _fail("the local realm's status names no version: its list cannot be written")
    published = {pid: p for pid, p in (state.get("published") or {}).items() if p.get("digest")}
    entries = [{"id": pid, "kind": p.get("kind", "extension"), "version": p["version"], "digest": p["digest"],
                "dependencies": p.get("dependencies") or []} for pid, p in published.items()]
    missing = {e["id"]: [d for d in e["dependencies"] if d not in published] for e in entries if e["kind"] == "codex"}
    for pid, deps in missing.items():
        if deps:
            console.print(f"  [yellow]{pid} is not listed: publish its dependencies first ({', '.join(deps)})[/yellow]")
    data = build_lock([e for e in entries if not missing.get(e["id"])], version)
    namespace, registry = lock_namespace(version), state["canisters"]["file_registry"]
    with tempfile.TemporaryDirectory() as tmp:
        local = Path(tmp) / LOCK_NAME
        local.write_bytes(data)
        if _upload_one_file(registry, namespace, LOCK_NAME, str(local), network_url(state), LOCAL_IDENTITY) == "failed":
            _fail(f"the list of {version} did not reach the local registry")
    _publish_namespace(registry, namespace, network_url(state), LOCAL_IDENTITY)
    console.print(f"  list of release {version}: {len(json.loads(data)['packages'])} packages ({namespace}/{LOCK_NAME})")


def pin_published(state: Dict[str, Any]) -> None:
    """In setup, pin the digests of the packages this tool published in the realm's trust policy, so that the setup
    wizard (which names no checksum) installs exactly those packages, with approval kept on. Nothing to do once the
    realm has launched (its trust policy is then governed: an install names the checksum in a vote instead) or on a
    realm started with ``--local-no-approval``."""
    if state.get("local_no_approval"):
        return
    setup = op(state, "setup_state", timeout=60)
    if setup.get("status") != "setup":
        return
    require_checksum_checks(state)
    digests = sorted({p["digest"] for p in (state.get("published") or {}).values() if p.get("digest")})
    have = list((setup.get("realm") or {}).get("trusted_approvers") or [])
    pins = have + [d for d in digests if d not in have]
    if pins != have:
        console.print(f"  trust policy: pin the {len(pins) - len(have)} packages this tool published "
                      "(marketplace approval stays on)")
        op(state, "setup_step", {"step": "trust_policy", "trusted_approvers": pins})


def require_checksum_checks(state: Dict[str, Any]) -> bool:
    """Whether the local realm checks the ``checksum`` an install names. One of a release that does not stops the tool
    with that in one line, unless it was started with ``--local-no-approval``: it then installs without naming one,
    and claims no check."""
    from ..package_digest import UNCHECKED, checks_checksums

    if checks_checksums(op(state, "status", read=True, timeout=60)):
        return True
    if state.get("local_no_approval"):
        return False
    _fail(f"{UNCHECKED}, or start it with --local-no-approval ({state.get('version')})")


def install(state: Dict[str, Any], op_name: str, args: Dict[str, Any], package: str) -> Dict[str, Any]:
    """``extension_install`` or ``codex_install`` of ``package`` with ``args``, naming the digest of the package this
    tool published at that version as its ``checksum``. In setup the founder's call approves that digest; after the
    launch it is a realm-wide proposal that names it, which the founder votes for (it runs once the realm accepts it)."""
    entry = (state.get("published") or {}).get(package) or {}
    if entry.get("digest") and entry.get("version") == args.get("version") and require_checksum_checks(state):
        args = {**args, "checksum": entry["digest"]}
    if "checksum" not in args or op(state, "setup_state", timeout=60).get("status") == "setup":
        reply = op(state, op_name, args, timeout=600)
    else:
        filed = op(state, "proposal_create", {"title": f"Install {package} {args.get('version')}",
                                              "action": {"op": op_name, "args": args}}, timeout=300)
        reply = {**filed, "requires_vote": True}
    ran, said = decided(state, reply)
    if not ran or reply.get("requires_vote"):
        console.print(f"  {op_name} {package}: {said}")
    return {**reply, "ran": ran}


def decided(state: Dict[str, Any], reply: Dict[str, Any]) -> Tuple[bool, str]:
    """``realm_api.outcome`` of a reply of the local realm: its identity is the founder, a member who votes, so a
    call the realm filed as a proposal gets the founder's yes, which decides it while the founder is its only voter."""
    from ..realm_api import outcome

    return outcome(reply, lambda name, args=None, read=False: op(state, name, args, read=read, check=False,
                                                                  timeout=600), vote=True)


# ── project ──────────────────────────────────────────────────────────────


ICP_YAML = """\
# Generated by `realms local start`. Recreated on every start.
networks:
  - name: local
    mode: managed
    gateway:
      bind: 127.0.0.1
      port: {port}
    ii: true

environments:
  - name: local
    network: local

canisters:
  - name: realm_backend
    recipe:
      type: "@dfinity/prebuilt@v2.0.0"
      configuration:
        path: artifacts/realm_backend.wasm.gz
    init_args: '("")'
  - name: realm_frontend
    recipe:
      type: "@dfinity/asset-canister@v2.2.0"
      configuration:
        dir: frontend
  - name: file_registry
    recipe:
      type: "@dfinity/prebuilt@v2.0.0"
      configuration:
        path: artifacts/file_registry.wasm.gz
"""


def state_path() -> Path:
    return local_home() / "state.json"


def load_state() -> Dict[str, Any]:
    try:
        return json.loads(state_path().read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(state: Dict[str, Any]) -> None:
    local_home().mkdir(parents=True, exist_ok=True)
    state_path().write_text(json.dumps(state, indent=2) + "\n")


def require_state() -> Dict[str, Any]:
    state = load_state()
    if not state.get("canisters"):
        _fail("no local realm yet: run `realms local start` first")
    ensure_icp(yes=False)
    return state


def network_url(state: Dict[str, Any]) -> str:
    return f"http://127.0.0.1:{state['port']}"


def frontend_url(state: Dict[str, Any]) -> str:
    return f"http://{state['canisters']['realm_frontend']}.localhost:{state['port']}"


def network_running() -> bool:
    if not (local_home() / "icp.yaml").exists():
        return False
    return icp(["network", "ping", "local"], check=False, timeout=30).returncode == 0


def _extract_frontend(tarball: Path, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    with tempfile.TemporaryDirectory(prefix="realms-frontend-") as tmp:
        try:
            extract_tar(tarball, tmp)  # nothing in the archive lands outside tmp
        except (UnsafeArchive, tarfile.TarError) as exc:
            _fail(f"{tarball.name}: {exc}")
        roots = sorted(Path(tmp).rglob("index.html"), key=lambda p: len(p.parts))
        if not roots:
            _fail(f"{tarball.name} has no index.html")
        shutil.copytree(roots[0].parent, dest, symlinks=True)  # a link is copied as a link, never followed


def _write_canister_ids_js(state: Dict[str, Any]) -> None:
    ids = state["canisters"]
    payload = {
        "realm_backend": ids["realm_backend"],
        "file_registry": ids["file_registry"],
        "internet_identity": f"http://id.ai.localhost:{state['port']}",
        "derivation_origin": "",
        "portal_url": "",
        "test_mode_ii_bypass": False,
    }
    (local_home() / "frontend" / "canister_ids.js").write_text(
        f"globalThis.__CANISTER_IDS = {json.dumps(payload)};\n"
    )


# ── calls ────────────────────────────────────────────────────────────────


def call(
    state: Dict[str, Any],
    method: str,
    arg: str = "()",
    *,
    canister: str = "realm_backend",
    identity: str = LOCAL_IDENTITY,
    query: bool = False,
    timeout: int = 300,
) -> Any:
    from .extension import _dfx_call

    target = state["canisters"].get(canister, canister)
    return _dfx_call(target, method, arg, network_url(state), identity, is_query=query, timeout=timeout)


def op(
    state: Dict[str, Any],
    name: str,
    args: Optional[Dict[str, Any]] = None,
    *,
    read: bool = False,
    check: bool = True,
    timeout: int = 300,
) -> Dict[str, Any]:
    """Run operation ``name`` on the local realm as the local identity."""
    from ..realm_api import call_op

    reply = call_op(state["canisters"]["realm_backend"], name, args, network=network_url(state),
                    identity=LOCAL_IDENTITY, read=read, timeout=timeout)
    if check and not reply.get("ok"):
        _fail(f"{name}: {reply.get('error')}")
    return reply


# ── commands ─────────────────────────────────────────────────────────────


ANONYMOUS_PRINCIPAL = "2vxsx-fae"


def is_principal(text: str) -> bool:
    """Whether ``text`` is a principal in its textual form: the base32 of its CRC-32 and its bytes (at most 29), in
    lowercase groups of five joined by dashes. The anonymous principal and the management canister's (no bytes) are not
    ones a realm can be founded by."""
    import base64
    import zlib

    if not re.fullmatch(r"[a-z2-7]{1,5}(-[a-z2-7]{1,5})*", text or "") or text == ANONYMOUS_PRINCIPAL:
        return False
    raw = text.replace("-", "").upper()
    try:
        data = base64.b32decode(raw + "=" * (-len(raw) % 8))
    except ValueError:
        return False
    body = data[4:]
    if not 0 < len(body) <= 29 or zlib.crc32(body).to_bytes(4, "big") != data[:4]:
        return False
    canonical = base64.b32encode(data).decode().rstrip("=").lower()
    return "-".join(canonical[i:i + 5] for i in range(0, len(canonical), 5)) == text


def check_founder(founder: str, network: str) -> None:
    """``realms local start --founder``: the principal the realm's install names as founder in place of the local
    identity, such as a test login of the test variant (``?ti=0``), so that a browser can walk the setup wizard. A
    local network only, and a principal."""
    if network != "local":
        _fail(f"--founder is for a local network only, not {network!r}")
    if not is_principal(founder):
        _fail(f"--founder {founder!r} is not a principal")


def start_command(
    port: int, version: str, yes: bool, fresh: bool, core_ui: bool = True, local_no_approval: bool = False,
    founder: Optional[str] = None,
) -> Dict[str, Any]:
    if founder is not None:
        check_founder(founder, "local")  # before anything starts
    if core_ui:
        from .scaffold import require_node

        require_node(skip_hint="rerun with --no-core-ui (core extensions without their UIs)")
    ensure_icp(yes=yes)
    home = local_home()
    state = load_state()

    if fresh:
        stop_command(quiet=True)
        if home.exists():
            shutil.rmtree(home)
        state = {}
    elif state.get("canisters") and (home / "icp.yaml").exists():
        if network_running():
            if state.get("core_extensions"):
                console.print(f"[green]✓ Local realm already running[/green] ({network_url(state)})")
                print_status(state)
                return state
            if not state.get("deployed"):
                _fail(
                    "the previous `realms local start` stopped before the realm was deployed.\n"
                    "  Rerun with --fresh."
                )
            console.print("[bold]Resuming[/bold]: the core extensions were not published yet")
            state["core_extensions"] = seed_core_extensions(state, build_ui=core_ui)
            save_state(state)
            write_local_list(state)
            pin_published(state)
            console.print("[green]✓ Local realm deployed (in setup)[/green]")
            print_token_hint()
            print_status(state)
            return state
        _fail(
            f"a local realm exists in {home} but its network is not running.\n"
            "  icp-cli does not keep canister state across restarts: rerun with --fresh."
        )

    principal = ensure_identity()
    tag = version or cli_release_tag()
    if tag == "latest":
        tag = latest_release_tag(REALMS_REPO)
    console.print(f"[bold]Local realm[/bold] {tag} on port {port}  (state: {home})")

    artifacts = fetch_release(tag)
    (home / "artifacts").mkdir(parents=True, exist_ok=True)
    shutil.copy2(artifacts["realm_backend"], home / "artifacts" / "realm_backend.wasm.gz")
    shutil.copy2(artifacts["file_registry"], home / "artifacts" / "file_registry.wasm.gz")
    _extract_frontend(artifacts["realm_frontend"], home / "frontend")
    (home / "icp.yaml").write_text(ICP_YAML.format(port=port))

    console.print("  icp network start")
    icp(["network", "start", "-d"], timeout=300)

    ids: Dict[str, str] = {}
    for name in CANISTERS:
        ids[name] = icp(
            ["canister", "create", name, "-e", "local", "--identity", LOCAL_IDENTITY, "-q"]
        ).stdout.strip().splitlines()[-1]
    state = {
        "version": tag,
        "port": port,
        "identity": LOCAL_IDENTITY,
        "principal": principal,
        "file_registry_version": FILE_REGISTRY_VERSION,
        "canisters": ids,
    }
    save_state(state)
    _write_canister_ids_js(state)

    console.print("  icp deploy (realm_backend, realm_frontend, file_registry)")
    icp(["deploy", "-e", "local", "--identity", LOCAL_IDENTITY, "--yes"], timeout=900)

    # The backend writes installed extension frontends into the asset canister.
    call(
        state,
        "grant_permission",
        f'(record {{ to_principal = principal "{ids["realm_backend"]}"; permission = variant {{ Commit }} }})',
        canister="realm_frontend",
    )
    console.print("  setup_step install")
    if founder:
        console.print(f"  founder: {founder} (--founder; the local identity {principal} stays the controller)")
    op(state, "setup_step", {"step": "install", "network": "local", "founder": founder or principal}, timeout=180)
    op(
        state,
        "setup_step",
        {
            "step": "infrastructure",
            "frontend_canister_id": ids["realm_frontend"],
            "file_registry_canister_id": ids["file_registry"],
        },
    )
    # The local file-registry has no namespace approval API: the realm keeps marketplace approval on and pins the
    # digests of the packages this tool publishes (pin_published), unless --local-no-approval turns approval off.
    state["local_no_approval"] = bool(local_no_approval)
    if local_no_approval:
        console.print("  [yellow]--local-no-approval: setup_step trust_policy require_marketplace_approval=false: "
                      "this realm installs any code its registry holds[/yellow]")
        op(state, "setup_step", {"step": "trust_policy", "require_marketplace_approval": False})
    state["deployed"] = True
    save_state(state)

    state["core_extensions"] = seed_core_extensions(state, build_ui=core_ui)
    save_state(state)
    write_local_list(state)
    pin_published(state)

    console.print("[green]✓ Local realm deployed (in setup)[/green]")
    print_token_hint()
    print_status(state)
    return state


def print_token_hint() -> None:
    """What the setup wizard's token step takes on a local network: a launch needs a treasury token."""
    console.print(f"  a launch needs a treasury token: this network's ICP ledger {LOCAL_ICP_LEDGER} (index "
                  f"{LOCAL_ICP_INDEX}), as the wizard's custom token or `realms local setup --token-canister`")


def print_status(state: Dict[str, Any]) -> None:
    ids = state.get("canisters") or {}
    console.print(f"  realm:          {frontend_url(state)}/")
    console.print(f"  realm_backend:  {ids.get('realm_backend')}")
    console.print(f"  file_registry:  {ids.get('file_registry')}")
    console.print(f"  identity:       {state.get('identity')} ({state.get('principal')})")
    console.print(f"  release:        {state.get('version')}")


def status_command(as_json: bool) -> None:
    state = require_state()
    running = network_running()
    launch = None
    if running:
        try:
            status = op(state, "setup_state", check=False, timeout=60).get("status")
            launch = status and ("not started" if status == "setup" else "completed")
        except Exception:
            launch = None
    if as_json:
        out = dict(state)
        out.update({"running": running, "url": frontend_url(state), "launch": launch})
        print(json.dumps(out, indent=2))
        return
    console.print(f"network: {'running' if running else 'stopped'}  ({network_url(state)})")
    if not state.get("core_extensions"):
        console.print("[yellow]`realms local start` did not finish: rerun it[/yellow]")
    if launch:
        console.print(f"setup launch: {launch}")
    print_status(state)


def stop_command(quiet: bool = False) -> None:
    if not (local_home() / "icp.yaml").exists():
        if not quiet:
            console.print("no local realm network to stop")
        return
    ensure_icp(yes=False)
    proc = icp(["network", "stop", "local"], check=False, timeout=120)
    if not quiet:
        if proc.returncode == 0:
            console.print("[green]✓ Local network stopped[/green] (canister state is discarded; "
                          "`realms local start --fresh` deploys a new realm)")
        else:
            console.print((proc.stderr or proc.stdout or "").strip())


def _package_kind(path: Path) -> str:
    manifest_path = path / "manifest.json"
    if not manifest_path.is_file():
        _fail(f"{path}: no manifest.json")
    manifest = json.loads(manifest_path.read_text())
    return "codex" if manifest.get("kind") == "codex" else "extension"


def _package_id(manifest: Dict[str, Any], path: Path) -> str:
    # Same precedence as publish_extension_command: extension manifests carry
    # their id in the legacy "name" field.
    return str(manifest.get("id") or manifest.get("name") or path.name)


def publish_command(paths: List[str], install: bool = False) -> None:
    from .extension import publish_codex_command, publish_extension_command

    state = require_state()
    registry = state["canisters"]["file_registry"]
    published = state.setdefault("published", {})
    # Extensions first: a codex lists them as dependencies.
    ordered = sorted((Path(p).expanduser().resolve() for p in paths), key=lambda p: _package_kind(p) == "codex")
    # A codex goes into the realm's list only with every package it depends on: say which are missing before
    # anything is uploaded (write_local_list).
    coming = {_package_id(json.loads((p / "manifest.json").read_text()), p) for p in ordered}
    for path in ordered:
        if _package_kind(path) != "codex" or state.get("local_no_approval"):
            continue
        deps = json.loads((path / "manifest.json").read_text()).get("dependencies") or []
        names = [d if isinstance(d, str) else str(d.get("id") or d.get("name") or "") for d in deps]
        missing = [d for d in names if d not in published and d not in coming]
        if missing:
            _fail(f"{path.name} depends on {', '.join(missing)}: publish {'them' if len(missing) > 1 else 'it'} first "
                  f"(realms local publish <dir> for each), or with it in one call; nothing was published")
    for path in ordered:
        kind = _package_kind(path)
        manifest = json.loads((path / "manifest.json").read_text())
        deps = manifest.get("dependencies") or []
        published[_package_id(manifest, path)] = {
            "kind": kind,
            "version": manifest.get("version"),
            "dependencies": list(deps.keys()) if isinstance(deps, dict) else list(deps),
            "path": str(path),
        }
        if kind == "extension":
            if manifest.get("runtime") == "sandboxed" and (path / "frontend").is_dir() \
                    and not _publishes_its_page(path, manifest):
                _fail(f"{path}: no frontend/dist/index.html to publish; build its frontend-rt (`realms files build`) "
                      f"or its frontend (`npm install && npm run build`) first")
            console.print(f"[bold]publish extension[/bold] {path}")
            out = publish_extension_command(
                registry, str(path), network=network_url(state), identity=LOCAL_IDENTITY
            )
        else:
            console.print(f"[bold]publish codex[/bold] {path}")
            out = publish_codex_command(
                registry, str(path), network=network_url(state), identity=LOCAL_IDENTITY
            )
        published[_package_id(manifest, path)]["digest"] = (out or {}).get("digest")
        save_state(state)
    console.print("[green]✓ Published[/green]")
    write_local_list(state)
    pin_published(state)
    if install:
        for path in ordered:
            ext_id = _package_id(json.loads((path / "manifest.json").read_text()), path)
            if _package_kind(path) == "codex":
                console.print(f"  {ext_id} is a codex: use `realms local setup --codex {ext_id}`")
                continue
            console.print(f"  extension_install {ext_id}")
            _install_extension(state, ext_id)
        console.print("[green]✓ Installed in the local realm[/green]")


def _version(state: Dict[str, Any], package: str) -> str:
    """The version of ``package`` published by `realms local publish`, else the newest in the local registry."""
    from .extension import latest_version

    published = (state.get("published", {}).get(package) or {}).get("version")
    return published or latest_version(state["canisters"]["file_registry"], package, network_url(state), LOCAL_IDENTITY)


def _install_extension(state: Dict[str, Any], ext_id: str) -> None:
    install(state, "extension_install", {"extension": ext_id, "version": _version(state, ext_id)}, ext_id)


def install_codex_dependencies(state: Dict[str, Any], codex: str) -> None:
    """Install the codex's extensions and the core extensions one call each.

    ``codex_install`` only installs the codex package; installing all
    dependencies inside one call would not fit a single message's budget.
    """
    from .extension import installed_extensions

    deps = list((state.get("published", {}).get(codex) or {}).get("dependencies") or [])
    for core in state.get("core_extensions") or []:
        if core not in deps:
            deps.append(core)
    installed = {e["id"] for e in installed_extensions(state["canisters"]["realm_backend"], network_url(state),
                                                       LOCAL_IDENTITY)}
    pending = [d for d in deps if d not in installed]
    if not pending:
        return
    console.print(f"  install {len(pending)} extensions for {codex}")
    for ext_id in pending:
        console.print(f"  extension_install {ext_id}")
        _install_extension(state, ext_id)


def setup_command(codex: str, codex_version: Optional[str], token_canister: str,
                  before_launch: Optional[Callable[[], None]] = None) -> None:
    """Install ``codex`` and launch the local realm with it; ``before_launch`` runs while the realm is still in setup, the
    last step before the launch (``launch_codex`` makes its invitation there)."""
    state = require_state()
    setup = op(state, "setup_state", timeout=60)
    if setup["status"] != "setup":
        install_codex_dependencies(state, codex)
        console.print("[green]✓ Setup already completed[/green]")
        return

    install_codex_dependencies(state, codex)
    version = codex_version or _version(state, codex)
    console.print(f"  codex_install {codex} {version}")
    res = install(state, "codex_install", {"codex": codex, "version": version}, codex)
    init = res.get("init")
    if init and not init.get("ok"):
        console.print(f"  [yellow]init hook: {init.get('error')}[/yellow]")

    console.print(f"  setup_step tokens {token_canister}")
    op(state, "setup_step", {"step": "tokens", "token_canister_id": token_canister})
    setup = op(state, "setup_state")
    if not setup["realm"].get("name"):
        op(state, "setup_step", {"step": "realm", "name": codex})
    root = setup.get("root_policy") or {}  # a realm of an earlier release does not say
    if root and not root.get("decided"):  # no codex decided it, and a realm launches only once somebody has
        console.print(f"  department_set_policy {root['department']} 1 of 1: one officer acts alone "
                      "until a vote changes it")
        op(state, "department_set_policy", {"department": root["department"], "m": 1, "n": 1})
    founder = setup.get("founder") or ""
    if founder and founder != state.get("principal"):
        # As GaaS does: the host makes the founder the realm's administrator while it is in setup, so that somebody
        # can act for a root that decides by one officer after the launch (api.setup.setup_launch). Not a founder
        # that is the local identity, which makes these calls: the realm refuses anybody a role_assign on themselves,
        # and a controller counts for nobody as an officer, so that realm launches with an empty root below.
        console.print(f"  role_assign {founder} admin")
        given = op(state, "role_assign", {"user": founder, "profile": "admin"}, check=False)
        if not given.get("ok") and "already has" not in str(given.get("error")):
            _fail(f"role_assign {founder} admin: {given.get('error')}")
    root = op(state, "setup_state").get("root_policy") or {}
    empty = bool(root.get("by_one")) and not root.get("officer")
    if empty:  # the founder is the local identity, which controls the canisters: a controller counts for nobody
        console.print(f"[yellow]  no single officer but the controller of the local canisters could fill "
                      f"{root['department']} or change how it decides: it launches with an empty root (empty_root), "
                      "and only a vote of all members could. Name another founder with realms local start --founder "
                      "to have one[/yellow]")

    if before_launch is not None:
        before_launch()
    console.print("  setup_launch" + (" empty_root" if empty else ""))
    op(state, "setup_launch", {"empty_root": True} if empty else None, timeout=600)

    state["codex"] = codex
    save_state(state)
    console.print(f"[green]✓ Realm launched with codex {codex}[/green]")
    print_status(state)


# ── start --codex ────────────────────────────────────────────────────────


def release_tag(version: str, fresh: bool) -> str:
    """The release `realms local start` runs: that of the realm it finds, else ``version``, else the one of this CLI."""
    running = "" if fresh else load_state().get("version")
    tag = running or version or cli_release_tag()
    return latest_release_tag(REALMS_REPO) if tag == "latest" else tag


def codex_packages(codex: str, tag: str) -> List[Path]:
    """The folders to publish for ``codex``: the extensions it depends on and the codex itself. ``codex`` is a folder,
    or the id of a codex of the release ``tag``; the extensions are always those of the release."""
    path = Path(codex).expanduser()
    if not (path / "manifest.json").is_file():
        if not codex or "/" in codex or "\\" in codex or codex.strip(".") == "":
            _fail(f"no codex {codex!r}: a codex of the release is named by its id, and a folder by its path")
        codices = fetch_pinned_source(tag, "codices")
        path = codices / codex
        if not codex or not (path / "manifest.json").is_file():
            known = ", ".join(sorted(p.parent.name for p in codices.glob("*/manifest.json")))
            _fail(f"no codex {codex!r}: neither a folder with a manifest.json nor one of {tag}'s ({known})")
    if _package_kind(path) != "codex":
        _fail(f"{path} is not a codex")
    needed = list(json.loads((path / "manifest.json").read_text()).get("dependencies") or [])
    if not needed:
        return [path]
    src = fetch_pinned_source(tag, "extensions")
    missing = [e for e in needed if not (src / e / "manifest.json").is_file()]
    if missing:
        _fail(f"{path.name} needs extensions {tag} does not have: {', '.join(missing)}")
    build_pages(src, needed, f"extensions of {path.name}")
    return [*(src / e for e in needed), path]


def launch_codex(state: Dict[str, Any], packages: List[Path]) -> None:
    """Publish ``packages`` (codex_packages), launch the realm with the codex, and say how to enter it. The invitation is
    made while the realm is in setup, the last step before its launch, where the founder's call makes it at once; after
    the launch the realm decides it by its own rules (``invite_command``)."""
    codex = _package_id(json.loads((packages[-1] / "manifest.json").read_text()), packages[-1])
    if op(state, "setup_state", timeout=60)["status"] != "setup":
        if state.get("codex") != codex:
            _fail(f"the local realm has already launched with {state.get('codex') or 'another codex'}: "
                  "rerun with --fresh for a new one")
        invite_command("admin")
        return
    publish_command([str(p) for p in packages])
    codes: List[str] = []
    setup_command(codex=codex, codex_version=None, token_canister=LOCAL_ICP_LEDGER,
                  before_launch=lambda: codes.extend(filter(None, [new_invite(state, "admin")])))
    if codes:
        show_invite(state, codes[0], "admin")


# An admin invitation is a key to the realm: it joins one person, within a day. Another profile's joins up to 50.
ADMIN_INVITE = {"max_uses": 1, "expires_in": 24 * 3600}
INVITE = {"max_uses": 50}


def new_invite(state: Dict[str, Any], profile: str) -> Optional[str]:
    """The code of a new invitation to ``profile``, which the realm draws: none is ever typed in. None, with what the
    realm did, when it filed the call for a vote instead (``decided``, as ``add_admin_command``)."""
    args = {"profile": profile, **(ADMIN_INVITE if profile == "admin" else INVITE)}
    reply = op(state, "invite_create", args, check=False, timeout=180)
    if not reply.get("ok"):
        _fail(f"invite_create {profile}: {reply.get('error')}")
    if reply.get("invite"):
        return reply["invite"]["code"]
    _, said = decided(state, reply)
    console.print(f"[yellow]invite_create {profile}: {said}[/yellow]")
    console.print("No invitation code: on this realm it takes the realm's vote, and a proposal carries an invitation "
                  "only with a code its proposer gives and hands on")
    return None


def show_invite(state: Dict[str, Any], code: str, profile: str) -> None:
    console.print(f"\n[bold]Open[/bold] {frontend_url(state)}/")
    console.print("  Join this Realm, then Sign in with Internet Identity.\n"
                  "  The first time: Create, Create with passkey, a name, and any number as the seed index.\n"
                  "  Later: Sign in with passkey, and the same number.")
    kept = " — it joins one person, within 24 hours" if profile == "admin" else ""
    console.print(f"  Invitation code: [bold]{code}[/bold] ({profile}{kept})")


def invite_command(profile: str) -> None:
    """A new invitation code of the local realm, and how to enter with it."""
    state = require_state()
    code = new_invite(state, profile)
    if code:
        show_invite(state, code, profile)


def add_admin_command(principal: str) -> None:
    """``principal`` a user with the admin profile: at once in setup; after the launch each step is the realm's vote,
    which the founder's yes decides only while the founder is its only voter."""
    state = require_state()
    for name, args, already in (("user_add", {"user": principal}, "already a user"),
                                ("role_assign", {"user": principal, "profile": "admin"}, "already has")):
        reply = op(state, name, args, check=False, timeout=180)
        if not reply.get("ok"):
            if already not in str(reply.get("error")):
                _fail(f"{name}: {reply.get('error')}")
            continue
        ran, said = decided(state, reply)
        if not ran:
            console.print(f"[yellow]{name} {principal}: {said}[/yellow]")
            console.print(f"{principal} is not an admin yet: it takes the realm's vote")
            return
    console.print(f"[green]✓ {principal} is an admin of the local realm[/green]")


def call_command(name: str, args: str, function_args: Optional[str], as_json: bool) -> Dict[str, Any]:
    """Operation ``name`` with JSON ``args``, or ``<extension> <function> [<json>]``: ``extension_call``.

    Returns ``{"success": bool, "response": <the reply, or the extension's result or error>}``.
    """
    from ..realm_api import call_any

    state = require_state()
    is_op = args.lstrip().startswith("{")
    try:
        payload = json.loads(args) if is_op else {
            "extension": name, "function": args, "args": json.loads(function_args or "{}")}
    except json.JSONDecodeError as e:
        _fail(f"invalid JSON arguments: {e}")
    reply = call_any(state["canisters"]["realm_backend"], name if is_op else "extension_call", payload,
                     network=network_url(state), identity=LOCAL_IDENTITY, timeout=300)
    response: Any = reply if is_op else reply.get("result") if reply.get("ok") else reply.get("error")
    result = {"success": bool(reply.get("ok")), "response": response}
    if as_json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        style = "green" if result["success"] else "red"
        console.print(response if isinstance(response, str) else json.dumps(response, indent=2),
                      style=style, markup=False)
    if not result["success"]:
        raise typer.Exit(1)
    return result
