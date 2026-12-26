"""GGG methods the acceptance tests cannot reach through the mirror, called with Candid values: bytes for blobs,
principals, lists of records where Realms GOS takes maps."""

import fake_chain
import ggg_api
import ggg_methods as g
import world
from core import op
from core.candid import Reader
from ggg import (Budget, Department, FederalVote, KeyEnvelope, Mandate, Position, Procedure, Proposal, Quarter, Realm,
                 User, UserProfile)
from kit import ok, rows
from mirror import FakePrincipal as P
from test_assets import RX, agora, license_clinic, prescribe
from test_crypto import REPORT, health
from test_delegation_affairs import lend
from test_treasury import draft, setup_finance


def caller(principal):
    fake_chain.state["caller"] = principal


def do(update):
    """Run an update method to its reply, as the canister drives its generator."""
    return op.run(update)


def test_budget_propose_by_fund_reaches_the_operation_through_candid():
    """GGG D19: the fund in ``BudgetProposeArgs`` proposes that fund's draft lines, and without one every fund's."""
    setup_finance()
    draft("ROOT", "salaries", 500)
    draft("ROADS", "capital", 300)
    caller("bob")
    assert do(g.ggg_budget_propose({"period": "FY2026", "years": None, "fund": "ROOT"})) == {"Ok": {"Done": None}}
    assert {b.fund.id: b.status for b in rows(Budget)} == {"ROOT": "adopted", "ROADS": "draft"}
    assert do(g.ggg_budget_propose({"period": "FY2026", "years": None, "fund": None})) == {"Ok": {"Done": None}}
    assert {b.fund.id: b.status for b in rows(Budget)} == {"ROOT": "adopted", "ROADS": "adopted"}


def test_private_data_and_wrapped_keys_are_blobs():
    health()
    caller("alice")
    assert do(g.ggg_private_data_update(b"\x01\xff"))["Ok"]["private_data"] == b"\x01\xff"
    assert User["alice"].private_data == "01ff"
    caller("bob")
    assert g.ggg_user_get(P("alice"))["Ok"]["user"]["private_data"] is None  # only its owner reads it
    caller("alice")
    keys = [{"principal": P("alice"), "wrapped_dek": b"\xaa"}, {"principal": P("claude-conn"), "wrapped_dek": b"\xbb"}]
    assert do(g.ggg_crypto_grant({"scope": "user:alice:private", "keys": keys})) == {"Ok": 2}
    assert KeyEnvelope["user:alice:private|claude-conn"].wrapped_dek == "bb"
    env = g.ggg_crypto_envelope("user:alice:private")["Ok"]
    assert (env["scope"], env["principal"], env["wrapped_dek"]) == ("user:alice:private", "alice", b"\xaa")
    caller("carla")
    stored = do(g.ggg_document_store({"document": None, "department": "Health", "keys": [], **REPORT}))["Ok"]
    doc = stored["document"]["id"]
    assert stored["scope"] == f"dept:Health:doc:{doc}"
    shared = do(g.ggg_document_share({"document": doc, "recipient": {"kind": "User", "id": "dr-ana"},
                                      "keys": [{"principal": P("dr-ana"), "wrapped_dek": b"\x0a"}]}))
    assert shared == {"Ok": 1}
    caller("dr-ana")
    got = g.ggg_document_get(doc)["Ok"]
    assert got["document"]["hash"] == "sha256:ab12" and got["envelope"]["wrapped_dek"] == b"\x0a"
    caller("bob")
    assert g.ggg_document_get(doc) == {"Ok": None} or "Err" in g.ggg_document_get(doc)


def test_I_PRV_4_a_document_record_never_carries_the_ciphertext_to_a_reader_without_the_key_published_or_not():
    health()
    caller("carla")
    doc = do(g.ggg_document_store({"document": None, "department": "Health", "keys": [], **REPORT}))["Ok"]["document"]["id"]
    for reader in (fake_chain.ANONYMOUS, "alice"):
        caller(reader)
        shown = ggg_api.to_ggg(doc, "Document")
        assert (shown["ref"], shown["hash"], shown["facts"]) == ("", "", {"Map": []}), reader
    caller("carla")
    assert ggg_api.to_ggg(doc, "Document")["ref"] == REPORT["ref"]


