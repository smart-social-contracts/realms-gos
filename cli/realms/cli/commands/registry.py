"""Registry commands for managing realm registrations."""

import json
import os
import subprocess
import time
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from ..utils import console, get_registry_canister_id


def _run_dfx_command(
    method: str,
    args: list = None,
    network: str = "local",
    canister_id: str = "realm_registry_backend",
) -> dict:
    """Run a dfx canister call command and return the result"""
    cmd = ["dfx", "canister", "call", "--network", network, canister_id, method]

    if args:
        cmd.extend(args)

    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, check=True, timeout=30
        )

        # Parse the Candid output
        output = result.stdout.strip()
        if output.startswith("(") and output.endswith(")"):
            # Remove outer parentheses
            output = output[1:-1]

        return {"success": True, "data": output}

    except subprocess.CalledProcessError as e:
        return {"success": False, "error": f"Command failed: {e.stderr.strip()}"}
    except subprocess.TimeoutExpired:
        return {"success": False, "error": "Command timed out"}
    except Exception as e:
        return {"success": False, "error": f"Unexpected error: {str(e)}"}


def registry_list_command(
    network: str = "local", canister_id: Optional[str] = None
) -> None:
    """List all realms in the registry"""
    console.print("[bold blue]📋 Listing Registered Realms[/bold blue]\n")

    effective_registry = canister_id or get_registry_canister_id(network)
    result = _run_dfx_command(
        "list_realms", None, network, effective_registry
    )

    if not result["success"]:
        console.print(f"[red]❌ Error: {result['error']}[/red]")
        raise typer.Exit(1)

    data = result["data"]

    if data == "vec {}":
        console.print("[yellow]📋 No realms registered yet.[/yellow]")
        return

    # For now, display raw data - in production you'd parse Candid properly
    console.print("[bold]Raw Registry Data:[/bold]")
    console.print(data)

    # Also get the count
    count_result = _run_dfx_command(
        "realm_count", None, network, effective_registry
    )

    if count_result["success"]:
        try:
            count_str = count_result["data"].strip()
            if count_str.endswith("_nat64"):
                count_str = count_str[:-6]
            count = int(count_str)
            console.print(f"\n[dim]Total realms: {count}[/dim]")
        except ValueError:
            pass


def _is_canister_id(value: str) -> bool:
    """Check if a string looks like a canister ID (e.g., xxxxx-xxxxx-xxxxx-xxxxx-cai)."""
    import re
    # Canister IDs are typically 27 chars with dashes, ending in -cai
    return bool(re.match(r'^[a-z0-9]{5}-[a-z0-9]{5}-[a-z0-9]{5}-[a-z0-9]{5}-[a-z0-9]{3}$', value))


def registry_get_command(
    realm_id: str, network: str = "local", canister_id: Optional[str] = None
) -> None:
    """Get a specific realm by ID or name"""
    console.print("[bold blue]🔍 Getting Realm Details[/bold blue]\n")

    effective_registry = canister_id or get_registry_canister_id(network)
    
    # If it doesn't look like a canister ID, try searching by name first
    lookup_id = realm_id
    if not _is_canister_id(realm_id):
        # Search for the realm by name
        search_args = [f'("{realm_id}")']
        search_result = _run_dfx_command(
            "search_realms", search_args, network, effective_registry
        )
        
        if search_result["success"] and "vec {" in search_result["data"]:
            # Parse the search results to find a matching realm
            import re
            # Look for id = "..." in the results
            id_matches = re.findall(r'id = "([^"]+)"', search_result["data"])
            name_matches = re.findall(r'name = "([^"]+)"', search_result["data"])
            
            # Find exact name match (case-insensitive)
            for i, name in enumerate(name_matches):
                if name.lower() == realm_id.lower() and i < len(id_matches):
                    lookup_id = id_matches[i]
                    console.print(f"[dim]Resolved '{realm_id}' → {lookup_id}[/dim]\n")
                    break
    
    args = [f'("{lookup_id}")']
    result = _run_dfx_command(
        "get_realm", args, network, effective_registry
    )

    if not result["success"]:
        console.print(f"[red]❌ Error: {result['error']}[/red]")
        raise typer.Exit(1)

    data = result["data"]
    if "Ok" in data:
        console.print(f"[green]🔍 Realm '{realm_id}':[/green]")
        console.print(data)
    elif "Err" in data:
        error_msg = data.split('"')[1] if '"' in data else data
        console.print(f"[red]❌ Error: {error_msg}[/red]")
        raise typer.Exit(1)
    else:
        console.print(f"[yellow]❓ Unexpected response: {data}[/yellow]")


