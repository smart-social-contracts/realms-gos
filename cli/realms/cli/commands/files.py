"""File registry commands — bulk publish extensions and codices."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console

from .extension import (
    _ICP_IDENTITY_ALIASES,
    _ICP_NETWORK_ALIASES,
    publish_extension_command,
    publish_codex_command,
    publish_assistant_command,
    _dfx_call,
    _fetch_namespace_hashes,
    _publish_namespace,
    _upload_one_file,
)

console = Console()

def _registry_from_canister_ids(network: str) -> str:
    """The file_registry id recorded for ``network`` in canister_ids.json, or ''."""
    path = _find_project_root() / "canister_ids.json"
    if not path.is_file():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    return ((data.get("file_registry") or {}).get(network) or "").strip()


def file_registry_id_for(network: str) -> str:
    """The fleet file_registry for ``network``: the operator's canister_ids.json
    inventory (``casals export`` writes it), or '' — there is no baked table."""
    return _registry_from_canister_ids(network)


def _resolve_registry(network: str, registry: Optional[str]) -> str:
    if registry:
        return registry
    rid = file_registry_id_for(network)
    if not rid:
        raise typer.BadParameter(
            f"No file_registry canister ID for network '{network}'. Use --registry."
        )
    return rid


def _find_project_root() -> Path:
    """The realms-gos checkout this runs in (it holds scripts/fetch_gos_artifacts.py)."""
    p = Path.cwd()
    while p != p.parent:
        if (p / "scripts" / "fetch_gos_artifacts.py").exists():
            return p
        p = p.parent
    return Path.cwd()


# The file registry a reset installs: the release the product sheet (casals.json) pins, checked by its sha256 before
# anything is touched (a test keeps these in step with the sheet).
RESET_REGISTRY_RELEASE = "v0.1.2"
RESET_REGISTRY_SHA256 = "9e6d85c8bf4695b38c3ae63b62a2636d54c5849073cc97e98e95415e8d1a7d21"
RESET_REGISTRY_URL = ("https://github.com/smart-social-contracts/file-registry/releases/download/"
                      f"{RESET_REGISTRY_RELEASE}/file_registry.wasm.gz")


def _pinned_registry_wasm() -> Path:
    """The pinned file registry wasm, from the cache or downloaded; its sha256 checked, else nothing is installed."""
    from .local import realms_home

    dest = realms_home() / "cache" / "file-registry" / RESET_REGISTRY_RELEASE / "file_registry.wasm.gz"
    if not dest.is_file():
        import urllib.request

        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_suffix(".part")
        console.print(f"  download {RESET_REGISTRY_URL}")
        try:
            with urllib.request.urlopen(RESET_REGISTRY_URL, timeout=120) as resp:
                part.write_bytes(resp.read())
        except Exception as exc:
            part.unlink(missing_ok=True)
            raise RuntimeError(f"could not fetch file registry {RESET_REGISTRY_RELEASE}: {exc}; nothing was changed")
        part.replace(dest)
    actual = hashlib.sha256(dest.read_bytes()).hexdigest()
    if actual != RESET_REGISTRY_SHA256:
        dest.unlink(missing_ok=True)
        raise RuntimeError(f"file registry {RESET_REGISTRY_RELEASE} has sha256 {actual}, not the pinned "
                           f"{RESET_REGISTRY_SHA256} (deleted); nothing was changed")
    return dest


def files_reset_command(
    network: str,
    registry: Optional[str] = None,
    identity: Optional[str] = None,
    allow_non_local: bool = False,
    confirm_id: Optional[str] = None,
):
    """Reinstall the file registry canister (wipes all stored files).

    Only on a local replica, unless ``allow_non_local``. The pinned wasm is fetched and checked first, then the
    canister id must be typed (or given as ``confirm_id``); one reinstall, as ``identity``, does the rest."""
    from ..package_digest import is_local_network

    if not is_local_network(network) and not allow_non_local:
        raise RuntimeError(f"files reset wipes every published package: on {network} it needs --allow-non-local; "
                           "nothing was changed")
    reg = _resolve_registry(network, registry)
    root = _find_project_root()
    wasm_path = _pinned_registry_wasm()
    console.print(f"[bold red]This wipes every file of the file registry {reg} on {network} and installs "
                  f"file-registry {RESET_REGISTRY_RELEASE}.[/bold red]")
    typed = confirm_id
    if typed is None:
        if not sys.stdin.isatty():
            raise RuntimeError("no terminal to type the canister id in: pass --confirm-id <id>; nothing was changed")
        typed = typer.prompt("Type the canister id to wipe it")
    if typed.strip() != reg:
        raise RuntimeError(f"{typed.strip()!r} is not {reg}; nothing was changed")

    icp_network = ["-n", _ICP_NETWORK_ALIASES.get(network, network)]
    console.print("  Reinstalling the canister...")
    cmd = ["icp", "canister", "install", reg, "--wasm", str(wasm_path), "--mode", "reinstall", "--yes", *icp_network]
    if identity:
        cmd.extend(["--identity", _ICP_IDENTITY_ALIASES.get(identity, identity)])
    result = subprocess.run(cmd, capture_output=True, text=True, cwd=root)
    if result.returncode != 0:
        raise RuntimeError(f"canister reinstall failed: {result.stderr}")

    console.print("[bold green]File registry reset complete.[/bold green]")


# A page's packages are exactly the ones its package-lock.json lists, and no package's install script runs.
NPM_CI = ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"]


def install_page(fe_dir: Path) -> str:
    """Install the packages of the page in ``fe_dir`` from its lockfile; "" once done, else why not."""
    if not (fe_dir / "package-lock.json").is_file():
        return ("it has no package-lock.json, and a page is built only from its lockfile: make one there with "
                "`npm install --package-lock-only --ignore-scripts` and commit it")
    result = subprocess.run(NPM_CI, cwd=fe_dir, capture_output=True, text=True)
    if result.returncode != 0:
        return ("npm ci refused its package-lock.json (it does not match package.json, or a locked package could "
                f"not be fetched): {result.stderr.strip()[-300:]}")
    return ""


def files_build_command(
    extension_names: Optional[list[str]] = None,
):
    """Build frontend-rt bundles for extensions that have a package.json.

    Installs each extension's frontend-rt/ from its package-lock.json (``npm ci --ignore-scripts``), runs
    ``npm run build`` and verifies that dist/index.js is produced.
    """
    root = _find_project_root()
    ext_root = root / "extensions" / "extensions"

    if not ext_root.is_dir():
        console.print(f"[red]Extensions directory not found: {ext_root}[/red]")
        raise typer.Exit(1)

    ext_dirs = sorted([
        d for d in ext_root.iterdir()
        if d.is_dir()
        and not d.name.startswith("_")
        and (d / "frontend-rt" / "package.json").exists()
    ])

    if extension_names is not None:
        names_set = set(extension_names)
        ext_dirs = [d for d in ext_dirs if d.name in names_set]

    if not ext_dirs:
        console.print("[yellow]No extensions with frontend-rt/package.json found.[/yellow]")
        return

    console.print(f"\n[bold]Building frontend bundles for {len(ext_dirs)} extensions[/bold]\n")

    failed = []
    for ed in ext_dirs:
        fe_dir = ed / "frontend-rt"
        console.print(f"[blue]  Building {ed.name}...[/blue]")

        problem = install_page(fe_dir)
        if problem:
            console.print(f"[red]    ✗ {ed.name} is not built: {problem}[/red]")
            failed.append(ed.name)
            continue

        result = subprocess.run(
            ["npm", "run", "build"], cwd=fe_dir, capture_output=True, text=True
        )
        if result.returncode != 0:
            console.print(f"[red]    ✗ build failed[/red]")
            console.print(f"[dim]      {result.stderr.strip()[:200]}[/dim]")
            failed.append(ed.name)
            continue

        bundle = fe_dir / "dist" / "index.js"
        if not bundle.exists():
            console.print(f"[red]    ✗ dist/index.js not produced[/red]")
            failed.append(ed.name)
            continue

        size = bundle.stat().st_size
        console.print(f"[green]    ✓[/green] dist/index.js ({size:,} bytes)")

    if failed:
        console.print(f"\n[bold red]Build failed for: {', '.join(failed)}[/bold red]")
        raise typer.Exit(1)

    console.print(f"\n[bold green]All {len(ext_dirs)} extension bundles built successfully.[/bold green]")


def checkout_packages(root: Path, codex_names=None, extension_names=None, codices=True, extensions=True) -> dict:
    """The packages of the checkout at ``root``, ``{(id, version): {registry path: bytes}}``: every codex of
    codices/codices and extension of extensions/extensions (not the ``_`` folders, and only those named when names are
    given), each with the files a publish of it uploads (``extension_uploads``), as they are now."""
    from .extension import extension_uploads

    found: dict = {}
    folders = ((root / "codices" / "codices", "codex", codices, codex_names),
               (root / "extensions" / "extensions", "extension", extensions, extension_names))
    for folder, kind, wanted, names in folders:
        if not wanted or not folder.is_dir():
            continue
        for d in sorted(folder.iterdir()):
            if not d.is_dir() or d.name.startswith("_") or not (d / "manifest.json").is_file():
                continue
            if names is not None and d.name not in names:
                continue
            manifest = json.loads((d / "manifest.json").read_text())
            pid = (manifest.get("id") if kind == "codex" else None) or manifest.get("id") or manifest.get("name") or d.name
            specs, _ = extension_uploads(str(d), manifest, pid)
            found[(pid, manifest.get("version") or "0.0.0")] = {path: Path(local).read_bytes() for path, local in specs}
    return found


def files_lock_command(version: str, out: str, from_tar: Optional[str] = None) -> None:
    """Write the list of the packages of release ``version`` (written without a leading "v": 0.8.3, main) as
    ``packages.lock.json`` (package_digest.build_lock): from the checkout, or from a tar of ``realms files
    pack-packages`` (``from_tar``), which runs no build."""
    from ..package_digest import build_lock, lock_entries, read_packages_tar

    try:
        packages = read_packages_tar(Path(from_tar).read_bytes()) if from_tar else checkout_packages(
            _find_project_root())
        data = build_lock(lock_entries(packages), version)
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)
    Path(out).write_bytes(data)
    count = len(json.loads(data)["packages"])
    console.print(f"[green]✓ {out}: {count} packages of {version}[/green]")


def files_pack_packages_command(out: str) -> None:
    """Write every package of the checkout, the files a publish uploads as they are now (bundles built), as one tar of
    ext/<id>/<version>/<path> (package_digest.write_packages_tar): what a release's packages are published from, by
    ``realms files publish-packages``, so that the registry gets the bytes its list names."""
    from ..package_digest import write_packages_tar

    packages = checkout_packages(_find_project_root())
    write_packages_tar(packages, out)
    console.print(f"[green]✓ {out}: {len(packages)} packages[/green]")


def files_publish_packages_command(tar: str, lock: str, network: str, registry: Optional[str] = None,
                                   identity: Optional[str] = None) -> None:
    """Publish a release's packages from its tar (``pack-packages``) with its list (``lock``): everything is checked
    before the first upload (only regular files under ext/<id>/<version>/, no absolute path, "..", link or name twice;
    every listed package there at its listed version and digest, nothing else), and then each package's files are
    uploaded as the tar holds them."""
    from ..package_digest import check_packages, read_lock, read_packages_tar

    try:
        listed = read_lock(Path(lock).read_bytes())
        packages = read_packages_tar(Path(tar).read_bytes())
        check_packages(packages, listed)
    except ValueError as e:
        console.print(f"[red]{tar}: {e}: nothing was published[/red]")
        raise typer.Exit(1)
    reg = _resolve_registry(network, registry)
    with tempfile.TemporaryDirectory() as tmp:
        for (pid, version), files in sorted(packages.items()):
            namespace = f"ext/{pid}/{version}"
            existing = _fetch_namespace_hashes(reg, namespace, network, identity)
            for path, data in sorted(files.items()):
                local = os.path.join(tmp, "file")
                Path(local).write_bytes(data)
                if _upload_one_file(reg, namespace, path, local, network, identity, existing) == "failed":
                    console.print(f"[red]{namespace}/{path} did not upload[/red]")
                    raise typer.Exit(1)
            _publish_namespace(reg, namespace, network, identity)
            console.print(f"[green]✓ {namespace}[/green]")


def files_publish_command(
    network: str,
    registry: Optional[str] = None,
    identity: Optional[str] = None,
    extensions_only: bool = False,
    codices_only: bool = False,
    extension_names: Optional[list[str]] = None,
    codex_names: Optional[list[str]] = None,
    lock: Optional[str] = None,
):
    """Publish extensions and codices to the file registry.

    extension_names / codex_names: if provided, only publish these specific IDs.
    lock: a release's packages.lock.json; a package whose digest is not the one it lists is a failure, so what is
    published is what the list names.
    """
    from ..package_digest import lock_entries, read_lock

    if lock:  # every chosen package against the list, before anything is uploaded
        listed = read_lock(Path(lock).read_bytes())
        chosen = checkout_packages(_find_project_root(), codex_names, extension_names, codices=not extensions_only,
                                   extensions=not codices_only)
        for entry in lock_entries(chosen):
            want = listed.get(entry["id"])
            if not want or (want["version"], want["digest"]) != (entry["version"], entry["digest"]):
                console.print(f"[red]{entry['id']} {entry['version']} is {entry['digest']}, not what {lock} lists "
                              f"({want}): nothing was published[/red]")
                raise typer.Exit(1)

    reg = _resolve_registry(network, registry)
    root = _find_project_root()
    ext_root = root / "extensions" / "extensions"
    codex_root = root / "codices" / "codices"
    successes = 0
    failures = 0

    if not extensions_only:
        if codex_root.is_dir():
            codex_dirs = sorted([
                d for d in codex_root.iterdir()
                if d.is_dir() and not d.name.startswith("_")
            ])
            if codex_names is not None:
                codex_names_set = set(codex_names)
                codex_dirs = [d for d in codex_dirs if d.name in codex_names_set]
            console.print(f"\n[bold]Publishing {len(codex_dirs)} codices to {reg} ({network})[/bold]\n")
            for cd in codex_dirs:
                try:
                    publish_codex_command(
                        registry=reg,
                        source_dir=str(cd),
                        network=network,
                        identity=identity,
                        without_manifest=True,
                    )
                    if lock:  # a release publishes what its list names, and main is not in it
                        successes += 1
                        continue
                    console.print(f"also publishing {cd.name}@main")
                    publish_codex_command(
                        registry=reg,
                        source_dir=str(cd),
                        network=network,
                        identity=identity,
                        version="main",
                        without_manifest=True,
                    )
                    successes += 1
                except (typer.Exit, SystemExit):
                    failures += 1
                    console.print(f"[red]Failed to publish codex {cd.name}, continuing...[/red]")
        else:
            console.print(f"[yellow]Codices directory not found: {codex_root}[/yellow]")

    if not codices_only:
        if ext_root.is_dir():
            ext_dirs = sorted([
                d for d in ext_root.iterdir()
                if d.is_dir() and not d.name.startswith("_")
            ])
            if extension_names is not None:
                ext_names_set = set(extension_names)
                ext_dirs = [d for d in ext_dirs if d.name in ext_names_set]
            console.print(f"\n[bold]Publishing {len(ext_dirs)} extensions to {reg} ({network})[/bold]\n")
            for ed in ext_dirs:
                if not (ed / "manifest.json").exists():
                    console.print(f"[dim]  Skipping {ed.name} (no manifest.json)[/dim]")
                    continue
                try:
                    publish_extension_command(
                        registry=reg,
                        source_dir=str(ed),
                        network=network,
                        identity=identity,
                    )
                    successes += 1
                except (typer.Exit, SystemExit):
                    failures += 1
                    console.print(f"[red]Failed to publish extension {ed.name}, continuing...[/red]")
        else:
            console.print(f"[yellow]Extensions directory not found: {ext_root}[/yellow]")

    if failures and not successes:
        console.print(
            f"\n[bold red]File registry publish failed: 0 packages landed on {reg} "
            f"({failures} errors).[/bold red]"
        )
        raise typer.Exit(1)
    if failures:
        console.print(
            f"\n[yellow]File registry publish finished with {failures} failures "
            f"({successes} ok) on {reg}.[/yellow]"
        )
    else:
        console.print("\n[bold green]File registry publish complete.[/bold green]")


def files_publish_assistant_command(
    network: str,
    registry: Optional[str],
    identity: Optional[str],
    source_dir: str,
    version: Optional[str] = None,
):
    """Publish an assistant package to the file registry."""
    reg = _resolve_registry(network, registry)
    publish_assistant_command(
        registry=reg,
        source_dir=source_dir,
        version=version,
        network=network,
        identity=identity,
    )


_BRANDING_NAMESPACE = "branding"
_BRANDING_FILES = ("logo.png", "background.png")


def files_publish_branding_command(
    network: str,
    registry: Optional[str] = None,
    identity: Optional[str] = None,
    realm_names: Optional[list[str]] = None,
):
    """Publish per-realm branding images (logo.png, background.png) to the file
    registry under the ``branding`` namespace at ``<realm>/<file>``.

    Source images live in each realm's manifest directory (e.g.
    ``examples/demo/realm1/`` → realm name read from its ``manifest.json``).
    The realm backend later pulls these via ``install_branding_from_registry``
    (driven by the env's Casals arrangement) and serves them at /custom/.
    """
    reg = _resolve_registry(network, registry)
    root = _find_project_root()
    demo_root = root / "examples" / "demo"

    if not demo_root.is_dir():
        console.print(f"[red]Demo realms directory not found: {demo_root}[/red]")
        raise typer.Exit(1)

    realm_dirs = sorted([
        d for d in demo_root.iterdir()
        if d.is_dir() and (d / "manifest.json").exists()
    ])

    wanted = {n.lower() for n in realm_names} if realm_names else None
    existing = _fetch_namespace_hashes(reg, _BRANDING_NAMESPACE, network, identity)

    published = 0
    for d in realm_dirs:
        try:
            manifest = json.loads((d / "manifest.json").read_text())
        except (OSError, json.JSONDecodeError) as e:
            console.print(f"[yellow]  Skipping {d.name}: bad manifest.json ({e})[/yellow]")
            continue
        realm_key = str(manifest.get("name", d.name)).strip().lower()
        if not realm_key:
            console.print(f"[yellow]  Skipping {d.name}: no realm name in manifest[/yellow]")
            continue
        if wanted is not None and realm_key not in wanted:
            continue

        console.print(f"\n[bold]Branding for '{realm_key}' → {reg}:{_BRANDING_NAMESPACE}/{realm_key}/[/bold]")
        for fname in _BRANDING_FILES:
            local = d / fname
            if not local.exists():
                console.print(f"  [dim]⊘ {fname} not present, skipping[/dim]")
                continue
            registry_path = f"{realm_key}/{fname}"
            r = _upload_one_file(
                reg, _BRANDING_NAMESPACE, registry_path, str(local),
                network, identity, existing,
            )
            if r == "failed":
                console.print(f"[red]  ✗ failed to publish {registry_path}[/red]")
                raise typer.Exit(1)
            if r == "uploaded":
                published += 1

    _publish_namespace(reg, _BRANDING_NAMESPACE, network, identity)
    console.print(f"\n[bold green]Branding publish complete ({published} file(s) uploaded).[/bold green]")


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


_REALM_CANISTER_IDS_TEMPLATE = (
    '{"realm_backend":"$BACKEND","internet_identity":"$INTERNET_IDENTITY",'
    '"file_registry":"$FILE_REGISTRY"}'
)


def _wasm_type_for_publish(family: str, kind: str) -> str:
    """Explicit wasm_type for Casals add_authorized_wasm (issue #293)."""
    if kind == "frontend":
        return "assets"
    if kind == "backend":
        if family in ("token", "nft"):
            return "motoko"
        return "basilisk"
    return ""


def _casals_add_authorized_wasm(casals: str, params: dict, network: str, identity: Optional[str]) -> bool:
    """Call Casals add_authorized_wasm with a JSON arg. Returns success."""
    arg = json.dumps(params)
    candid_arg = '("' + arg.replace("\\", "\\\\").replace('"', '\\"') + '")'
    raw = _dfx_call(casals, "add_authorized_wasm", candid_arg, network, identity, timeout=120)
    try:
        res = json.loads(raw)
    except json.JSONDecodeError:
        res = {"raw": raw}
    if isinstance(res, dict) and res.get("ok") is True:
        console.print(f"  [green]✓[/green] authorized wasm {params.get('key')}")
        return True
    console.print(f"  [red]✗[/red] add_authorized_wasm({params.get('key')}) failed: {res}")
    return False


def files_publish_release_command(
    network: str,
    family: str,
    version: str,
    backend_wasm: Optional[str] = None,
    frontend_dist: Optional[str] = None,
    registry: Optional[str] = None,
    identity: Optional[str] = None,
    casals: Optional[str] = None,
    assets_wasm: Optional[str] = None,
    registry_backend: Optional[str] = None,
    packages_lock: Optional[str] = None,
):
    """Publish a realm release fully on-chain (replaces the GitHub-release + off-chain
    worker download path).

    Uploads:
      - the backend WASM         -> file_registry  wasm/<family>-backend/<version>/<file>
      - the frontend build dir   -> file_registry  frontend/<family>-assets/<version>/<rel>

    Then, when the relevant targets are provided:
      - --casals + --assets-wasm: authorize the backend WASM and the certified-assets
        WASM (the latter carrying bundle_namespace = the frontend namespace) so Casals
        can install + upload the bundle per realm;
      - --registry-backend: record the version in the realm version catalog.
      - --packages-lock: the release's packages.lock.json, uploaded as release/<version>/packages.lock.json; its
        sha256 (64 lowercase hex digits) goes to publish_version as ``packages_lock_sha256``. The version is written
        without a leading "v" and must be the list's ``gos_version``, which is what the realm's ``status`` says without
        its "v": a build published as ``main`` is packed with ``--version main``.
    """
    reg = _resolve_registry(network, registry)
    lock_hash = ""
    if packages_lock:
        from ..package_digest import LOCK_NAME, lock_namespace, read_lock

        if version.startswith("v"):
            raise typer.BadParameter(f"a release's list is published for {version[1:]!r}, not {version!r}: no leading v")
        try:
            read_lock(Path(packages_lock).read_bytes(), version)
        except ValueError as e:
            raise typer.BadParameter(f"{packages_lock}: {e}")
        lock_hash = _sha256_file(packages_lock)
        lock_ns = lock_namespace(version)
        console.print(f"\n[bold]Packages list → {reg}:{lock_ns}/{LOCK_NAME}[/bold]  sha256={lock_hash}")
        existing = _fetch_namespace_hashes(reg, lock_ns, network, identity)
        with tempfile.TemporaryDirectory() as tmp:
            named = os.path.join(tmp, LOCK_NAME)
            shutil.copyfile(packages_lock, named)
            if _upload_one_file(reg, lock_ns, LOCK_NAME, named, network, identity, existing) == "failed":
                raise typer.Exit(1)
        _publish_namespace(reg, lock_ns, network, identity)

    if not backend_wasm and not frontend_dist and not packages_lock:
        raise typer.BadParameter("provide at least one of --backend-wasm / --frontend-dist / --packages-lock")

    backend_ns = f"wasm/{family}-backend/{version}"
    frontend_ns = f"frontend/{family}-assets/{version}"
    backend_key = f"{family}-backend@{version}"
    frontend_key = f"{family}-assets@{version}"
    backend_hash = ""
    backend_path = ""

    # 1. Backend WASM -------------------------------------------------------
    if backend_wasm:
        if not os.path.isfile(backend_wasm):
            raise typer.BadParameter(f"backend wasm not found: {backend_wasm}")
        backend_path = os.path.basename(backend_wasm)
        backend_hash = _sha256_file(backend_wasm)
        console.print(f"\n[bold]Backend WASM → {reg}:{backend_ns}/{backend_path}[/bold]")
        console.print(f"  sha256={backend_hash}")
        existing = _fetch_namespace_hashes(reg, backend_ns, network, identity)
        if _upload_one_file(reg, backend_ns, backend_path, backend_wasm, network, identity, existing) == "failed":
            raise typer.Exit(1)
        _publish_namespace(reg, backend_ns, network, identity)

    # 2. Frontend bundle ----------------------------------------------------
    fe_count = 0
    if frontend_dist:
        if not os.path.isdir(frontend_dist):
            raise typer.BadParameter(f"frontend dist not found: {frontend_dist}")
        console.print(f"\n[bold]Frontend bundle → {reg}:{frontend_ns}/[/bold]")
        existing = _fetch_namespace_hashes(reg, frontend_ns, network, identity)
        failed = 0
        for root, _dirs, files in os.walk(frontend_dist):
            for fname in sorted(files):
                local = os.path.join(root, fname)
                rel = os.path.relpath(local, frontend_dist).replace(os.sep, "/")
                r = _upload_one_file(reg, frontend_ns, rel, local, network, identity, existing)
                if r == "failed":
                    failed += 1
                elif r == "uploaded":
                    fe_count += 1
        if failed:
            console.print(f"[red]frontend upload had {failed} failures[/red]")
            raise typer.Exit(1)
        _publish_namespace(reg, frontend_ns, network, identity)
        console.print(f"  {fe_count} files uploaded")

    # 3. Authorize in Casals ------------------------------------------------
    if casals:
        console.print(f"\n[bold]Authorizing WASMs in Casals {casals}[/bold]")
        if backend_wasm:
            _casals_add_authorized_wasm(casals, {
                "key": backend_key, "kind": "backend",
                "registry_namespace": backend_ns, "registry_path": backend_path,
                "wasm_hash": backend_hash,
                "wasm_type": _wasm_type_for_publish(family, "backend"),
                "description": f"{family} realm backend {version}",
            }, network, identity)
        if frontend_dist:
            if not assets_wasm or not os.path.isfile(assets_wasm):
                console.print(
                    "  [yellow]![/yellow] skipping frontend authorize: pass --assets-wasm "
                    "(the certified-assets canister WASM) to authorize the frontend"
                )
            else:
                assets_hash = _sha256_file(assets_wasm)
                assets_ns = f"wasm/{family}-assetstorage/{version}"
                assets_path = os.path.basename(assets_wasm)
                console.print(f"  assets wasm → {reg}:{assets_ns}/{assets_path} (sha256={assets_hash})")
                ex = _fetch_namespace_hashes(reg, assets_ns, network, identity)
                if _upload_one_file(reg, assets_ns, assets_path, assets_wasm, network, identity, ex) != "failed":
                    _publish_namespace(reg, assets_ns, network, identity)
                _casals_add_authorized_wasm(casals, {
                    "key": frontend_key, "kind": "frontend",
                    "registry_namespace": assets_ns, "registry_path": assets_path,
                    "wasm_hash": assets_hash,
                    "wasm_type": _wasm_type_for_publish(family, "frontend"),
                    "bundle_namespace": frontend_ns,
                    "description": f"{family} realm frontend {version}",
                    **(
                        {"canister_ids_template": _REALM_CANISTER_IDS_TEMPLATE}
                        if family == "realm" else {}
                    ),
                }, network, identity)

    # 4. Record the version in the realm catalog ----------------------------
    if registry_backend:
        console.print(f"\n[bold]Publishing version {version} to registry {registry_backend}[/bold]")
        pv = json.dumps({
            "version": version,
            "backend_wasm_url": f"fileregistry://{reg}/{backend_ns}/{backend_path}" if backend_wasm else "",
            "frontend_tar_url": f"fileregistry://{reg}/{frontend_ns}" if frontend_dist else "",
            "backend_wasm_hash": backend_hash,
            "frontend_tar_hash": "",
            **({"packages_lock_sha256": lock_hash} if lock_hash else {}),
        })
        candid_arg = '("' + pv.replace("\\", "\\\\").replace('"', '\\"') + '")'
        raw = _dfx_call(registry_backend, "publish_version", candid_arg, network, identity, timeout=120)
        console.print(f"  registry: {raw}")

    console.print("\n[bold green]Release publish complete.[/bold green]")