def test_I_PRV_4_the_ggg_method_gives_a_stranger_only_the_public_copy_of_a_published_document():
    health()
    caller("carla")
    stored = do(g.ggg_document_store({"document": None, "department": "Health", "facts": {"Map": [("source", {"Text": "x"})]},
                                      "keys": [{"principal": P("dr-ana"), "wrapped_dek": b"\x0a"}], **REPORT}))["Ok"]
    doc = stored["document"]["id"]
    do(g.ggg_document_publish({"document": doc, "to": None, "ref": "pub/report.pdf", "hash": "sha256:cd34"}))
    public = {"ref": "pub/report.pdf", "hash": "sha256:cd34"}
    for reader in (fake_chain.ANONYMOUS, "alice"):
        caller(reader)
        got = g.ggg_document_get(doc)["Ok"]["document"]
        assert got["public"] == public and got["title"] == REPORT["title"]
        assert (got["ref"], got["hash"], got["facts"]) == ("", "", {"Map": []}), reader
    for reader in ("carla", "dr-ana"):  # the department's staff, and a holder of the key
        caller(reader)
        got = g.ggg_document_get(doc)["Ok"]["document"]
        assert (got["ref"], got["hash"]) == (REPORT["ref"], REPORT["hash"]), reader
    assert g.ggg_document_get(doc)["Ok"]["document"]["facts"] == {"Map": [("source", {"Text": "x"})]}
    caller("carla")
    assert do(g.ggg_document_publish({"document": doc, "to": None, **public}))["Ok"]["ref"] == REPORT["ref"]


def test_a_procedure_crosses_with_ggg_s_period_unit_tags():
    health()
    caller("ctl")
    args = {"kind": "business", "initiated_by": "the applicant", "matter": None, "silence": {"Negative": None},
            "decision_deadline": {"count": 30, "unit": {"WorkingDay": None}}, "legislation": None, "facts": None}
    assert do(g.ggg_procedure_define(args)) == {"Ok": {"Done": "business"}}
    assert Procedure["business"].decision_deadline == {"count": 30, "unit": "working_day"}
    listed = g.ggg_procedure_list({"cursor": None, "limit": None})["Ok"]["items"]
    assert listed[0]["decision_deadline"] == {"count": 30, "unit": {"WorkingDay": None}}
    assert listed[0]["silence"] == {"Negative": None}


def test_a_credential_header_is_a_list_of_text_pairs():
    agora()
    license_clinic()
    header = prescribe()["header"]
    pairs = [(k, str(v)) for k, v in header.items()]
    caller(fake_chain.ANONYMOUS)
    assert g.ggg_credential_verify({"header": pairs, "frozen": False}) == {
        "Ok": {"valid": True, "ours": True, "entitled": True, "expired": False, "revoked": False}}
    assert not g.ggg_credential_verify({"header": pairs, "frozen": True})["Ok"]["valid"]
    assert dict(pairs)["ggg:schema"] == RX


def test_mandates_are_revoked_and_reassigned_and_drafts_opened():
    world.build()
    caller("ctl")
    made = do(g.ggg_mandate_create({"title": "Road works", "scope": {"Map": []}, "max_value": None,
                                    "symbol": None, "executor": "Infrastructure", "expires_at": None}))
    assert made == {"Ok": {"Done": "M-1"}}
    assert do(g.ggg_mandate_assign_executor({"mandate": "M-1", "executor": "Finance"})) == {"Ok": {"Done": None}}
    assert Mandate["M-1"].executor.id == "Finance"
    assert do(g.ggg_mandate_revoke({"mandate": "M-1"})) == {"Ok": {"Done": None}}
    assert Mandate["M-1"].status == "revoked"
    Proposal(id="P-1", title="Draft", proposer="alice", department=Department["Administration"], status="draft")
    opened = do(g.ggg_proposal_open("P-1"))["Ok"]
    assert opened["status"] == {"Voting": None} and opened["deadline"] > opened["opens_at"] > 0


def test_tokens_are_configured_in_setup_and_governed_after():
    world.build()
    ok("setup_step", "ctl", step="install", network="ic", founder="frank")
    caller("frank")
    out = do(g.ggg_realm_configure_tokens({"accounting_currency": "ckUSDC", "accounting_currency_decimals": 6}))
    assert out == {"Ok": {"Done": None}} and Realm["1"].accounting_currency_decimals == 6
    info = g.ggg_realm_info()
    assert (info["accounting_currency"], info["accounting_currency_decimals"]) == ("ckUSDC", 6)