def registry_remove_command(
    realm_id: str, network: str = "local", canister_id: Optional[str] = None
) -> None:
    """Remove a realm from the registry"""
    console.print("[bold blue]🗑️  Removing Realm from Registry[/bold blue]\n")

    # Confirm deletion
    if not typer.confirm(f"Are you sure you want to remove realm '{realm_id}'?"):
        console.print("[yellow]Operation cancelled[/yellow]")
        return

    effective_registry = canister_id or get_registry_canister_id(network)
    args = [f'("{realm_id}")']
    result = _run_dfx_command(
        "remove_realm", args, network, effective_registry
    )

    if not result["success"]:
        console.print(f"[red]❌ Error: {result['error']}[/red]")
        raise typer.Exit(1)

    data = result["data"]
    if "Ok" in data:
        console.print(f"[green]✅ Realm '{realm_id}' removed successfully[/green]")
    elif "Err" in data:
        error_msg = data.split('"')[1] if '"' in data else data
        console.print(f"[red]❌ Error: {error_msg}[/red]")
        raise typer.Exit(1)
    else:
        console.print(f"[yellow]❓ Unexpected response: {data}[/yellow]")


def registry_search_command(
    query: str, network: str = "local", canister_id: Optional[str] = None
) -> None:
    """Search realms by name or ID"""
    console.print("[bold blue]🔍 Searching Realms[/bold blue]\n")
    console.print(f"Query: [cyan]{query}[/cyan]\n")

    effective_registry = canister_id or get_registry_canister_id(network)
    args = [f'("{query}")']
    result = _run_dfx_command(
        "search_realms", args, network, effective_registry
    )

    if not result["success"]:
        console.print(f"[red]❌ Error: {result['error']}[/red]")
        raise typer.Exit(1)

    console.print(f"[bold]Search results for '{query}':[/bold]")
    console.print(result["data"])


def registry_count_command(
    network: str = "local", canister_id: Optional[str] = None
) -> None:
    """Get the total number of realms"""
    console.print("[bold blue]📊 Realm Count[/bold blue]\n")

    effective_registry = canister_id or get_registry_canister_id(network)
    result = _run_dfx_command(
        "realm_count", None, network, effective_registry
    )

    if not result["success"]:
        console.print(f"[red]❌ Error: {result['error']}[/red]")
        raise typer.Exit(1)

    try:
        count_str = result["data"].strip()
        if count_str.endswith("_nat64"):
            count_str = count_str[:-6]
        count = int(count_str)
        console.print(f"[green]📊 Total realms: {count}[/green]")
    except ValueError:
        console.print(f"[red]❌ Error parsing count: {result['data']}[/red]")
        raise typer.Exit(1)


