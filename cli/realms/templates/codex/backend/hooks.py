"""__CODEX_NAME__: a codex scaffolded by `realms new codex` (codex_api_version 2).

The realm calls the functions marked @hook that manifest.json lists under `hooks`, and gives them its policy, the
manifest's blocks (onboarding, lifecycle, fees, governance, membership), as `realm.setting(...)`. A hook reads and
asks for changes as effects; the realm applies them once the hook returns, and only through the operations
manifest.json lists under `capabilities`.

The other hooks (on_stage_change, assign_quarter) and the SDK's helpers: docs/codices/README.md and docs/codices/sdk.md
in realms-gos. The agora, dominion and syntropia codices are complete examples.
"""

from ggg_sdk import hook, realm


@hook
def init(args):
    """After the codex is installed, and again on each reinstall: the registration policy, and the realm's name if it
    has none. Asks only for what differs, so a reinstall changes nothing."""
    wanted = {"open_registration": realm.setting("onboarding.registration.open_registration", True)}
    if not realm.info.get("name"):
        wanted["name"] = realm.setting("name", "")
    if any(realm.info.get(k) != v for k, v in wanted.items()):
        realm.configure(**wanted)
    return {"codex": realm.setting("id", "")}


@hook
def on_user_register(args):
    """A welcome notice for each new member."""
    name = realm.info.get("name") or realm.setting("name", "")
    realm.notify(args["user"], "Welcome to " + name, "Welcome to **%s**!" % name, "welcome",
                 "/extensions/member_dashboard")
    return {"welcomed": args["user"]}
