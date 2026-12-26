"""``realms extension reinstall-by-list``: install again each extension of a realm that its release's list names at
another version or digest, or that it installed before it kept digests.

A realm page runs an extension only when the list of the realm's release names its id, version and digest. An
extension installed before the realm kept digests has none, so its page does not open until it is installed again,
and upgrading the realm installs nothing. The list is ``release/<version>/packages.lock.json`` in the realm's file
registry, read with the installer's rules and checked against the sha256 the realm registry's catalog keeps for the
release. What the list does not name is left alone.

Each install names the listed version and digest as its checksum. In setup it runs at once; after the launch it is a
realm-wide proposal, as the install's vote is what approves a named digest. What the realm did is said through
``realm_api.outcome``: carried out, proposed with its number, or refused. An install still proposed from an earlier run
is not proposed again, so the command can run again safely.
"""

import hashlib
import json
from typing import Callable, Dict, List, Optional, Tuple

import typer
from rich.console import Console
from rich.table import Table

from ..package_digest import bare_version, read_lock, registry_caller, registry_lock_file
from ..realm_api import call_op, outcome

console = Console()

UP_TO_DATE = "up to date"
NO_DIGEST = "no digest"
OTHER_VERSION = "other version"
OTHER_DIGEST = "other digest"
NOT_LISTED = "not in the list"


def state_of(installed: dict, listed: Optional[dict]) -> str:
    """How an installed extension stands against its entry in the list (None: the list does not name it)."""
    if listed is None:
        return NOT_LISTED
    if installed.get("version") != listed["version"]:
        return OTHER_VERSION
    if not installed.get("digest"):
        return NO_DIGEST
    return UP_TO_DATE if installed["digest"] == listed["digest"] else OTHER_DIGEST


def plan(installed: List[dict], listed: Dict[str, dict]) -> List[dict]:
    """One row per installed extension: what it is, what the list names, and its ``state``."""
    rows = []
    for ext in sorted(installed, key=lambda e: e["id"]):
        entry = listed.get(ext["id"]) if (listed.get(ext["id"]) or {}).get("kind") == "extension" else None
        rows.append({"id": ext["id"], "version": ext.get("version") or "", "digest": ext.get("digest") or "",
                     "listed": entry, "state": state_of(ext, entry)})
    return rows


def checked_list(registry: Callable[..., dict], catalog: Callable[[], dict], version: str) -> Dict[str, dict]:
    """The list of release ``version``, whose sha256 is the one the catalog keeps for it; a ValueError otherwise."""
    gos_version = bare_version(version)
    data = registry_lock_file(registry, version)
    if data is None:
        raise ValueError(f"the file registry holds no list for release {gos_version}")
    versions = catalog().get("versions") or []
    kept = next((v.get("packages_lock_sha256") for v in versions
                 if bare_version(v.get("version") or "") == gos_version), None)
    if not kept:
        raise ValueError(f"the catalog keeps no list for release {gos_version}")
    found = hashlib.sha256(data).hexdigest()
    if found != kept:
        raise ValueError(f"the list of release {gos_version} has sha256 {found}, not the {kept} the catalog keeps")
    return read_lock(data, gos_version)


def install_title(row: dict) -> str:
    """The title of the proposal that installs ``row`` again: it names the extension, version and digest."""
    return f"Reinstall {row['id']} {row['listed']['version']} by the release's list ({row['listed']['digest']})"


def install_action(row: dict) -> dict:
    """What the proposal that installs ``row`` again does: extension_install at its listed version and digest."""
    return {"op": "extension_install",
            "args": {"extension": row["id"], "version": row["listed"]["version"], "checksum": row["listed"]["digest"]}}


def action_key(action) -> str:
    return json.dumps(action, sort_keys=True)


def open_installs(realm: Callable[..., dict]) -> Dict[str, str]:
    """The proposals still voting, by what each does (``action_key`` of its action): their ids. A run takes an open
    proposal for an earlier run's only when it does exactly the install, never by its title, which any member who
    files a proposal chooses."""
    found, start = {}, 1
    while start is not None:
        reply = realm("proposal_list", {"status": "voting", "from": start, "count": 500}, read=True)
        if not reply.get("ok"):
            raise ValueError(f"proposal_list: {reply.get('error')}")
        found.update({action_key(p["action"]): p["id"] for p in reply.get("proposals") or []
                      if isinstance(p.get("action"), dict)})
        start = reply.get("next")
    return found


