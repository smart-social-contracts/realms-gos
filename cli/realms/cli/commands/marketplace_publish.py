"""``realms marketplace publish`` — list every first-party package on a marketplace.

For each extension in ``extensions/extensions/*`` and codex in
``codices/codices/*`` (the same set ``realms files publish`` uploads) this
creates or updates the marketplace listing pointing at the package's file
registry namespace, signed by ``--identity``, the publisher. A reviewer then
approves it, which stamps the approval on the registry and marks the listing
``verified``: ``--reviewer-identity``, another key, since nobody reviews a
listing of their own. Without it the listings wait for a review, and the
command says how to give it (``--review-only``, from any machine that holds
the reviewer's key). With ``--reviews-file`` a Casals commander reviews: the
command writes every review as the one text that ``review_packages`` takes, and
the commander makes that call on Casals' website.

Authorization comes from the Casals sheet, not from being a controller: the
``admin_grant_publisher`` config row licenses the publisher, and on a local
replica a row of its own makes the reviewer one. Everything here is a plain
ingress call.
"""

from __future__ import annotations

import json
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

import typer
from rich.console import Console
from rich.table import Table

from .extension import _dfx_call

console = Console()


# ── candid text encoding ─────────────────────────────────────────────────────


def candid_text(value: str) -> str:
    """A candid ``text`` literal: only backslash and double quote need escaping."""
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def candid_record(fields: dict) -> str:
    """``record { k = v; … }`` with str → text, int → nat64, bool → bool."""
    parts = []
    for key, val in fields.items():
        if isinstance(val, bool):
            lit = "true" if val else "false"
        elif isinstance(val, int):
            lit = f"{val} : nat64"
        else:
            lit = candid_text(val)
        parts.append(f"{key} = {lit}")
    return "(record { " + "; ".join(parts) + " })"


# ── package discovery ────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Listing:
    kind: str  # extension | codex
    item_id: str
    fields: dict  # ExtensionInput / CodexInput minus the registry columns
    # Registry namespace prefix the package was published under. `realms files
    # publish` uploads every extension, and every unified codex (manifest
    # `kind: codex` with a backend/ dir — issue #244), to `ext/<id>/<version>`;
    # only a legacy loose-files codex still lands under the deprecated `codex/`.
    namespace_prefix: str = "ext"


def _display_name(manifest: dict, fallback: str) -> str:
    label = manifest.get("sidebar_label") or manifest.get("title") or manifest.get("display_name")
    if isinstance(label, dict):
        label = label.get("en") or next(iter(label.values()), "")
    if isinstance(label, str) and label.strip():
        return label.strip()
    return fallback.replace("_", " ").replace("-", " ").title()


def _text(value) -> str:
    if isinstance(value, dict):
        value = value.get("en") or next(iter(value.values()), "")
    return str(value or "").strip()


def _categories(manifest: dict) -> str:
    cats = manifest.get("categories") or []
    if isinstance(cats, str):
        return cats
    return ",".join(str(c) for c in cats)


def _screenshots(manifest: dict) -> str:
    """Package-relative paths, comma-joined as the listing stores them."""
    shots = manifest.get("screenshots") or []
    if not isinstance(shots, list):
        return ""
    return ",".join(s.strip() for s in shots if isinstance(s, str) and s.strip())


def extension_listing(manifest: dict, dir_name: str) -> Listing:
    ext_id = str(manifest.get("name") or dir_name).strip()
    version = str(manifest.get("version") or "").strip()
    if not version:
        raise ValueError(f"{dir_name}: manifest has no version")
    return Listing("extension", ext_id, {
        "extension_id": ext_id,
        "name": _display_name(manifest, ext_id),
        "description": _text(manifest.get("description")),
        "version": version,
        "price_e8s": 0,
        "icon": _text(manifest.get("icon")),
        "categories": _categories(manifest),
        "screenshots": _screenshots(manifest),
        "download_url": _text(manifest.get("doc_url") or manifest.get("repository")),
    })


def codex_listing(manifest: dict, dir_name: str, *, unified: bool = True) -> Listing:
    codex_id = str(manifest.get("id") or manifest.get("name") or dir_name).strip()
    version = str(manifest.get("version") or "").strip()
    if not version:
        raise ValueError(f"{dir_name}: manifest has no version")
    return Listing("codex", codex_id, {
        "codex_id": codex_id,
        "realm_type": _text(manifest.get("realm_type")),
        "name": _display_name(manifest, codex_id),
        "description": _text(manifest.get("description")),
        "version": version,
        "price_e8s": 0,
        "icon": _text(manifest.get("icon")),
        "categories": _categories(manifest),
    }, namespace_prefix="ext" if unified else "codex")


