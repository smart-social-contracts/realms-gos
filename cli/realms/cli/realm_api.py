"""A realm's operations, called by name: ``read`` for queries, ``run`` for changes.

    call_op(canister, "proposal_vote", {"proposal": "P-7", "choice": "yes"}, network="staging", identity="dev-identity")
    call_op(canister, "me", read=True)

Replies are the realm's JSON: ``{"ok": true, ...}`` or ``{"ok": false, "error": ...}``.
``read_ops(canister)`` lists every operation (``ops_list``) with its permission, flags and description.
``outcome(reply, call)`` says what became of a call the realm may have filed as a proposal instead of running it.
"""

import json
import time
from typing import Callable, Optional, Tuple

from .commands.extension import _dfx_call


def quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def op_arg(name: str, args: Optional[dict] = None) -> str:
    """The candid argument of ``read``/``run``: the operation's name and its JSON arguments."""
    return f"({quote(name)}, {quote(json.dumps(args or {}))})"


def call_op(canister: str, name: str, args: Optional[dict] = None, network: str = "local",
            identity: Optional[str] = None, read: bool = False, timeout: int = 120) -> dict:
    """Run operation ``name`` on the realm ``canister`` and return its decoded reply."""
    out = _dfx_call(canister, "read" if read else "run", op_arg(name, args), network, identity,
                    is_query=read, timeout=timeout)
    return json.loads(out)


def read_ops(canister: str, network: str = "local", identity: Optional[str] = None) -> dict:
    """Every operation of the realm by name: ``{name: {perm, read, delegable, governed, signing, public, doc}}``."""
    reply = call_op(canister, "ops_list", network=network, identity=identity, read=True)
    return {o["name"]: o for o in reply.get("operations", [])}


def call_any(canister: str, name: str, args: Optional[dict] = None, network: str = "local",
             identity: Optional[str] = None, timeout: int = 120) -> dict:
    """Like ``call_op``, choosing ``read`` or ``run`` from the realm's own ``ops_list``."""
    spec = read_ops(canister, network, identity).get(name)
    if spec is None:
        return {"ok": False, "error": f"unknown operation '{name}'"}
    return call_op(canister, name, args, network, identity, read=spec["read"], timeout=timeout)


def outcome(reply: dict, call: Optional[Callable[..., dict]] = None, vote: bool = False) -> Tuple[bool, str]:
    """What the realm did with a call it accepted (``reply`` is ok): ``(True, "done")`` when it ran, or ``(False,
    "proposed, number P-7")`` when it filed it as a proposal (``requires_vote``), as it does after the launch with
    what a department or the whole realm decides by vote.

    With ``vote``, for a caller who is a member that may vote on it, such as the founder of a realm on this machine,
    ``call(op, args, read=False)`` (needed only then) casts that yes, and the text says what followed: carried out
    (the yes decided it, as in a realm of one member), still open until its deadline, or how it ended. The first value
    is whether the call's action has run."""
    proposal = reply.get("proposal") if reply.get("requires_vote") else None
    if not proposal:
        return True, "done"
    said = f"proposed, number {proposal}"
    if not vote:
        return False, said
    cast = call("proposal_vote", {"proposal": proposal, "choice": "yes"})
    if not cast.get("ok"):
        return False, f"{said}; voting yes was refused: {cast.get('error')}"
    row = (call("proposal_get", {"proposal": proposal}, read=True).get("proposal") or {})
    status = row.get("status")
    if status == "executed":
        return True, f"{said}, voted yes: carried out"
    if status == "voting":
        until = time.strftime("%H:%M:%S", time.localtime(row["deadline"])) if row.get("deadline") else "it is decided"
        return False, f"{said}, voted yes: open until {until}, it needs more votes"
    if status in ("accepted", "execution_scheduled"):
        return False, f"{said}, voted yes: accepted, it runs at its effective time"
    error = (row.get("result") or {}).get("error")
    return False, f"{said}, voted yes: it ended {status}" + (f" ({error})" if error else "")
