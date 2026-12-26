"""What a codex keeps and how the realm stands (``codex_facts``): the memory goes to the codex alone. A member, a delegate,
an extension's backend and a controller read the voting rules, the stages and whether the realm is a capital, never the
memory. A chapter of the realm's own layer reads the memory only where it could write it itself: it lists
``codex_remember`` and is no department's word alone (core.legislation.writes_memory), as ``codex_remember`` asks."""

import world
from ggg import CodexMemory, Extension, InstallJob, Realm, UserProfile
from kit import call, ok
from test_delegation_affairs import lend
from test_installs import active_id, change_list, fire_due, install, realm, run_job  # noqa: F401  realm: a fixture

FACTS = ("voting", "stages", "capital")
KEEPER = '''
from realms.legislation import above

class Keeper(above("keeper")):
    acts = ["codex_facts", "codex_remember"]

    def on_codex_activate(self, event):
        self.ggg.codex_remember(part="keeper", memory={"seen": 1})
'''
CONSTITUTION = '''
from realms.legislation import above

class Constitution(above("constitution")):
    update_rules = {"reader": "by_justice", "*": "by_everyone"}

    def by_justice(self, change):
        return change.whole_realm or change.department == "Justice"

    def by_everyone(self, change):
        return change.whole_realm
'''
READER = '''
from realms.legislation import above

class Reader(above("reader")):
    acts = [%s]

    def on_codex_activate(self, event):
        raise ValueError("memory: " + ("none" if self.realm_read("codex_facts").memory is None else "seen"))
'''


def text(source):
    return source.encode()


def kept():
    """The memory the codex holds, read from its row."""
    return {row.id: row.memory for row in CodexMemory.instances()}


def failures():
    return str(ok("codex_status", "alice").get("failures"))


def test_no_caller_but_the_codex_reads_its_memory(realm):  # noqa: F811
    install(change_list({"arcadia/keeper": text(KEEPER)}))
    fire_due()
    assert any("keeper" in (memory or {}) for memory in kept().values())
    for who in ("alice", "ctl"):  # a member, a controller
        facts = ok("codex_facts", who)
        assert "memory" not in facts and all(key in facts for key in FACTS)
    lend("alice", "see")  # a delegate, under a grant of what alice sees: refused, or answered without the memory
    facts = call("codex_facts", "claude-conn", on_behalf_of="alice")
    assert not facts["ok"] or "memory" not in facts
    world.person("tina", "admin")  # an extension's backend
    Extension(id="reads", version="1.0.0", source="def facts():\n    return rpc('codex_facts')\n", manifest={},
              operations=["codex_facts"], access={"profiles": ["admin"], "departments": []})
    facts = ok("extension_call", "tina", extension="reads", function="facts", args={})["result"]
    assert "memory" not in facts and all(key in facts for key in FACTS)


def test_a_chapter_that_a_department_alone_changed_reads_no_memory(realm):  # noqa: F811
    install(change_list({"arcadia/keeper": text(KEEPER), "arcadia/constitution": text(CONSTITUTION),
                         "arcadia/reader": text(READER % '"codex_facts", "codex_remember"')}))
    fire_due()
    assert "memory: seen" in failures()  # the whole realm's chapter reads it
    Realm["1"].status = "alpha"
    judge = UserProfile["justice.judge"]
    judge.allowed_to = [*judge.allowed_to, "codex.install", "realm.data_view"]
    out = ok("codex_install", "elena", department="Justice",
             **change_list({"arcadia/reader": text(READER % '"codex_facts"')}, replaces=active_id()))
    run_job()
    assert InstallJob[out["job"]].error == ""
    fire_due()
    assert "memory: none" in failures()  # Justice's word alone, which cannot write it, does not read it