def _is_unified_codex(manifest: dict, source_dir: Path) -> bool:
    """Same test as ``publish_codex_command``: kind codex + a backend/ dir."""
    return manifest.get("kind") == "codex" and (source_dir / "backend").is_dir()


def discover(root: Path, *, extensions: Optional[set[str]] = None, codices: Optional[set[str]] = None,
             extensions_only: bool = False, codices_only: bool = False) -> list[Listing]:
    """Same walk as ``realms files publish``: manifest-bearing dirs, ``_``-prefixed skipped. An extension whose
    manifest says ``"deprecated": true`` is left out: its files stay published for realms that run it, but the
    marketplace no longer offers it."""
    out: list[Listing] = []
    if not extensions_only:
        codex_root = root / "codices" / "codices"
        if codex_root.is_dir():
            for d in sorted(codex_root.iterdir()):
                if not d.is_dir() or d.name.startswith("_") or not (d / "manifest.json").exists():
                    continue
                if codices is not None and d.name not in codices:
                    continue
                manifest = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
                out.append(codex_listing(manifest, d.name, unified=_is_unified_codex(manifest, d)))
    if not codices_only:
        ext_root = root / "extensions" / "extensions"
        if ext_root.is_dir():
            for d in sorted(ext_root.iterdir()):
                if not d.is_dir() or d.name.startswith("_") or not (d / "manifest.json").exists():
                    continue
                if extensions is not None and d.name not in extensions:
                    continue
                manifest = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
                if manifest.get("deprecated"):
                    # Publishing relists: update_extension sets is_active again, undoing the developer's delisting.
                    console.print(f"[dim]{d.name}: deprecated, not listed[/dim]")
                    continue
                out.append(extension_listing(manifest, d.name))
    return out


def item_kind_for(listing: Listing) -> str:
    """The marketplace's ``item_kind`` vocabulary (``review_package``,
    approval APIs): ``ext`` / ``codex`` — the listing's kind, not the
    registry namespace prefix (a unified codex is listed as a codex but
    stored under ``ext/``)."""
    return "ext" if listing.kind == "extension" else "codex"


def namespace_for(listing: Listing) -> str:
    """The registry namespace ``realms files publish`` uploaded the package to."""
    return f"{listing.namespace_prefix}/{listing.item_id}/{listing.fields['version']}"


def listing_input(listing: Listing, registry: str) -> str:
    fields = dict(listing.fields)
    fields["file_registry_canister_id"] = registry
    fields["file_registry_namespace"] = namespace_for(listing)
    return candid_record(fields)


# ── result parsing ───────────────────────────────────────────────────────────


# Candid field-id hashes of the Result variant tags: icp prints them instead of
# the names when it cannot fetch the canister's candid interface.
_OK_TAGS = ("Ok", "17_724", "17724")
_ERR_TAGS = ("Err", "3_456_837", "3456837")


def parse_generic_result(raw: str) -> tuple[bool, str]:
    """``(variant { Ok = "…" })`` / ``(variant { Err = "…" })`` → (ok, message)."""
    text = (raw or "").strip()
    head = text.split("=")[0] if "=" in text else text
    ok = any(tag in head for tag in _OK_TAGS) and not any(tag in head for tag in _ERR_TAGS)
    msg = text
    if "=" in text:
        msg = text.split("=", 1)[1].strip().rstrip("})").strip().strip('"')
    return ok, msg


def parse_review_result(raw: str) -> tuple[bool, str]:
    """``review_package`` returns JSON text."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return False, str(raw)[:200]
    if isinstance(data, dict):
        return bool(data.get("success")), str(data.get("error") or data.get("verification_status") or "")
    return False, str(raw)[:200]


# ── the command ──────────────────────────────────────────────────────────────


WAITING = "waiting for a review"

# What a review without a release's list vouches for, said once by the command
REGISTRY_ONLY = ("the reviews name the digest of what the registry holds now: pass --packages-lock "
                 "<packages.lock.json> to review the digests a release lists")


def listed_digest(lock: dict, lst: Listing) -> str:
    """The digest a release's list (``package_digest.read_lock``) has for this listing's id, version and kind; a
    ValueError when it has none."""
    entry = lock.get(lst.item_id)
    if entry is None:
        raise ValueError(f"{lst.item_id} is not in the release's list")
    if entry.get("kind") != lst.kind:
        raise ValueError(f"the release's list has {lst.item_id} as {entry.get('kind')}, not {lst.kind}")
    if entry.get("version") != lst.fields["version"]:
        raise ValueError(f"the release's list has {lst.item_id} {entry.get('version')}, not {lst.fields['version']}")
    return entry["digest"]


def review_command_for(marketplace: str, registry: str, network: str, filters: str = "",
                       packages_lock: Optional[str] = None, reviews_file: Optional[str] = None) -> str:
    """The command that gives the reviews the listings wait for, from a machine that holds the reviewer's key. It
    names the release's list the reviews must follow: the publisher's, or a place for it."""
    from ..package_digest import is_local_network

    lock = shlex.quote(packages_lock) if packages_lock else "<release packages.lock.json>"
    reviewer = "--reviewer-identity <reviewer>"
    if reviews_file or not is_local_network(network):
        reviewer = f"--reviews-file {shlex.quote(reviews_file) if reviews_file else '<file for a Casals commander>'}"
    return (f"realms marketplace publish --review-only -m {marketplace} -r {registry} -n {network}{filters} "
            f"--packages-lock {lock} {reviewer}")


def lock_required(network: str, approve: bool, review_only: bool) -> bool:
    """A review names a release's digest, not what the registry holds when it runs: so --review-only always needs the
    release's list, and so does any run that reviews off a local replica."""
    from ..package_digest import is_local_network

    return review_only or (approve and not is_local_network(network))


