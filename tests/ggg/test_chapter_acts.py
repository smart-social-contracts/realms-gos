"""What a chapter of the realm's own layer may list in its ``acts`` (core.legislation.refused_act): the reads a codex
makes, which it reads as the realm's views show them, and the effects a codex makes. A codex whose chapter lists any
other operation is refused when it is built, with the chapter and the operation named; what depends on a call's
arguments is asked again when it runs."""

import pytest
from api import codex
from ggg import InstallJob
from test_installs import change_list, install, realm  # noqa: F401  realm: a fixture

ACTING = '''
from realms.legislation import above

class Reader(above("reader")):
    acts = [%s]
'''


def acting(*names):
    return ACTING % ", ".join(f'"{name}"' for name in names)


def built(chapter):
    """The install job's error for a codex of ``chapter`` as the realm's own ``reader``: "" when it was built."""
    out = install(change_list({"arcadia/reader": chapter.encode()}))
    return InstallJob[out["job"]].error


@pytest.mark.parametrize("name, reason", [
    ("no_such_operation", "no operation of this realm"),
    ("codex_revert", "reserved operation"),
    ("sync_source_add", "takes the realm's vote"),
    ("codex_install", "takes the realm's vote"),
    ("zone_set", "a person's own act"),
    ("realm_join", "its own member"),
    ("codex_status", "no read a codex makes"),
    ("setup_launch", "a step of the realm's setup"),
    ("proposal_vote", "about a proposal or a vote"),
    ("extension_call", "not an operation of GGG's"),
])
def test_an_act_no_chapter_may_run_is_refused_when_the_codex_is_built(realm, name, reason):  # noqa: F811
    error = built(acting("fund_create", name))
    assert f"arcadia/reader lists {name} in its acts:" in error and reason in error, error
    assert codex.active() is None


def test_the_acts_a_codex_may_run_build(realm):  # noqa: F811
    assert built(acting("fund_create", "codex_remember", "codex_facts", "department_get", "user_list")) == ""