def registry_status_command(
    network: str = "local", canister_id: Optional[str] = None
) -> None:
    """Get the status of the registry backend canister"""
    console.print("[bold blue]📊 Registry Status[/bold blue]\n")

    effective_registry = canister_id or get_registry_canister_id(network)
    console.print(f"[dim]Registry: {effective_registry}[/dim]")
    console.print(f"[dim]Network: {network}[/dim]\n")

    result = _run_dfx_command(
        "status", None, network, effective_registry
    )

    if not result["success"]:
        console.print(f"[red]❌ Error: {result['error']}[/red]")
        raise typer.Exit(1)

    data = result["data"]

    if "Ok" in data:
        # Parse the status record
        import re
        
        # Extract fields from Candid record format
        version_match = re.search(r'version\s*=\s*"([^"]*)"', data)
        commit_match = re.search(r'commit\s*=\s*"([^"]*)"', data)
        commit_datetime_match = re.search(r'commit_datetime\s*=\s*"([^"]*)"', data)
        status_match = re.search(r'status\s*=\s*"([^"]*)"', data)
        realms_count_match = re.search(r'realms_count\s*=\s*(\d+)', data)

        version = version_match.group(1) if version_match else "unknown"
        commit = commit_match.group(1) if commit_match else "unknown"
        commit_datetime = commit_datetime_match.group(1) if commit_datetime_match else "unknown"
        status = status_match.group(1) if status_match else "unknown"
        realms_count = realms_count_match.group(1) if realms_count_match else "0"

        # Display status table
        table = Table(title="Registry Backend Status", show_header=False, box=None)
        table.add_column("Field", style="cyan")
        table.add_column("Value", style="white")

        table.add_row("Status", f"[green]{status}[/green]" if status == "ok" else f"[red]{status}[/red]")
        table.add_row("Version", version)
        table.add_row("Commit", commit[:12] if len(commit) > 12 else commit)
        table.add_row("Commit DateTime", commit_datetime)
        table.add_row("Realms Count", realms_count)

        console.print(table)
    elif "Err" in data:
        error_msg = data.split('"')[1] if '"' in data else data
        console.print(f"[red]❌ Error: {error_msg}[/red]")
        raise typer.Exit(1)
    else:
        console.print(f"[yellow]❓ Unexpected response: {data}[/yellow]")


# ============== Billing Commands ==============

def billing_balance_command(
    principal_id: str,
    network: str = "local",
    canister_id: Optional[str] = None,
) -> None:
    """Get a user's credit balance"""
    console.print("[bold blue]💰 User Balance[/bold blue]\n")

    effective_registry = canister_id or get_registry_canister_id(network)
    result = _run_dfx_command(
        "get_credits", [f'("{principal_id}")'], network, effective_registry
    )

    if not result["success"]:
        console.print(f"[red]❌ Error: {result['error']}[/red]")
        raise typer.Exit(1)

    data = result["data"]

    if "Ok" in data:
        import re
        balance_match = re.search(r'balance\s*=\s*(\d+)', data)
        total_purchased_match = re.search(r'total_purchased\s*=\s*(\d+)', data)
        total_spent_match = re.search(r'total_spent\s*=\s*(\d+)', data)

        balance = balance_match.group(1) if balance_match else "0"
        total_purchased = total_purchased_match.group(1) if total_purchased_match else "0"
        total_spent = total_spent_match.group(1) if total_spent_match else "0"

        table = Table(title=f"Credits for {principal_id}", show_header=False, box=None)
        table.add_column("Field", style="cyan")
        table.add_column("Value", style="white")

        table.add_row("Balance", f"[green]{balance}[/green]")
        table.add_row("Total Purchased", total_purchased)
        table.add_row("Total Spent", total_spent)

        console.print(table)
    elif "Err" in data:
        error_msg = data.split('"')[1] if '"' in data else data
        console.print(f"[red]❌ Error: {error_msg}[/red]")
        raise typer.Exit(1)


def billing_add_credits_command(
    principal_id: str,
    amount: int,
    stripe_session_id: str = "",
    description: str = "Manual top-up",
    network: str = "local",
    canister_id: Optional[str] = None,
) -> None:
    """Add credits to a user's balance"""
    console.print("[bold blue]➕ Adding Credits[/bold blue]\n")

    effective_registry = canister_id or get_registry_canister_id(network)
    args = f'("{principal_id}", {amount} : nat64, "{stripe_session_id}", "{description}")'
    result = _run_dfx_command(
        "add_credits", [args], network, effective_registry
    )

    if not result["success"]:
        console.print(f"[red]❌ Error: {result['error']}[/red]")
        raise typer.Exit(1)

    data = result["data"]

    if "Ok" in data:
        import re
        balance_match = re.search(r'balance\s*=\s*(\d+)', data)
        balance = balance_match.group(1) if balance_match else "unknown"
        console.print(f"[green]✅ Added {amount} credits to {principal_id}[/green]")
        console.print(f"[dim]New balance: {balance}[/dim]")
    elif "Err" in data:
        error_msg = data.split('"')[1] if '"' in data else data
        console.print(f"[red]❌ Error: {error_msg}[/red]")
        raise typer.Exit(1)


