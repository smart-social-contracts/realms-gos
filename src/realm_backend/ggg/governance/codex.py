from ic_python_db import Integer, String

from core.db import Json, Row


class Codex(Row):
    __alias__ = "id"
    __version__ = 2  # 2: voting_rule
    id = String()
    version = String(default="")
    checksum = String(default="")
    status = String(default="active", indexed=True)  # pending | active | inactive | reverted
    manifest = Json({})
    capabilities = Json([])
    source = String(default="")
    # The digest of the package installed from the file registry, its manifest and hooks as fetched
    # (api.extensions.package_digest); "" for code sent with the call, or installed before the realm kept it.
    digest = String(default="")
    installed_at = Integer(default=0)
    previous = String(default="")
    # The realm's rule over the votes cast and its voting window as they were when this codex became active: what decides
    # a vote to revert to it (docs/codices/layered-codex.md §10.1). {} for a codex that became active before the realm
    # recorded them.
    voting_rule = Json({})
    schedules = Json({})  # {function: seconds} it had the realm run (codex_task_schedule): a revert to it starts them again

    @classmethod
    def migrate(cls, obj, from_version, to_version):
        obj.setdefault("voting_rule", {})  # a Json field a stored row lacks would read as the text of its default
        obj.setdefault("schedules", {})
        return obj


class CodexMemory(Row):
    """What a codex keeps for its later runs and versions (codex_remember). A row of its own, so that no codex fills the
    realm's."""

    __alias__ = "id"
    id = String()  # what the codex's versions share (api.codex.family)
    memory = Json({})
