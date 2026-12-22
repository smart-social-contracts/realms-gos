"""Marketplace CLI commands.

The marketplace canisters are deployed by Casals (``casals.json``), not by
this CLI. What is left here:

  realms marketplace call <method> [args] --canister-id ID
                                               — forward to icp canister call

``realms marketplace publish`` and ``realms marketplace transfer`` live in
``marketplace_publish.py`` and ``marketplace_transfer.py``.
"""

from __future__ import annotations

import subprocess
import sys
from typing import Optional

import typer

from ..utils import console
from .extension import _icp_call_raw, _parse_candid_string


def marketplace_call_command(
    method: str,
    args: str,
    network: str,
    canister_id: Optional[str],
    output: str,
    verbose: bool,
) -> None:
    """Forward to ``icp canister call`` on the marketplace_backend canister ``canister_id``."""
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

    try:
        result = _icp_call_raw(cid, method, args, network, None, timeout=120)
    except subprocess.TimeoutExpired:
        sys.stderr.write("Error: Call timed out\n")
        raise typer.Exit(1)
    if result.returncode == 0:
        # json: the text of a one-text reply, which is JSON for the marketplace's methods.
        print(_parse_candid_string(result.stdout) if output == "json" else result.stdout.strip())
    else:
        if result.stderr:
            sys.stderr.write(f"Error: {result.stderr}\n")
        raise typer.Exit(1)