def motion(action, title="Road works"):
    return {"title": title, "description": "", "department": None, "action": action, "on_behalf_of": None}


def test_a_proposal_calls_a_ggg_method_with_candid_arguments():
    world.build()
    world.policy(Department["Administration"], 2, 3)
    args = {"title": "Road works", "scope": {"Map": []}, "max_value": 200000, "symbol": None,
            "executor": "Infrastructure", "expires_at": None}
    arg = fake_chain.candid_encode("(" + ggg_api.to_candid(args, "MandateCreateArgs") + ")")
    caller("alice")
    filed = do(g.ggg_proposal_create(motion({"Call": {"method": "ggg_mandate_create", "arg": arg}})))
    pid = filed["Ok"]
    assert Proposal[pid].action == {"op": "mandate_create", "args": {
        "title": "Road works", "scope": None, "max_value": 200000, "executor": "Infrastructure"}}
    shown = g.ggg_proposal_get({"id": pid, "cursor": None, "limit": None})["Ok"]["proposal"]
    call = shown["action"]["Call"]
    assert call["method"] == "ggg_mandate_create" and shown["department"] is None
    back = ggg_api.from_candid(Reader(fake_chain.candid_decode(call["arg"])).args()[0], "MandateCreateArgs")
    assert (back["title"], back["max_value"], back["executor"]) == ("Road works", 200000, "Infrastructure")


def test_a_call_to_a_method_the_realm_lacks_or_with_the_wrong_arguments_is_refused():
    world.build()
    caller("alice")
    empty = fake_chain.candid_encode("()")
    out = do(g.ggg_proposal_create(motion({"Call": {"method": "ggg_no_such_method", "arg": empty}})))
    assert "InvalidArgument" in out["Err"]
    wrong = fake_chain.candid_encode('("not a ProposalVoteArgs")')
    out = do(g.ggg_proposal_create(motion({"Call": {"method": "ggg_proposal_vote", "arg": wrong}})))
    assert "InvalidArgument" in out["Err"]
    out = do(g.ggg_proposal_create(motion({"Call": {"method": "ggg_proposal_vote", "arg": b"not candid"}})))
    assert "InvalidArgument" in out["Err"]
    assert Proposal.count() == 0


def test_a_caller_is_answered_about_itself():
    world.build()
    caller(fake_chain.ANONYMOUS)
    assert g.ggg_user_get(P(fake_chain.ANONYMOUS)) == {"Ok": None}
    assert "Unauthenticated" in g.ggg_user_get(P("alice"))["Err"]
    caller("mallory")
    assert g.ggg_user_get(P("mallory"))["Ok"]["user"]["id"] == "mallory"


def test_a_controller_with_no_user_record_is_answered_about_itself():
    world.build()
    assert User["ctl"] is None
    caller("ctl")
    me = g.ggg_me({"on_behalf_of": None})["Ok"]
    assert (me["user"]["id"], me["member"], me["permissions"]) == ("ctl", None, ["all"])


def install_args(founder="frank", **kw):
    return {"founder": P(founder), "network": "staging", "registry": None, "test_mode": False, **kw}


def test_the_host_installs_the_realm_once_and_names_its_canisters():
    world.build()
    caller(fake_chain.ANONYMOUS)
    assert "Unauthenticated" in do(g.ggg_host_install(install_args()))["Err"]
    caller("alice")
    assert "Forbidden" in do(g.ggg_host_install(install_args()))["Err"]
    User["dana"].profiles = [*User["dana"].profiles, UserProfile["admin"]]  # holds `all`, but is not the host
    caller("dana")
    assert "Forbidden" in do(g.ggg_host_install(install_args()))["Err"]
    caller("ctl")
    state = do(g.ggg_host_install(install_args(registry=P("registry"), test_mode=True)))["Ok"]
    assert state["founder"] == "frank" and "install" in state["done"] and "install" not in state["todo"]
    assert (Realm["1"].network, Realm["1"].can_test_mode) == ("staging", True)
    assert "Conflict" in do(g.ggg_host_install(install_args()))["Err"]
    canisters = {"frontend": P("front"), "file_registry": None, "extra": [("realms_gos:baton", P("baton"))]}
    assert "infrastructure" in do(g.ggg_host_infrastructure(canisters))["Ok"]["done"]
    assert Realm["1"].frontend_canister_id == "front"
    assert Realm["1"].manifest_data["casals"]["baton_canister_id"] == "baton"
    wrong = {"frontend": None, "file_registry": None, "extra": [("monad_gos:oracle", P("x"))]}
    assert "InvalidArgument" in do(g.ggg_host_infrastructure(wrong))["Err"]
    ok("setup_step", "frank", step="realm", name="Agora")
    world.launch("frank")
    caller("ctl")
    assert "Conflict" in do(g.ggg_host_infrastructure(canisters))["Err"]