def publish_listings(
    listings: Iterable[Listing],
    *,
    marketplace: str,
    registry: str,
    network: str,
    identity: Optional[str],
    approve: bool,
    reviewer_identity: Optional[str] = None,
    review_only: bool = False,
    call=_dfx_call,
    digest_of=None,
    lock: Optional[dict] = None,
    collected: Optional[list] = None,
) -> tuple[int, int, list]:
    """Create/update each listing as ``identity`` (unless ``review_only``), then, with ``approve``, review it as
    ``reviewer_identity``. Returns (ok, failed, waiting): ``waiting`` lists the listings published that wait for a
    review, because no reviewer was named. With ``collected``, a list, each review is added to it for a Casals commander
    and none is sent here.

    A review names the listing's version and a package digest, which the registry refuses unless its files have it.
    With ``lock``, a release's packages.lock.json (``package_digest.read_lock``), the digest is the one the list has for
    that id and version, and a listing the list lacks, or has at another version or as another kind, is a failure, not
    reviewed: the review vouches for the release's bytes. Without it, the digest of what the registry holds in the
    namespace now, read and hashed here as a realm's install will (``digest_of(namespace)``, by default
    ``package_digest.registry_package_digest``)."""
    if digest_of is None:
        from ..package_digest import registry_caller, registry_package_digest

        def digest_of(namespace):
            return registry_package_digest(registry_caller(registry, network, reviewer_identity or identity), namespace)
    ok = failed = 0
    waiting = []
    table = Table(title=f"Marketplace {marketplace} ({network})")
    table.add_column("kind")
    table.add_column("id")
    table.add_column("version")
    table.add_column("listing")
    table.add_column("review")
    for lst in listings:
        if review_only:
            created, msg = True, "-"
        else:
            method = "create_extension" if lst.kind == "extension" else "create_codex"
            raw = call(marketplace, method, listing_input(lst, registry), network, identity, raise_on_error=False)
            created, msg = parse_generic_result(str(raw))
        review = "-"
        done = created
        if created and approve and reviewer_identity is None and collected is None:
            review = f"[yellow]{WAITING}[/yellow]"
            waiting.append(lst)
        elif created and approve:
            try:
                digest = listed_digest(lock, lst) if lock is not None else digest_of(namespace_for(lst))
            except (ValueError, KeyError) as exc:
                approved, detail = False, f"no digest of {namespace_for(lst)}: {exc}"
            else:
                if collected is not None:
                    collected.append({"kind": item_kind_for(lst), "id": lst.item_id, "version": lst.fields["version"],
                                      "digest": digest, "approve": True, "notes": "first-party package"})
                    approved, detail = True, WAITING
                else:
                    args = (f'({candid_text(item_kind_for(lst))}, {candid_text(lst.item_id)}, '
                            f'{candid_text(lst.fields["version"])}, {candid_text(digest)}, true, '
                            f'{candid_text("first-party package")})')
                    raw2 = call(marketplace, "review_package", args, network, reviewer_identity, raise_on_error=False)
                    approved, detail = parse_review_result(str(raw2))
            review = f"[green]{detail or 'verified'}[/green]" if approved else f"[red]{detail}[/red]"
            done = approved
        table.add_row(lst.kind, lst.item_id, lst.fields["version"],
                      f"[green]{msg}[/green]" if created or msg.startswith(("created", "updated")) else f"[red]{msg}[/red]",
                      review)
        if done:
            ok += 1
        else:
            failed += 1
    console.print(table)
    return ok, failed, waiting