def billing_deduct_credits_command(
    principal_id: str,
    amount: int,
    description: str = "Manual deduction",
    network: str = "local",
    canister_id: Optional[str] = None,
) -> None:
    """Deduct credits from a user's balance"""
    console.print("[bold blue]➖ Deducting Credits[/bold blue]\n")

    effective_registry = canister_id or get_registry_canister_id(network)
    args = f'("{principal_id}", {amount} : nat64, "{description}")'
    result = _run_dfx_command(
        "deduct_credits", [args], network, effective_registry
    )

    if not result["success"]:
        console.print(f"[red]❌ Error: {result['error']}[/red]")
        raise typer.Exit(1)

    data = result["data"]

    if "Ok" in data:
        import re
        balance_match = re.search(r'balance\s*=\s*(\d+)', data)
        balance = balance_match.group(1) if balance_match else "unknown"
        console.print(f"[green]✅ Deducted {amount} credits from {principal_id}[/green]")
        console.print(f"[dim]New balance: {balance}[/dim]")
    elif "Err" in data:
        error_msg = data.split('"')[1] if '"' in data else data
        console.print(f"[red]❌ Error: {error_msg}[/red]")
        raise typer.Exit(1)


def billing_status_command(
    network: str = "local",
    canister_id: Optional[str] = None,
) -> None:
    """Get overall billing status across all users"""
    console.print("[bold blue]📊 Billing Status[/bold blue]\n")

    effective_registry = canister_id or get_registry_canister_id(network)
    console.print(f"[dim]Registry: {effective_registry}[/dim]")
    console.print(f"[dim]Network: {network}[/dim]\n")

    result = _run_dfx_command(
        "billing_status", None, network, effective_registry
    )

    if not result["success"]:
        console.print(f"[red]❌ Error: {result['error']}[/red]")
        raise typer.Exit(1)

    data = result["data"]

    if "Ok" in data:
        import re
        users_count_match = re.search(r'users_count\s*=\s*(\d+)', data)
        total_balance_match = re.search(r'total_balance\s*=\s*(\d+)', data)
        total_purchased_match = re.search(r'total_purchased\s*=\s*(\d+)', data)
        total_spent_match = re.search(r'total_spent\s*=\s*(\d+)', data)

        users_count = users_count_match.group(1) if users_count_match else "0"
        total_balance = total_balance_match.group(1) if total_balance_match else "0"
        total_purchased = total_purchased_match.group(1) if total_purchased_match else "0"
        total_spent = total_spent_match.group(1) if total_spent_match else "0"

        table = Table(title="Overall Billing Status", show_header=False, box=None)
        table.add_column("Field", style="cyan")
        table.add_column("Value", style="white")

        table.add_row("Users with Credits", users_count)
        table.add_row("Total Balance", f"[green]{total_balance}[/green]")
        table.add_row("Total Purchased", total_purchased)
        table.add_row("Total Spent", total_spent)

        console.print(table)
    elif "Err" in data:
        error_msg = data.split('"')[1] if '"' in data else data
        console.print(f"[red]❌ Error: {error_msg}[/red]")
        raise typer.Exit(1)
    else:
        console.print(f"[yellow]❓ Unexpected response: {data}[/yellow]")


# ============== HTTP API Helper ==============

