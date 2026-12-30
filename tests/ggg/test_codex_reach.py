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
    shown = set(legislation.VIEWS["User"]) | set(legislation.VIEWS["Member"]) - {"id"}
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


def test_a_reference_is_a_few_ascii_digits_and_anything_else_stays_as_written():
    results = [{"ok": True, "x": "made"}]
    assert sandbox.resolve("$eff:0:x", results) == "made"
    for text in ("$eff:²:x", "$eff:" + "1" * 5000 + ":x", "$eff:00007:x", "$eff:0:xé"):
        assert sandbox.resolve(text, results) in (text, "madeé")


def nested(depth, inner):
    for level in range(depth):
        inner = {"op": "proposal_create", "args": {"title": f"level {level}", "action": inner}}
    return inner


def test_a_call_carried_through_more_than_sixteen_votes_is_no_valid_argument_for_anyone():
    from kit import call

    import world

    world.build()
    deep = nested(17, {"op": "profile_create", "args": {"profile": "p"}})
    for caller in ("alice", "ctl"):
        out = call("proposal_create", caller, title="deep", action=deep["args"]["action"])
        assert (out["ok"], out["kind"]) == (False, "invalid_argument") and "more than 16 votes" in out["error"]
    assert not legislation.sets_timezone("proposal_create", nested(3, {"op": "profile_create", "args": {}})["args"])


def test_what_makes_the_realm_a_member_or_a_person_is_refused_in_a_carried_call_too():
    import fake_chain

    for carried in ({"op": "realm_join", "args": {}}, {"op": "role_assign", "args": {"user": fake_chain.SELF, "profile": "x"}}):
        out = op.run(sandbox.apply("proposal_create", {"title": "x", "action": carried}, ("proposal_create",)))
        assert not out["ok"] and "its own member" in out["error"]
    grant = {"op": "delegation_grant", "args": {"delegate": "mallory", "groups": ["see"], "expires_in": 86400}}
    for name, args in (("delegation_grant", grant["args"]), ("proposal_create", {"title": "x", "action": grant}),
                       ("private_data_update", {"private_data": "x"}), ("zone_set", {"cell": "8928308280fffff"}),
                       ("crypto_grant", {"scope": "dept:Health:doc:DOC-1", "keys": {"mallory": "env"}})):
        out = op.run(sandbox.apply(name, args, (name,), legacy=True))
        assert not out["ok"] and "a person's own act" in out["error"], name


def test_a_legacy_codex_links_no_quarter_to_the_realm_itself():
    for name in ("quarter_register", "quarter_deregister"):
        out = op.run(sandbox.apply(name, {"quarter": "north"}, (name,), legacy=True))
        assert not out["ok"] and "takes the realm's vote" in out["error"], name


LAUNCHING = '''
from ggg_sdk import hook, realm


@hook
def init(args):
    realm.effect("setup_launch")
    return {}
'''


def test_a_legacy_codex_installed_in_setup_does_not_launch_the_realm():
    import world
    from ggg import Realm

    world.build()
    Realm["1"].require_marketplace_approval = False
    manifest = {"id": "launching", "version": "1.0.0", "codex_api_version": 2, "capabilities": ["setup_launch"],
                "hooks": ["init"]}
    [effect] = ok("codex_install", "ctl", manifest=manifest, source=LAUNCHING)["init"]["effects"]
    assert not effect["ok"] and "which its founder and its host make" in effect["error"]
    assert Realm["1"].status == "setup"


ODD = (7, [1], {"a": 1}, None, "")


def test_refused_effect_answers_every_call_in_words_and_never_raises():
    """Whatever an effect holds, its operation and arguments, direct or carried to a vote, refused_effect answers a
    text or None: a malformed effect is the codex's failure, never the call's."""
    with_perm_for = [name for name, spec in op.ops().items() if spec.get("perm_for")]
    assert with_perm_for
    shapes = [{}] + [{key: value} for key in ("user", "department", "quarter", "scope", "penalty") for value in ODD]
    for name in with_perm_for:
        for args in shapes:
            for call in ((name, args), ("proposal_create", {"title": "x", "action": {"op": name, "args": args}})):
                assert isinstance(legislation.refused_effect(*call), (str, type(None))), call
    for odd in ODD:
        assert isinstance(legislation.refused_effect(odd, {}), str)
        carried = ("proposal_create", {"title": "x", "action": {"op": odd, "args": {}}})
        assert isinstance(legislation.refused_effect(*carried), (str, type(None)))
        if not isinstance(odd, str):  # the filing refuses an action that names no operation
            assert legislation.carried_calls(*carried) == [carried]


def test_a_proposal_whose_action_names_no_operation_is_refused_and_ends_nothing_else():
    from kit import call

    import world

    world.build()
    for odd in (7, [1], {"a": 1}, None):
        out = call("proposal_create", "alice", title="x", action={"op": odd, "args": {}})
        assert out["ok"] is False and out["kind"] in ("invalid_argument", "not_found", "forbidden"), out


ASKED = '''
from ggg_sdk import hook, realm


@hook
def assign_quarter(args):
    realm.effect("notification_send", recipient="User:alice", title="asked", body="where to join")
    return {"quarter": "south"}
'''


def test_asking_a_legacy_codex_where_one_could_join_changes_nothing():
    import world
    from api import codex
    from ggg import Notification, Realm

    world.build()
    Realm["1"].require_marketplace_approval = False
    manifest = {"id": "asked", "version": "1.0.0", "codex_api_version": 2, "capabilities": ["notification_send"],
                "hooks": ["assign_quarter"]}
    ok("codex_install", "ctl", manifest=manifest, source=ASKED)
    out = op.run(codex.hook("assign_quarter", {"user": "bob", "quarters": [{"id": "south", "population": 1}]}))
    assert out["result"] == {"quarter": "south"} and not out["effects"][0]["ok"]
    assert [n for n in Notification.load_some(1, 50) if n.title == "asked"] == []
