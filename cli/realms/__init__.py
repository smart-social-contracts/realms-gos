"""
Realms GOS - Governance Operating System SDK and CLI

Usage:
    # SDK (for workstation-side Python scripts/agents)
    from realms import realm, registry

    await realm.call("realm_join", {"code": "X7K-29Q"}, realm="Dominion", network="staging")
    invoices = await realm.db.get("Invoice", folder="...")

    # CLI
    $ realms local start
    $ realms realm call Dominion status --network staging
"""

from . import realm as realm
from . import registry as registry

__version__ = "0.8.3-rc10"
__all__ = ["realm", "registry", "__version__"]