def _call_http_api(
    url: str,
    method: str = "GET",
    data: dict = None,
    timeout: int = 30,
) -> dict:
    """Make an HTTP API call and return the JSON response."""
    import urllib.request
    import urllib.error

    try:
        if data is not None:
            body = json.dumps(data).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=body,
                headers={"Content-Type": "application/json"},
                method=method,
            )
        else:
            req = urllib.request.Request(url, method=method)

        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return {"success": True, "data": json.loads(resp.read().decode())}

    except urllib.error.HTTPError as e:
        try:
            error_body = json.loads(e.read().decode())
        except Exception:
            error_body = {"detail": str(e)}
        return {"success": False, "error": error_body.get("detail", str(e)), "status": e.code}
    except urllib.error.URLError as e:
        return {"success": False, "error": f"Connection failed: {e.reason}"}
    except Exception as e:
        return {"success": False, "error": str(e)}


# ============== Voucher Redemption Commands ==============

def billing_redeem_voucher_command(
    principal_id: str,
    code: str,
    billing_url: str = "https://billing.realmsgos.dev",
) -> None:
    """Redeem a voucher code and add credits to a user's balance."""
    console.print("[bold blue]🎟️  Redeeming Voucher[/bold blue]\n")
    console.print(f"[dim]Principal: {principal_id}[/dim]")
    console.print(f"[dim]Code: {code}[/dim]")
    console.print(f"[dim]Billing service: {billing_url}[/dim]\n")

    result = _call_http_api(
        f"{billing_url}/voucher/redeem",
        method="POST",
        data={"principal_id": principal_id, "code": code},
    )

    if not result["success"]:
        console.print(f"[red]❌ Error: {result['error']}[/red]")
        raise typer.Exit(1)

    resp = result["data"]
    if resp.get("success"):
        credits = resp.get("data", {}).get("credits", 0)
        console.print(f"[green]✅ {resp.get('message', 'Voucher redeemed')}[/green]")
        if credits:
            console.print(f"[dim]Credits added: {credits}[/dim]")
    else:
        console.print(f"[red]❌ {resp.get('message', 'Redemption failed')}[/red]")
        raise typer.Exit(1)


# ============== Queue-based realm deployment (registry + installer) ==============

# The queue canisters (realm-registry + realm-installer) are named by the caller:
# `casals export` lists them per environment. No per-network table lives here.