def test_the_installer_it_was_created_with_is_a_host_too():
    world.build()
    Realm["1"].installer_canister_id = "installer"
    caller("installer")
    assert do(g.ggg_host_install(install_args()))["Ok"]["founder"] == "frank"


def test_a_capital_counts_its_quarters_members():
    world.build()
    members = g.ggg_realm_info()["member_count"]
    assert members > 0
    Quarter(id="harbor", population=40, status="active")
    Quarter(id="hills", population=2, status="active")
    assert g.ggg_realm_info()["member_count"] == members + 42


def test_an_optional_record_argument_is_asked_as_the_record():
    for operation, arg_t, arg in (("join_targets", "opt JoinTargetsArgs", {"home_zone": "riverside"}),
                                  ("codex_revert", "opt CodexRevertArgs", {"codex": "sha256:x"})):
        assert ggg_api.request(operation, arg_t, arg) == arg
        assert ggg_api.request(operation, arg_t, None) == {}


CODE = "QWERTYUIOPASDFGH"  # an invite code of as many letters as one the realm draws
INVITE = {"op": "invite_create", "args": {"code": CODE, "max_uses": 1}}


def test_a_proposal_built_from_its_row_shows_no_secret_of_the_call_it_carries_nor_of_its_result():
    """A reply that gives only a proposal's id (proposal_open, proposal_finalize, call_for) is a record built from the
    row: it shows what proposal_get shows, the invite's code in neither the action nor a result an earlier release kept."""
    world.build()
    Proposal(id="P-1", title="Invite", proposer="alice", department=Department["Administration"], status="draft",
             action=INVITE)
    Proposal(id="P-2", title="Invited", proposer="alice", department=Department["Administration"], status="executed",
             action=INVITE, result={"ok": True, "invite": {"code": CODE, "max_uses": 1}})
    caller("ctl")
    opened = do(g.ggg_proposal_open("P-1"))["Ok"]
    assert opened["action"]["Call"]["method"] == "ggg_invite_create" and CODE not in repr(opened)
    for pid in ("P-1", "P-2"):
        record = ggg_api.to_ggg(pid, "Proposal")
        assert record["action"]["Call"]["method"] == "ggg_invite_create" and CODE not in repr(record), pid
    assert ggg_api.to_ggg("P-2", "Proposal")["result"]


def test_a_federal_vote_built_from_its_row_shows_no_secret_of_the_call_it_carries():
    world.build()
    FederalVote(id="FV-1", action=INVITE, deadline=fake_chain.now() + 3600)
    record = ggg_api.to_ggg("FV-1", "FederalVote")
    assert record["action"]["Call"]["method"] == "ggg_invite_create" and CODE not in repr(record)


def test_a_pending_action_built_from_its_row_shows_its_call_with_the_secrets_blank():
    """Only the grantor and the delegate, calling in person, read the code of the call a pending action holds (the
    card, core.pending): a record built from the row, with no card to go by, has it blank."""
    world.build()
    world.profile("reader", "user.view")
    Position["civil-registry.clerk"].headcount = 2
    world.grant(Department["Civil Registry"], "org.appoint")
    ok("invite_create", "dana", profile="reader", position="civil-registry.clerk", code="SEAT-PLAIN-CODE-1")
    lend("alice", "membership")
    pending_id = ok("realm_join", "claude-conn", on_behalf_of="alice", code="SEAT-PLAIN-CODE-1")["pending"]
    record = ggg_api.to_ggg(pending_id, "PendingAction")
    assert record["call"]["method"] == "ggg_realm_join" and "SEAT-PLAIN-CODE-1" not in repr(record)

