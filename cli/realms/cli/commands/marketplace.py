"""Marketplace CLI commands.

The marketplace canisters are deployed by Casals (``casals.json``), not by
this CLI. What is left here:

  realms marketplace call <method> [args] --canister-id ID
                                               — forward to dfx canister call

``realms marketplace publish`` and ``realms marketplace transfer`` live in
``marketplace_publish.py`` and ``marketplace_transfer.py``.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import Optional

import typer

from ..utils import console


def marketplace_call_command(
    method: str,
    args: str,
    network: str,
    canister_id: Optional[str],
    output: str,
    verbose: bool,
) -> None:
    """Forward to ``dfx canister call`` on the marketplace_backend canister ``canister_id``."""
    if output not in ("json", "candid"):
        console.print(f"[red]❌ Invalid output format: {output}. Use 'json' or 'candid'[/red]")
        raise typer.Exit(1)

    if not canister_id:
        console.print("[red]❌ Give the marketplace_backend canister id with --canister-id[/red]")
        raise typer.Exit(1)
    cid = canister_id

    if verbose:
        console.print(f"[dim]Marketplace canister: {cid}[/dim]")
        console.print(f"[dim]Network: {network}[/dim]")
        console.print(f"[dim]Method: {method}[/dim]")
        console.print(f"[dim]Args: {args}[/dim]\n")

    cmd = ["dfx", "canister", "call", "--network", network, cid, method, args]
    if output == "json":
        cmd.extend(["--output", "json"])
    env = os.environ.copy()
    env.setdefault("DFX_WARNING", "-mainnet_plaintext_identity")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120, env=env)
    except subprocess.TimeoutExpired:
        sys.stderr.write("Error: Call timed out\n")
        raise typer.Exit(1)
    if result.returncode == 0:
        print(result.stdout.strip())
    else:
        if result.stderr:
            sys.stderr.write(f"Error: {result.stderr}\n")
        raise typer.Exit(1)