def _dfx_canister_call_text(
    canister_id: str,
    method: str,
    candid_arg: str,
    network: str,
    *,
    timeout: int = 120,
) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["DFX_WARNING"] = "-mainnet_plaintext_identity"
    env["NO_COLOR"] = "1"
    env.setdefault("TERM", "dumb")
    return subprocess.run(
        [
            "dfx",
            "canister",
            "call",
            canister_id,
            method,
            candid_arg,
            "--network",
            network,
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
    )


def _parse_dfx_text_json(stdout: str) -> dict:
    json_str = (stdout or "").strip()
    if json_str.startswith("("):
        json_str = json_str.strip("()").strip()
    if json_str.startswith('"') and json_str.endswith('"'):
        json_str = json_str[1:-1]
        json_str = json_str.replace('\\"', '"').replace("\\n", "\n")
    return json.loads(json_str)


def realm_deploy_realm_command(
    realm_name: str,
    network: str = "staging",
    registry_canister: Optional[str] = None,
) -> None:
    """Enqueue realm deployment via realm_registry_backend.request_deployment (dfx caller = payer)."""
    registry_id = (registry_canister or "").strip()
    if not registry_id:
        console.print(
            "[red]❌ --registry-canister is required: the realm-registry id of the "
            f"environment on '{network}' (see `casals export`).[/red]"
        )
        raise typer.Exit(1)

    manifest = {
        "realm": {
            "name": realm_name,
            "display_name": realm_name,
            "manifesto": f"Realm created from CLI: {realm_name}",
            "welcome_message": f"Welcome to {realm_name}!",
            "codex": {"package": "syntropia", "version": "latest"},
            "extensions": ["all"],
        },
        "network": network,
    }
    manifest_json = json.dumps(manifest)
    candid_arg = f'("{manifest_json}")'

    console.print("[bold blue]🚀 Queue realm deployment[/bold blue]\n")
    console.print(f"[dim]Registry:[/dim] {registry_id}")
    console.print(f"[dim]Network:[/dim] {network}")
    console.print(f"[dim]Realm:[/dim] {realm_name}\n")

    proc = _dfx_canister_call_text(registry_id, "request_deployment", candid_arg, network)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        console.print(f"[red]❌ dfx failed:[/red] {err}")
        raise typer.Exit(1)

    try:
        result = _parse_dfx_text_json(proc.stdout)
    except Exception as e:
        console.print(f"[red]❌ Could not parse response:[/red] {e}\n{proc.stdout}")
        raise typer.Exit(1)

    if not result.get("success"):
        console.print(f"[red]❌ {result.get('error', 'request_deployment failed')}[/red]")
        raise typer.Exit(1)

    job_id = result.get("job_id", "?")
    console.print(f"[green]✅ Queued job:[/green] {job_id}")
    console.print(
        f"\n[yellow]Poll:[/yellow] realms registry realm deploy-status "
        f"--job-id {job_id} --network {network}"
    )


def realm_deploy_status_command(
    job_id: str,
    network: str = "staging",
    installer_canister: Optional[str] = None,
    wait: bool = False,
    poll_interval: int = 10,
    max_wait: int = 900,
) -> None:
    """Poll realm_installer.get_deployment_job_status for a queue job_id."""
    installer_id = (installer_canister or "").strip()
    if not installer_id:
        console.print(
            "[red]❌ --installer-canister is required: the realm-installer id of the "
            f"environment on '{network}' (see `casals export`).[/red]"
        )
        raise typer.Exit(1)

    console.print("[bold blue]📋 Deployment job status[/bold blue]\n")

    start_time = time.time()

    def _print_job_table(info: dict, status: str) -> None:
        fe = info.get("frontend_canister_id") or ""
        realm_url = f"https://{fe}.icp0.io" if fe else ""

        table = Table(title=f"Job {job_id[:16]}…", show_header=False, box=None)
        table.add_column("Field", style="cyan")
        table.add_column("Value", style="white")

        status_style = {
            "completed": "[green]completed[/green]",
            "failed": "[red]failed[/red]",
            "failed_verification": "[red]failed_verification[/red]",
            "cancelled": "[dim]cancelled[/dim]",
            "deploying": "[yellow]deploying[/yellow]",
            "verifying": "[yellow]verifying[/yellow]",
            "extensions": "[yellow]extensions[/yellow]",
            "registering": "[yellow]registering[/yellow]",
            "pending": "[dim]pending[/dim]",
        }.get(status, status)

        table.add_row("Status", status_style)
        table.add_row("Realm name", info.get("realm_name") or "—")
        if realm_url:
            table.add_row("Realm URL", f"[green]{realm_url}[/green]")
        if info.get("error"):
            table.add_row("Error", f"[red]{info['error']}[/red]")

        console.print(table)

    while True:
        proc = _dfx_canister_call_text(
            installer_id,
            "get_deployment_job_status",
            f'("{job_id}")',
            network,
            timeout=60,
        )
        if proc.returncode != 0:
            console.print(f"[red]❌ dfx failed:[/red] {(proc.stderr or proc.stdout).strip()}")
            raise typer.Exit(1)

        try:
            info = _parse_dfx_text_json(proc.stdout)
        except Exception as e:
            console.print(f"[red]❌ Bad response:[/red] {e}\n{proc.stdout}")
            raise typer.Exit(1)

        if not info.get("success"):
            console.print(f"[red]❌ {info.get('error', 'unknown')}[/red]")
            raise typer.Exit(1)

        status = info.get("status", "unknown")

        if not wait:
            _print_job_table(info, status)
            break

        if status in ("completed", "failed", "failed_verification", "cancelled"):
            _print_job_table(info, status)
            break

        elapsed = int(time.time() - start_time)
        if elapsed >= max_wait:
            console.print(f"[red]❌ Timed out after {max_wait}s[/red]")
            raise typer.Exit(1)

        console.print(
            f"[dim]  Status: {status} ({elapsed}s / poll {poll_interval}s)…[/dim]"
        )
        time.sleep(poll_interval)
