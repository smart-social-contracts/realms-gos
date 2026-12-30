"""``realms prodcopy``: a minimum copy of production, rebuilt from what prod runs.

    realms prodcopy describe --sheet <gaas casals.json> --sheet <realms-product casals.json> --sheet <casals casals.json> \\
        --out prod-manifest.json
    realms prodcopy apply prod-manifest.json --to local --checkout casals=<Casals checkout>
    realms prodcopy compare prod-manifest.json --to local

``describe`` reads prod anonymously (``prodcopy_describe``); ``apply`` and
``compare`` build and check a local copy (``prodcopy_local``). Every release
after go-live is rehearsed on such a copy, then on staging, before prod.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import subprocess
from pathlib import Path
from typing import List, Optional

import typer
from rich.console import Console
from rich.table import Table

from realms.cli.commands import prodcopy_describe as describe_mod
from realms.cli.commands import prodcopy_local as local_mod

console = Console()
prodcopy_app = typer.Typer(pretty_exceptions_show_locals=False, name="prodcopy", help="A minimum copy of prod: describe it, build it locally, compare")


@prodcopy_app.command("describe")
def describe_cmd(
    sheets: List[Path] = typer.Option(..., "--sheet", help="A prod sheet (casals.json), once per orchestra"),
    out: Path = typer.Option(Path("prod-manifest.json"), "--out", help="Where to write the manifest"),
    bindings: Path = typer.Option(local_mod.PRODUCTION_HOME, "--bindings",
                                  help="The CASALS_HOME holding <sheet>.production.json (conductor and deployer ids)"),
    monitor_url: str = typer.Option(describe_mod.MONITOR_URL, "--monitor-url"),
    record: Optional[Path] = typer.Option(None, "--record", help="Also save every reply read (a test fixture)"),
) -> None:
    """Read prod into one manifest, as anonymous: canisters, pins, live hashes, drift, registry settings. The monitor's
    key, when it asks for one, comes from CASALS_MONITOR_KEY (the operator's token, or the conductor's read key)."""
    reader = describe_mod.ProdReader(monitor_url)
    specs = []
    for path in sheets:
        sheet = json.loads(path.read_text())
        bound = json.loads((bindings / f"{sheet['name']}.{local_mod.PROD_ENV}.json").read_text())
        specs.append({"sheet": sheet, "origin": describe_mod.sheet_origin(path), "sheet_dir": path.parent,
                      "conductor": bound["backend_id"], "deployer": bound.get("deployer")})
    try:
        manifest = describe_mod.describe(reader, specs)
    except describe_mod.MonitorKeyMissing as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1)
    finally:
        if record:
            record.write_text(json.dumps(reader.record, indent=1) + "\n")
    out.write_text(json.dumps(manifest, indent=2) + "\n")
    table = Table("orchestra", "canister", "id", "wasm", "live", "drift", "artifact")
    for row in describe_mod.summary_rows(manifest):
        table.add_row(*row)
    console.print(table)
    console.print(f"manifest: {out}")


@prodcopy_app.command("apply")
def apply_cmd(
    manifest_path: Path = typer.Argument(..., help="A manifest from `realms prodcopy describe`"),
    to: str = typer.Option(..., "--to", help="Only `local`"),
    workdir: Path = typer.Option(Path("prodcopy"), "--workdir", help="Sheets and fetched artifacts go here"),
    checkouts: List[str] = typer.Option([], "--checkout", help="NAME=DIR: where an orchestra's local: files are"),
    only: List[str] = typer.Option([], "--only", help="Build only these orchestras (and nothing they need)"),
    casals: str = typer.Option("casals", "--casals", help="The casals CLI (the version prod's conductors run)"),
    casals_home: Path = typer.Option(local_mod.DEFAULT_HOME, "--casals-home", help="The copy's own CASALS_HOME"),
    port: int = typer.Option(local_mod.DEFAULT_PORT, "--port", help="The copy's own replica port"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Write the sheets and show the plan; install nothing"),
) -> None:
    """Build a local copy of prod from a manifest, with Casals, at prod's pins."""
    local_mod.refuse_target(to)
    local_mod.refuse_casals_home(casals_home)
    manifest = json.loads(manifest_path.read_text())
    plans = local_mod.plan_copy(manifest, only or None)
    net = local_mod.LocalNetwork(home=casals_home, port=port, casals=casals)
    if not dry_run:
        local_mod.fetch_all(plans, workdir, _parse_checkouts(checkouts), _gh_download, module_sha256)
    paths = local_mod.write_sheets(plans, workdir)
    for plan in plans:
        console.print(f"[bold]{plan.name}[/bold]: {workdir / plan.name / 'casals.json'}")
        for note in plan.notes:
            console.print(f"  note: {note}")
    if dry_run:
        return
    for plan, path in zip(plans, paths):
        console.print(f"casals -e local up {path} --local --yes")
        # A copy on a local replica: nothing to confirm. From Casals 0.8.1-rc6 on, `up` asks before it builds and,
        # without a terminal, stops unless --yes is given; the CLIs before took --yes and did nothing with it.
        if net.casals_run(path, "up", "--local", "--yes").returncode != 0:
            raise typer.Exit(1)
    _compare_and_report(manifest, plans, workdir, net, strict=False)