def marketplace_publish_command(
    marketplace: str,
    registry: str,
    network: str,
    identity: Optional[str],
    extensions_only: bool,
    codices_only: bool,
    extensions_filter: str,
    codices_filter: str,
    approve: bool,
    reviewer_identity: Optional[str] = None,
    review_only: bool = False,
    packages_lock: Optional[str] = None,
    project_root: Optional[Path] = None,
    reviews_file: Optional[str] = None,
) -> None:
    from .files import _find_project_root
    from ..package_digest import read_lock

    if reviewer_identity is not None and reviewer_identity == identity:
        console.print("[red]--reviewer-identity names the publisher: the marketplace refuses a review of one's own "
                      "listing, so name another key[/red]")
        raise typer.Exit(code=2)
    if reviews_file and (reviewer_identity is not None or not approve):
        console.print("[red]--reviews-file takes neither --reviewer-identity nor --no-approve[/red]")
        raise typer.Exit(code=2)
    if review_only and reviewer_identity is None and not reviews_file:
        console.print("[red]--review-only needs --reviewer-identity, the key that reviews, or --reviews-file[/red]")
        raise typer.Exit(code=2)
    if not packages_lock and lock_required(network, approve, review_only):
        why = "--review-only" if review_only else f"a review on {network}"
        console.print(f"[red]{why} needs --packages-lock <packages.lock.json>: the reviews name the digests a "
                      "release lists, not what the registry holds when they run[/red]")
        raise typer.Exit(code=2)
    lock = None
    if packages_lock:
        try:
            lock = read_lock(Path(packages_lock).read_bytes())
        except (OSError, ValueError) as exc:
            console.print(f"[red]--packages-lock {packages_lock}: {exc}[/red]")
            raise typer.Exit(code=2)

    root = project_root or _find_project_root()
    ext_names = {s.strip() for s in extensions_filter.split(",") if s.strip()} if extensions_filter else None
    cdx_names = {s.strip() for s in codices_filter.split(",") if s.strip()} if codices_filter else None
    try:
        listings = discover(root, extensions=ext_names, codices=cdx_names,
                            extensions_only=extensions_only, codices_only=codices_only)
    except (ValueError, json.JSONDecodeError) as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=2)
    if not listings:
        console.print("[yellow]nothing to list[/yellow]")
        raise typer.Exit(code=1)
    if reviews_file:
        try:
            Path(reviews_file).write_text("", encoding="utf-8")  # before anything is sent; and no older text stays
        except OSError as exc:
            console.print(f"[red]--reviews-file {reviews_file}: {exc}[/red]")
            raise typer.Exit(code=2)
    console.print(f"{len(listings)} listing(s) → registry {registry}")
    if approve and (reviews_file or reviewer_identity is not None) and lock is None:
        console.print(f"[yellow]{REGISTRY_ONLY}[/yellow]")
    collected = [] if reviews_file else None
    ok, failed, waiting = publish_listings(listings, marketplace=marketplace, registry=registry, network=network,
                                           identity=identity, approve=approve, reviewer_identity=reviewer_identity,
                                           review_only=review_only, lock=lock, collected=collected)
    if collected:
        Path(reviews_file).write_text(json.dumps({"reviews": collected}, separators=(",", ":")), encoding="utf-8")
        console.print(f"[yellow]{ok} listing(s) {WAITING}: {reviews_file}[/yellow]", soft_wrap=True)
        console.print("A Casals commander gives them: on Casals' Operator access page, under Your canister calls, paste the "
                      "file's text into review_packages of the marketplace and press Call. Read the answer: they are approved "
                      f'when it says "success": true, "reviewed": {ok}.', soft_wrap=True)
        console.print("The text for every listing again: "
                      f"{review_command_for(marketplace, registry, network, '', packages_lock, reviews_file)}", soft_wrap=True)
    if failed:
        console.print(f"[red]{failed} listing(s) failed, {ok} ok[/red]")
        raise typer.Exit(code=1)
    if collected:
        return
    if waiting:
        filters = "".join(f" --{flag} {','.join(names)}" for flag, names in (
            ("extensions", [lst.item_id for lst in waiting if lst.kind == "extension"]),
            ("codices", [lst.item_id for lst in waiting if lst.kind == "codex"])) if names)
        names = ", ".join(f"{lst.kind} {lst.item_id} {lst.fields.get('version', '')}" for lst in waiting)
        console.print(f"[yellow]{len(waiting)} listing(s) published, {WAITING}: {names}[/yellow]")
        console.print(f"Review them with: {review_command_for(marketplace, registry, network, filters, packages_lock)}")
        return
    if approve:
        console.print(f"[green]{ok} listing(s) verified[/green]")
    else:
        console.print(f"[green]{ok} listing(s) published, not reviewed (--no-approve)[/green]")
