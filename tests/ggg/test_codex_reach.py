"""What a codex reaches of the realm (core.legislation, core.sandbox): its effects are writes from a list, the
operations GGG defines that change the realm, and what it reads through the realm's operations it sees as VIEWS shows
those rows, the same as a chapter's own reads. A codex files proposals and takes no other part in them, and a legacy
codex makes no change the realm votes on."""
import json

from core import legislation, op, sandbox
from ggg import Request
from kit import ok
from test_legislation_review import failures, notices, register, t_poke  # noqa: F401  t_poke: the guarded write
from test_legislation_runtime import TOWN, activate, layered
from test_legislation_runtime import fresh_realm  # noqa: F401  the autouse fixture

EFFECTS = register('''    def on_t_poke(self, event):
        what = event.args.get("what")
        if what == "a read":
            self.ggg.request_list()
        if what == "the realm's own":
            self.ggg.extension_call(extension="cards", function="list")
        if what == "a vote":
            self.ggg.proposal_vote(proposal="P-1", choice="yes")
        if what == "a write":
            self.ggg.notification_send(recipient="User:alice", title="a write", body="from the codex")
''')


def chapter_error():
    return failures()["x/town/register.py"]["on_t_poke"]["error"]


def test_a_chapters_effect_is_a_write_of_ggg_and_never_a_read_the_realms_own_call_or_a_vote():
    activate(layered({(TOWN, "register"): EFFECTS}, layers=[TOWN]))
    ok("t_poke", what="a read")
    assert "request_list reads: a codex reads through its reads" in chapter_error()
    ok("t_poke", what="the realm's own")
    assert "extension_call is not an operation of GGG's" in chapter_error()
    ok("t_poke", what="a vote")
    assert "proposal_vote is about a proposal or a vote" in chapter_error()
    ok("t_poke", what="a write")
    assert notices("a write") == ["from the codex"]


def test_an_effects_reply_crosses_into_a_later_effect_as_a_plain_value_only():
    results = [{"ok": True, "request": "REQ-1", "requests": [{"id": "REQ-1", "body": "DOC-1"}], "shown": True}]
    assert sandbox.resolve("$eff:0:request $eff:0:shown", results) == "REQ-1 True"
    assert sandbox.resolve("$eff:0:requests", results) == "$eff:0:requests"


LEGACY = '''
from ggg_sdk import hook, realm


@hook
def requests(args):
    return realm.call("request_list")


@hook
def users(args):
    return realm.call("user_list")


@hook
def export(args):
    return realm.call("realm_export")


@hook
def secede(args):
    realm.effect("quarter_secede")
    return {}
'''


def legacy():
    """A legacy codex that reads requests, users and the export, and asks the realm to leave its federation."""
    import world

    from ggg import Realm

    world.build()
    Realm["1"].require_marketplace_approval = False
    manifest = {"id": "reach", "version": "1.0.0", "codex_api_version": 2,
                "capabilities": ["request_list", "user_list", "realm_export", "quarter_secede"],
                "hooks": ["requests", "users", "export", "secede"]}
    ok("codex_install", "ctl", manifest=manifest, source=LEGACY)


def hook(name):
    from api import codex

    return op.run(codex.hook(name, None))


def test_a_legacy_codex_reads_a_request_as_views_show_it():
    legacy()
    ok("request_file", "alice", kind="petition", subject="Street lighting", body="DOC-1", department="Civil Registry")
    [row] = hook("requests")["result"]["requests"]
    assert set(row) == set(legislation.VIEWS["Request"]) and Request[row["id"]].body == "DOC-1"


def test_a_legacy_codex_reads_a_user_as_views_show_the_user_and_its_membership():
    legacy()
    users = {u["id"]: u for u in hook("users")["result"]["users"]}
    shown = set(legislation.VIEWS["User"]) | {"status", "joined_at"}
    assert users["alice"]["status"] == "active" and set(users["alice"]) == shown


def test_a_legacy_codex_reads_no_operation_of_the_realms_own_beyond_ggg():
    legacy()
    out = hook("export")
    assert not out["ok"] and "a codex does not read realm_export" in json.dumps(out)


def test_a_legacy_codex_makes_no_change_the_realm_votes_on():
    legacy()
    [effect] = hook("secede")["effects"]
    assert not effect["ok"] and "takes the realm's vote" in effect["error"]


def test_a_proposal_that_files_a_proposal_of_a_reserved_operation_is_reserved_however_deep():
    reserved = {"op": "codex_uninstall", "args": {}}
    for depth in range(4):
        reserved = {"op": "proposal_create", "args": {"title": f"level {depth}", "action": reserved}}
    assert legislation.is_reserved(reserved["op"], reserved["args"])
    plain = {"op": "proposal_create", "args": {"title": "x", "action": {"op": "profile_create", "args": {}}}}
    assert not legislation.is_reserved(plain["op"], plain["args"])


ZONE = register('''    def on_t_poke(self, event):
        if event.args.get("what") == "zone by a vote":
            self.ggg.proposal_create(title="Our time", action={"op": "realm_configure", "args": {"timezone": "Asia/Tokyo"}})
''')


def test_a_chapter_puts_no_time_zone_to_a_vote_either():
    from ggg import Proposal

    activate(layered({(TOWN, "register"): ZONE}, layers=[TOWN]))
    ok("t_poke", what="zone by a vote")
    assert chapter_error() == "proposal_create: a chapter never sets a time zone" and Proposal.max_id() == 0


def test_a_legacy_codex_puts_no_time_zone_to_a_vote_either():
    carried = {"title": "Our time", "action": {"op": "realm_configure", "args": {"timezone": "Asia/Tokyo"}}}
    out = op.run(sandbox.apply("proposal_create", carried, ("proposal_create",), legacy=True))
    assert out == {"ok": False, "error": "a codex never sets a time zone"}


def test_a_federation_message_is_about_a_vote_only_by_the_topics_of_federal_votes():
    reserved = {"op": "codex_revert", "args": {}}
    assert legislation.is_reserved("federation_message", {"topic": "federal_vote.open", "body": {"action": reserved}})
    for topic in ("user.arrive", "quarter.secede", "federal_vote.result"):
        assert not legislation.is_reserved("federation_message", {"topic": topic, "body": {"action": reserved}})


INVITING = '''
from ggg_sdk import hook, realm


@hook
def init(args):
    realm.effect("invite_create", profile="member")
    return {"invite": "$eff:0:invite"}
'''


def test_a_legacy_codexs_effects_are_reported_without_their_secrets():
    import world
    from ggg import Invite, Realm

    world.build()
    Realm["1"].require_marketplace_approval = False
    manifest = {"id": "inviting", "version": "1.0.0", "codex_api_version": 2, "capabilities": ["invite_create"],
                "hooks": ["init"]}
    init = ok("codex_install", "ctl", manifest=manifest, source=INVITING)["init"]
    [effect] = init["effects"]
    assert effect["ok"] and Invite.count() == 1 and "code" not in json.dumps(init) and "id" not in effect["invite"]


def test_a_codex_never_makes_the_realm_its_own_member():
    import fake_chain

    for name, args in (("realm_join", {}), ("appoint", {"position": "finance.treasurer", "user": fake_chain.SELF}),
                       ("role_assign", {"user": fake_chain.SELF, "profile": "admin"})):
        out = op.run(sandbox.apply(name, args, (name,), legacy=True))
        assert not out["ok"] and "its own member" in out["error"], name