def install(realm: Callable[..., dict], row: dict, launched: bool, waiting: Dict[str, str],
            vote: bool) -> Tuple[str, str]:
    """Install ``row`` at its listed version and digest. Returns ``(result, said)``: result is done, proposed or
    refused."""
    action = install_action(row)
    if not launched:
        reply = realm("extension_install", action["args"])
    elif action_key(action) in waiting:
        return "proposed", f"proposed already, number {waiting[action_key(action)]}"
    else:
        filed = realm("proposal_create", {"title": install_title(row), "action": action})
        reply = {**filed, "requires_vote": True}
    if not reply.get("ok"):
        return "refused", f"refused: {reply.get('error')}"
    ran, said = outcome(reply, realm, vote=vote)
    return ("done" if ran else "proposed"), said


def survey(realm: Callable[..., dict], registry: Callable[..., dict],
           catalog: Callable[[], dict]) -> Tuple[dict, List[dict]]:
    """The realm's ``status`` and the table of its extensions against its release's list (``plan``)."""
    status = realm("status", {}, read=True)
    listed = checked_list(registry, catalog, status.get("version") or "")
    installed, start = [], 1
    while start is not None:
        reply = realm("extension_list", {"from": start, "count": 100}, read=True)
        if not reply.get("ok"):
            raise ValueError(f"extension_list: {reply.get('error')}")
        installed += reply["extensions"]
        start = reply.get("next")
    return status, plan(installed, listed)


def carry_out(realm: Callable[..., dict], status: dict, rows: List[dict], vote: bool = False) -> List[dict]:
    """Each listed extension that is not up to date installed again; ``result`` and ``said`` on the rows it asked for,
    ``said`` on those the list does not name. Returns the rows."""
    launched = status.get("status") not in (None, "", "setup")
    waiting = open_installs(realm) if launched else {}
    for row in rows:
        if row["state"] in (OTHER_VERSION, NO_DIGEST, OTHER_DIGEST):
            row["result"], row["said"] = install(realm, row, launched, waiting, vote)
        elif row["state"] == NOT_LISTED:
            row["said"] = "left as it is: the release's list does not name it"
    return rows


def show(rows: List[dict], title: str) -> None:
    table = Table(title=title)
    for column in ("Extension", "Installed", "Listed", "State"):
        table.add_column(column)
    for row in rows:
        listed = row["listed"]["version"] if row["listed"] else ""
        table.add_row(row["id"], row["version"] + ("" if row["digest"] else " (no digest)"), listed, row["state"])
    console.print(table)


def reinstall_by_list_command(canister: str, registry: str, realm_registry: str, network: str = "local",
                              identity: Optional[str] = None, dry_run: bool = False) -> None:
    """``realms extension reinstall-by-list``: the table first; with ``dry_run`` only the table. A refusal, or a list
    that cannot be read or checked, ends with exit code 1."""
    def realm(op, args=None, read=False):
        return call_op(canister, op, args, network=network, identity=identity, read=read, timeout=600)

    def catalog():
        from .extension import _dfx_call

        return json.loads(_dfx_call(realm_registry, "list_versions", "()", network, identity, is_query=True))

    try:
        status, rows = survey(realm, registry_caller(registry, network, identity), catalog)
        show(rows, f"Extensions of {canister} against its release's list")
        if dry_run:
            return
        # On a realm on this machine the identity is its founder, a member, whose yes it casts.
        after = carry_out(realm, status, rows, vote=network == "local")
    except ValueError as e:
        console.print(f"[red]Error: {e}[/red]")
        raise typer.Exit(1)
    asked = [r for r in after if "result" in r]
    for row in after:
        if "said" in row:
            console.print(f"  {row['id']}: {row['said']}", markup=False)
    if not asked:
        console.print("[green]Every extension the list names is up to date.[/green]")
    if any(r["result"] == "refused" for r in asked):
        raise typer.Exit(1)