@prodcopy_app.command("compare")
def compare_cmd(
    manifest_path: Path = typer.Argument(...),
    to: str = typer.Option(..., "--to", help="Only `local`"),
    workdir: Path = typer.Option(Path("prodcopy"), "--workdir"),
    only: List[str] = typer.Option([], "--only"),
    casals: str = typer.Option("casals", "--casals"),
    casals_home: Path = typer.Option(local_mod.DEFAULT_HOME, "--casals-home"),
    port: int = typer.Option(local_mod.DEFAULT_PORT, "--port"),
    strict: bool = typer.Option(False, "--strict", help="Also fail on canisters no published artifact reproduces"),
    out: Optional[Path] = typer.Option(None, "--out", help="Also write the rows as JSON"),
) -> None:
    """Does the copy run prod's modules under prod's controllers? Exits 1 if not."""
    local_mod.refuse_target(to)
    local_mod.refuse_casals_home(casals_home)
    manifest = json.loads(manifest_path.read_text())
    plans = local_mod.plan_copy(manifest, only or None)
    net = local_mod.LocalNetwork(home=casals_home, port=port, casals=casals)
    _compare_and_report(manifest, plans, workdir, net, strict=strict, out=out)


def _compare_and_report(manifest, plans, workdir, net, *, strict: bool, out: Optional[Path] = None) -> None:
    state = local_mod.read_copy(net, plans, workdir, lambda cid: _local_status(net, cid))
    leaked = local_mod.prod_ids(manifest) & {c["canister_id"] for s in state.values() for c in s["canisters"].values()}
    if leaked:
        raise RuntimeError(f"the copy reports prod canister ids: {sorted(leaked)}")
    built = {p.name for p in plans}
    rows = [r for r in local_mod.compare(manifest, state) if r["orchestra"] in built]
    table = Table("orchestra", "canister", "prod", "copy", "result", "controllers")
    for r in rows:
        table.add_row(r["orchestra"], r["canister"], (r["prod"] or "-")[:12], (r["copy"] or "-")[:12],
                      r["result"], r.get("controllers", "-"))
    console.print(table)
    if out:
        out.write_text(json.dumps(rows, indent=2) + "\n")
    if local_mod.comparison_failed(rows, strict=strict):
        console.print("[red]the copy does not run what prod runs[/red]")
        raise typer.Exit(1)
    console.print("[green]the copy runs prod's modules[/green]")


def _parse_checkouts(values: List[str]) -> dict[str, Path]:
    pairs = {}
    for value in values:
        name, sep, directory = value.partition("=")
        if not sep:
            raise typer.BadParameter(f"--checkout {value!r}: expected NAME=DIR")
        pairs[name] = Path(directory).expanduser().resolve()
    return pairs


def _gh_download(repo: str, tag: str, asset: str, target: Path) -> None:
    """Through gh, so a private repository's release downloads too."""
    subprocess.run(["gh", "release", "download", tag, "-R", repo, "-p", asset, "-O", str(target)],
                   check=True, capture_output=True, timeout=300)


def module_sha256(path: Path) -> str:
    data = path.read_bytes()
    return hashlib.sha256(gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data).hexdigest()


def _local_status(net: local_mod.LocalNetwork, canister_id: str) -> dict:
    proc = subprocess.run(["icp", "canister", "status", canister_id, "--public", "--json",
                           "-n", net.url, "-k", "fetch", "--identity", "anonymous"], capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"icp canister status {canister_id}: {proc.stderr.strip()[-300:]}")
    return json.loads(proc.stdout)
