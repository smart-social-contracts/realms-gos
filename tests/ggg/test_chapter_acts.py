"""What a chapter of the realm's own layer may list in its ``acts`` (core.legislation.refused_act): the reads a codex
makes, which it reads as the realm's views show them, and the effects a codex makes. A codex whose chapter lists any
other operation is refused when it is built, with the chapter and the operation named; what depends on a call's
arguments is asked again when it runs."""

import json

import pytest
from api import codex
from core import legislation, sandbox
from core.op import SECRET, ops
from ggg import InstallJob
from kit import ok
from test_installs import change_list, fire_due, install, realm  # noqa: F401  realm: a fixture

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


# ---- what a chapter reads


READER = '''
from realms.legislation import above

class Reader(above("reader")):
    acts = ["request_list", "codex_remember"]

    def on_codex_activate(self, event):
        rows = self.realm_read("request_list").requests
        self.ggg.codex_remember(part="reader", memory={"bodies": [r["body"] for r in rows]})
'''


def test_a_chapter_reads_a_request_as_the_views_show_it_and_never_its_body(realm):  # noqa: F811
    ok("request_file", "bob", kind="petition", subject="s", body="BOB-PRIVATE-BODY")
    assert "body" not in legislation.VIEWS["Request"]
    assert built(READER) == ""
    for _ in range(5):
        fire_due()
    assert "BOB-PRIVATE-BODY" not in json.dumps(codex.memory())
    assert "BOB-PRIVATE-BODY" not in json.dumps(ok("codex_status", "alice"))


def kept_back(op):
    """The names no reply that a chapter reads may carry: what the realm keeps from every codex (SECRET), and what the
    operation keeps secret or private."""
    spec = ops()[op]
    return set(SECRET) | set(spec["secret"] or ()) | set(spec["private"] or ())


def keys(value):
    """Every key of every record in ``value``, however deep."""
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in keys(v)}
    return set()


def shown_fields(op):
    """What a row, or the one record, of the read ``op`` may hold as a chapter reads it: ``{reply key: fields}``."""
    if op in legislation.CODEX_SHAPED_READS:
        return {key: set(fields) for key, fields in legislation.CODEX_SHAPED_READS[op].items()}
    entity, fields = legislation.CODEX_OWN_READS.get(op, (None, None))
    if fields is not None and entity is None:
        return {None: set(fields)}
    entity, *beside = legislation.ENTRIES.get(legislation.codex_read(op), (legislation.codex_read(op),))
    allowed = set(legislation.VIEWS[entity]) | {f for name in beside for f in legislation.VIEWS[name]}
    return {ops()[op]["returns"]: allowed & set(fields) if fields is not None else allowed}


ARGS = {"department_get": {"department": "Infrastructure"}, "profile_get": {"profile": "member"},
        "member_standing": {"user": "bob"}}


def test_no_read_a_chapter_may_name_gives_what_the_realm_keeps_back(realm):  # noqa: F811
    """Every read on the closed list, as ``realm_read`` makes it (core.legislation._answer): the realm's views of the
    rows, the closed fields of its own reads, and no name the realm or the operation keeps back."""
    ok("request_file", "bob", kind="petition", subject="s", body="BOB-PRIVATE-BODY")
    reads = sorted(name for name, spec in ops().items() if spec["read"] and legislation.codex_reads(name))
    answered = []
    for op in reads:
        reply = sandbox.read(op, ARGS.get(op, {}), (op,))
        if not reply.get("ok"):
            continue
        shown = legislation._public(reply, legislation._secret(op))
        assert "BOB-PRIVATE-BODY" not in json.dumps(shown), op
        assert not keys(shown) & kept_back(op) - set().union(*shown_fields(op).values()), op
        for key, fields in shown_fields(op).items():
            value = shown if key is None else shown.get(key)
            rows = value if isinstance(value, list) else [value] if isinstance(value, dict) else []
            for row in rows:
                assert set(row) <= fields | ({"ok"} if key is None else set()), (op, set(row) - fields)
        answered.append(op)
    assert {"request_list", "codex_facts", "department_get"} <= set(answered), answered
