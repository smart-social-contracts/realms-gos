"""``realm_installer`` helpers.

The on-chain end-to-end ``deploy_realm`` / ``get_deploy_status`` / ``list_deploys``
API has been removed.  Full realm deploys go through
``realm_registry`` → ``enqueue_deployment`` and the deploy worker.
Use ``realms registry realm deploy-realm`` / ``deploy-status`` for the queue, or
``realms wasm install`` for WASM-only from the file registry.
"""

import subprocess
from typing import Optional

import typer
from rich.console import Console

console = Console()


def installer_health_command(
    installer: str,
    network: str = "ic",
    identity: Optional[str] = None,
) -> None:
    """Call ``realm_installer.health`` (liveness + limits)."""
    from ..candid_text import parse_reply
    from .extension import _icp_call_cmd

    cmd = _icp_call_cmd(installer, "health", network, identity, is_query=True) + ["()"]
    try:
        cp = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        raise typer.Exit(1) from e
    if cp.returncode != 0:
        console.print(
            f"[red]icp canister call failed: {cp.stderr or cp.stdout}[/red]"
        )
        raise typer.Exit(cp.returncode)
    try:
        data = parse_reply(cp.stdout or "")
    except ValueError:
        console.print(f"[red]Unreadable response: {cp.stdout[:300]}[/red]")
        raise typer.Exit(1) from None
    console.print(data)
    # Without the installer's interface icp names fields by hash; `ok` is HealthView's only bool.
    healthy = isinstance(data, dict) and (data.get("ok") is True or True in data.values())
    if healthy:
        console.print(f"[green]OK[/green] {installer} on {network}")
