import importlib.util
import json
from pathlib import Path

import pytest

import fake_chain
import world
from api import setup
from core import auth, op
from core.ratio import ONE, PERCENT
from ggg import Appointment, Department, Event, Invoice, Permission, Proposal, Realm, Registry, Token, User, UserProfile
from kit import call, denied, direct, ok, rows

APPROVED = json.dumps({"approved": True, "approver": "market"})


def test_story_the_founder_sets_up_and_launches_agora():
    world.build()
    ok("setup_step", "ctl", step="install", network="ic", founder="frank")
    ok("setup_step", "frank", step="realm", name="Agora", open_registration=True)
    ok("setup_step", "frank", step="branding", primary_color="#1E6B52")
    ok("setup_step", "frank", step="tokens", accounting_currency="ckUSDC")
    state = ok("setup_state", "frank")
    assert state["founder"] == "frank" and state["done"] == ["branding", "install", "realm", "tokens"]
    assert state["todo"] == ["infrastructure", "trust_policy"] and state["realm"]["primary_color"] == "#1E6B52"
    assert world.launch("frank")["status"] == "alpha"
    assert Realm["1"].status == "alpha" and ok("status", fake_chain.ANONYMOUS)["name"] == "Agora"
    denied("realm_configure", "frank", open_registration=False)
    assert "governed" in call("setup_step", "ctl", step="branding", logo_url="x")["error"]
    assert "already launched" in call("setup_launch", "ctl")["error"]


@pytest.mark.parametrize("alpha", (True, False))
def test_the_catalog_offers_real_money_only_after_the_alpha_or_where_the_host_says_so(monkeypatch, alpha):
    monkeypatch.setattr(setup, "ALPHA_RELEASE", alpha)
    world.build()

    def offered():
        return {t["symbol"]: t["available"] for t in ok("token_catalog", "alice")["tokens"]}

    assert offered() == {"ckBTC": not alpha, "ckUSDC": not alpha, "ckEURC": not alpha}
    ok("setup_step", "ctl", step="tokens", shared_tokens_json={
        "ckBTC": {"available": True}, "ckUSDC": {"available": False}, "ckEURC": {"decimals": 6}})
    assert offered() == {"ckBTC": True, "ckUSDC": False, "ckEURC": not alpha}


def test_the_catalog_offers_the_hosts_test_money_and_marks_what_the_host_does_not_offer(monkeypatch):
    monkeypatch.setattr(setup, "ALPHA_RELEASE", False)
    world.build()
    shipped = ok("token_catalog", "alice")["tokens"]
    assert [t["symbol"] for t in shipped] == ["ckBTC", "ckUSDC", "ckEURC"]
    play = {"ledger": "test-ledger", "name": "Test money", "decimals": 8, "monetary": False, "page": "https://test.money"}
    ok("setup_step", "ctl", step="tokens", shared_tokens_json={
        "TEST": play, "ckBTC": {"available": False}, "GONE": {"available": False}, "odd": "text"})
    offered = {t["symbol"]: t for t in ok("token_catalog", fake_chain.ANONYMOUS)["tokens"]}
    assert list(offered) == ["ckBTC", "ckUSDC", "ckEURC", "TEST"]
    assert offered["TEST"] == {**play, "symbol": "TEST"}
    assert offered["ckBTC"] == {**shipped[0], "available": False} and offered["ckUSDC"] == shipped[1]
    Realm["1"].shared_tokens_json = ["TEST"]
    assert ok("token_catalog", "alice")["tokens"] == shipped


def test_the_tokens_step_registers_the_currency_so_a_codex_can_bill_a_joining_member():
    """The setup wizard names the realm's currency only in its tokens step. Before, the realm then had no token of
    that symbol, so Syntropia's deposit invoice on a member's join failed (``invoice_create``: unknown Token)."""
    world.build()
    ok("setup_step", "ctl", step="install", network="local", founder="frank")
    ledger("e2e-ledger", fee=10_000, decimals=8)
    ok("setup_step", "frank", step="tokens", accounting_currency="E2E", accounting_currency_decimals=8,
       token_canister_id="e2e-ledger")
    token = Token["E2E"]
    assert (token.ledger, token.decimals, token.fee) == ("e2e-ledger", 8, 10_000)
    billed = ok("invoice_create", "ctl", payer="alice", amount=1_000_000, items=[{"concept": "deposit",
                                                                                   "amount": 1_000_000}])
    assert Invoice[billed["invoice"]].symbol == "E2E"
    # A later step of the same kind keeps the registry in line with the ledger, without a second entry.
    ledger("e2e-ledger-6", fee=20_000, decimals=6)
    tokens = Token.count()
    ok("realm_configure_tokens", "frank", accounting_currency_decimals=6, token_canister_id="e2e-ledger-6")
    assert (Token["E2E"].ledger, Token["E2E"].decimals, Token["E2E"].fee, Token.count()) == (
        "e2e-ledger-6", 6, 20_000, tokens)


def ledger(cid, fee, decimals):
    """An ICRC-1 ledger as the realm asks it: its fee and its decimals."""
    fake_chain.state["replies"][(cid, "icrc1_fee")] = f"({fee:_} : nat)"
    fake_chain.state["replies"][(cid, "icrc1_decimals")] = f"({decimals} : nat8)"


def test_the_realms_currency_counts_in_the_decimals_of_its_ledger():
    world.build()
    ok("setup_step", "ctl", step="install", network="local", founder="frank")
    ledger("six-ledger", fee=10_000, decimals=6)
    out = call("setup_step", "frank", step="tokens", accounting_currency="USDX", token_canister_id="six-ledger")
    assert not out["ok"] and "counts its token in 6 decimals, not 8" in out["error"]
    assert "accounting_currency_decimals to 6" in out["error"]
    assert (Realm["1"].accounting_currency, Realm["1"].token_canister_id, Token["USDX"]) == ("", "", None)
    assert "tokens" not in ok("setup_state", "frank")["done"]

    ok("setup_step", "frank", step="tokens", accounting_currency="USDX", accounting_currency_decimals=6,
       token_canister_id="six-ledger")
    assert (Realm["1"].accounting_currency_decimals, Token["USDX"].decimals) == (6, 6)
    out = call("realm_configure_tokens", "frank", accounting_currency_decimals=8)
    assert not out["ok"] and "counts its token in 6 decimals, not 8" in out["error"]
    assert (Realm["1"].accounting_currency_decimals, Token["USDX"].decimals) == (6, 6)


def test_a_ledger_that_does_not_answer_its_decimals_is_refused_before_anything_changes():
    world.build()
    ok("setup_step", "ctl", step="install", network="local", founder="frank")
    fake_chain.state["replies"][("old-ledger", "icrc1_fee")] = "(10_000 : nat)"
    for answer in (Exception("method icrc1_decimals not found"), "()"):
        fake_chain.state["replies"][("old-ledger", "icrc1_decimals")] = answer
        out = call("setup_step", "frank", step="tokens", accounting_currency="E2E", token_canister_id="old-ledger")
        assert not out["ok"] and "did not answer icrc1_decimals" in out["error"]
        assert (Realm["1"].accounting_currency, Realm["1"].token_canister_id, Token["E2E"]) == ("", "", None)


def test_a_ledger_that_does_not_answer_its_fee_is_refused_before_anything_changes():
    world.build()
    ok("setup_step", "ctl", step="install", network="local", founder="frank")
    fake_chain.state["replies"][("not-a-ledger", "icrc1_fee")] = Exception("method icrc1_fee not found")
    out = call("setup_step", "frank", step="tokens", accounting_currency="E2E", token_canister_id="not-a-ledger")
    assert not out["ok"] and "did not answer icrc1_fee" in out["error"]
    assert (Realm["1"].accounting_currency, Realm["1"].token_canister_id, Token["E2E"]) == ("", "", None)
    assert "tokens" not in ok("setup_state", "frank")["done"]


def test_a_tokens_step_without_a_ledger_asks_no_ledger():
    world.build()
    ok("setup_step", "ctl", step="install", network="local", founder="frank")
    fake_chain.state["calls"].clear()
    ok("setup_step", "frank", step="tokens", accounting_currency="ckUSDC")
    assert fake_chain.state["calls"] == [] and Token["ckUSDC"] is None


def test_the_installer_named_at_init_sets_the_realm_up_without_being_a_controller():
    world.build()
    setup.start("gaas")
    setup.start("other")
    assert Realm["1"].installer_canister_id == "gaas"
    ok("setup_step", "gaas", step="install", network="ic", founder="frank")
    ok("setup_step", "gaas", step="realm", name="Agora")
    denied("setup_step", "other", step="branding", primary_color="#1E6B52")


def test_the_installer_holds_no_right_after_the_launch_and_stays_on_record():
    world.build()
    setup.start("gaas")
    ok("setup_step", "gaas", step="install", network="ic", founder="frank")
    ok("setup_step", "gaas", step="realm", name="Agora")
    assert auth.permissions("gaas") == {"all"}
    world.launch("frank")
    assert auth.permissions("gaas") == {"self.join"} and Realm["1"].installer_canister_id == "gaas"
    assert "needs governance.update" in denied("governance_update", "gaas", voting_quorum=0)
    assert "needs user.edit" in denied("user_edit", "gaas", user="alice", nickname="x")
    assert "needs realm.host" in denied("host_registry", "gaas", registry="aaaaa-aa")
    assert ok("realm_info", "gaas")["realm"]["status"] == "alpha"  # what anyone reads, it reads


def test_an_installer_on_record_from_an_earlier_release_holds_no_right_on_a_launched_realm():
    """A realm that launched before this release kept its installer's ``all``: the launch is what ends it, whenever."""
    world.build()
    Realm["1"].installer_canister_id, Realm["1"].status = "franks-second-key", "alpha"
    assert auth.permissions("franks-second-key") == {"self.join"}
    assert "needs governance.update" in denied("governance_update", "franks-second-key", voting_threshold=1)


def test_only_the_host_names_the_installer():
    world.build()
    setup.start("gaas")
    ok("setup_step", "gaas", step="install", network="ic", founder="frank")
    refused = denied("setup_step", "frank", step="infrastructure", installer_canister_id="franks-second-key")
    assert "only the realm's host sets installer_canister_id" in refused
    assert "cannot configure installer_canister_id" in call(
        "realm_configure_infrastructure", "frank", installer_canister_id="franks-second-key")["error"]
    assert "cannot configure installer_canister_id" in call(
        "realm_configure_infrastructure", "ctl", installer_canister_id="franks-second-key")["error"]
    assert Realm["1"].installer_canister_id == "gaas" and auth.permissions("franks-second-key") == {"self.join"}
    # The founder still names the realm's other canisters, and the host names itself as the GaaS installer's
    # bootstrap does, with the rest of its infrastructure step.
    ok("setup_step", "frank", step="infrastructure", frontend_canister_id="frontend")
    ok("setup_step", "gaas", step="infrastructure", frontend_canister_id="frontend", installer_canister_id="gaas")
    ok("setup_step", "ctl", step="infrastructure", installer_canister_id="gaas-2")
    assert Realm["1"].installer_canister_id == "gaas-2" and Realm["1"].frontend_canister_id == "frontend"


@pytest.fixture
def test_build(monkeypatch):
    """The realm as built by ``pack_realm_backend.py --variant test``; the checked-in variant is production."""
    source = Path(__file__).parents[2] / "scripts" / "build_variants" / "test.py"
    spec = importlib.util.spec_from_file_location("test_build_variant", source)
    variant = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(variant)
    monkeypatch.setattr(setup, "build_variant", variant)


@pytest.mark.parametrize("network", ["", "prod", "production", "ic", "ic-1", "staging"])
def test_I_ADM_1_an_unset_or_unknown_network_is_production(test_build, network):
    world.build()
    Realm["1"].network = network
    assert "test flags" in call("realm_configure", "ctl", test_flags={"fast_clock": True})["error"]


def test_I_ADM_1_a_production_build_refuses_test_flags_on_any_network():
    world.build()
    for network, can_test_mode in (("local", False), ("test", True), ("", True), ("ic", True)):
        Realm["1"].network, Realm["1"].can_test_mode = network, can_test_mode
        assert "test flags" in call("realm_configure", "ctl", test_mode=True)["error"]
        assert "test flags" in call("realm_configure", "ctl", test_flags={"skip_terms": True})["error"]
    assert Realm["1"].test_flags == {} and not Realm["1"].test_mode


def test_I_ADM_1_test_flags_only_off_production_or_when_allowed_at_install(test_build):
    world.build()
    ok("setup_step", "ctl", step="install", network="ic")
    assert "test flags" in call("realm_configure", "ctl", test_mode=True)["error"]
    assert "test flags" in call("realm_configure", "ctl", test_flags={"fast_clock": True})["error"]
    ok("realm_configure", "ctl", test_flags={"fast_clock": False})
    Realm["1"].can_test_mode = True
    ok("realm_configure", "ctl", test_mode=True)
    Realm["1"].can_test_mode, Realm["1"].network = False, "local"
    ok("realm_configure", "ctl", test_flags={"fast_clock": True})
    assert Realm["1"].test_flags == {"fast_clock": True}


def test_I_ADM_2_founder_configures_during_setup_then_it_is_governed():
    world.build()
    world.policy(Department["Administration"], 2, 3)
    denied("setup_step", "alice", step="realm", name="Mine")
    ok("setup_step", "ctl", step="install", network="local", founder="frank")
    assert "set once" in call("setup_step", "frank", step="install", can_test_mode=True)["error"]
    assert ok("realm_configure_branding", "frank", logo_url="/logo.png").get("configured") == ["logo_url"]
    image = "data:image/png;base64," + "A" * (setup.IMAGE_MAX - 22)
    assert ok("setup_step", "frank", step="branding", logo_url=image, background_image_url=image)
    too_big = call("setup_step", "frank", step="branding", background_image_url=image + "A")
    assert "background_image_url is above 960,000 characters" in too_big["error"]
    assert Realm["1"].background_image_url == image
    assert "unknown setup step" in call("setup_step", "frank", step="codex")["error"]
    assert "cannot configure" in call("setup_step", "frank", step="branding", name="x")["error"]
    assert "name the realm" in call("setup_launch", "frank")["error"]
    ok("setup_step", "frank", step="realm", name="Agora")
    ok("governance_update", "frank", voting_window=0)
    assert Realm["1"].calendar.voting_window == 0
    world.launch("frank")
    denied("governance_update", "frank", voting_window=3600)
    # Governed now: an image that cannot be stored is refused before a vote is asked for.
    refused = call("realm_configure_branding", "ctl", logo_url=image + "A")
    assert "logo_url is above 960,000 characters" in refused["error"] and "requires_vote" not in refused
    assert ok("realm_configure_branding", "ctl", logo_url="/logo.png")["requires_vote"]
    out = ok("realm_configure", "ctl", open_registration=True)
    assert out["requires_vote"] and not Realm["1"].open_registration
    assert ok("governance_update", "ctl", voting_window=3600)["requires_vote"]
    denied("setup_state", "alice")


def test_the_realm_stores_its_languages_and_refuses_what_is_no_tag():
    world.build()
    ok("setup_step", "ctl", step="install", network="local", founder="frank")
    ok("setup_step", "frank", step="realm", name="Agora", languages=["es-ES", "en", "ca"])
    assert Realm["1"].languages == ["es-ES", "en", "ca"]
    assert ok("realm_info", fake_chain.ANONYMOUS)["realm"]["languages"] == ["es-ES", "en", "ca"]
    for languages in (["english"], ["en", ""], "en", [5]):
        out = call("setup_step", "frank", step="realm", languages=languages)
        assert not out["ok"] and out["kind"] == "invalid_argument", (languages, out)
    assert Realm["1"].languages == ["es-ES", "en", "ca"]
    world.launch("frank")
    world.policy(Department["Administration"], 2, 3)
    assert call("realm_configure", "ctl", languages=["klingon!"])["kind"] == "invalid_argument"
    assert ok("realm_configure", "ctl", languages=["es"])["requires_vote"]


def test_the_realm_signs_its_journal_on_request_unless_set_to_daily_and_refuses_what_is_no_mode():
    world.build()
    assert Realm["1"].journal_signing == "on_request"
    ok("setup_step", "ctl", step="install", network="local", founder="frank")
    ok("setup_step", "frank", step="realm", name="Agora", journal_signing="daily")
    assert Realm["1"].journal_signing == "daily"
    assert ok("setup_state", "frank")["realm"]["journal_signing"] == "daily"
    assert ok("realm_info", fake_chain.ANONYMOUS)["realm"]["journal_signing"] == "daily"
    for mode in ("yearly", "", True, ["daily"]):
        out = call("setup_step", "frank", step="realm", journal_signing=mode)
        assert not out["ok"] and out["kind"] == "invalid_argument", (mode, out)
    out = direct("setup_step", "frank", step="realm", journal_signing=None)  # GGG's method drops a null: asked of the operation
    assert not out["ok"] and out["kind"] == "invalid_argument", out
    assert Realm["1"].journal_signing == "daily"
    world.launch("frank")
    world.policy(Department["Administration"], 2, 3)
    assert call("realm_configure", "ctl", journal_signing="nightly")["kind"] == "invalid_argument"  # refused before a vote
    assert ok("realm_configure", "ctl", journal_signing="on_request")["requires_vote"]
    assert Realm["1"].journal_signing == "daily"  # the vote has not been held


def release(sha256="aa", approval=APPROVED):
    """A realm with a file registry whose release wasm hashes to ``sha256``, approved as ``approval`` says."""
    world.build()
    ok("realm_configure_infrastructure", "ctl", file_registry_canister_id="registry", marketplace_canister_id="market")
    fake_chain.state["replies"][("registry", "get_file_size")] = json.dumps({"sha256": sha256, "sha256_source": "registry"})
    fake_chain.state["replies"][("registry", "get_namespace_approval_icc")] = approval


def test_I_ADM_3_an_upgrade_needs_a_release_the_trust_policy_accepts():
    release(approval=json.dumps({"approved": False}))
    assert "not approved" in call("realm_upgrade", "ctl", version="0.9.1", module_hash="sha256:aa")["error"]
    fake_chain.state["replies"][("registry", "get_namespace_approval_icc")] = APPROVED
    out = ok("realm_upgrade", "ctl", version="0.9.1", module_hash="sha256:aa")
    assert (out["approved_by"], Realm["1"].manifest_data["upgrade"]["version"]) == ("market", "0.9.1")
    assert fake_chain.state["calls"][-2:] == [
        ("registry", "get_file_size", json.dumps({"namespace": "wasm/realm-backend/0.9.1",
                                                  "path": "realm_backend.wasm.gz"})),
        ("registry", "get_namespace_approval_icc", "wasm/realm-backend/0.9.1")]
    ok("realm_configure_trust_policy", "ctl", trusted_approvers=["reviewers"])
    assert "does not trust" in call("realm_upgrade", "ctl", version="0.9.2", module_hash="aa")["error"]
    denied("realm_upgrade", "alice", version="0.9.1", module_hash="sha256:aa")


def test_I_ADM_3_the_approval_covers_only_the_release_wasm_hash():
    release(sha256="aa")
    out = call("realm_upgrade", "ctl", version="0.9.1", module_hash="sha256:bb")
    assert "is sha256:aa, not sha256:bb" in out["error"] and "upgrade" not in Realm["1"].manifest_data
    assert ok("realm_upgrade", "ctl", version="0.9.1", module_hash="aa")["approved_by"] == "market"


def test_I_ADM_3_the_approval_covers_the_release_wasm_by_the_hash_the_registry_took():
    """A hash the registry's record states as an uploader gave it vouches for no bytes: the approval holds for the wasm
    the registry hashed itself."""
    release(sha256="aa")
    for source in ({"sha256_source": "uploader"}, {}):
        fake_chain.state["replies"][("registry", "get_file_size")] = json.dumps({"sha256": "aa", **source})
        out = call("realm_upgrade", "ctl", version="0.9.1", module_hash="sha256:aa")
        assert "did not hash wasm/realm-backend/0.9.1/realm_backend.wasm.gz itself" in out["error"]
        assert "upgrade" not in Realm["1"].manifest_data


def test_I_ADM_3_a_pinned_module_needs_no_approval():
    release(sha256="aa")
    ok("realm_configure_trust_policy", "ctl", trusted_approvers=["sha256:cc"])
    fake_chain.state["calls"].clear()
    assert ok("realm_upgrade", "ctl", version="0.9.3", module_hash="sha256:cc")["approved_by"] == "sha256:cc"
    assert fake_chain.state["calls"] == []
    assert ok("realm_upgrade", "ctl", version="0.9.1", module_hash="aa")["approved_by"] == "market"
    assert "not sha256:dd" in call("realm_upgrade", "ctl", version="0.9.1", module_hash="dd")["error"]


def test_register_in_the_realm_registry():
    world.build()
    ok("setup_step", "ctl", step="realm", name='Agora "the first"')
    fake_chain.state["replies"][("reg", "register_realm")] = '(variant { Ok = "registered" })'
    ok("realm_register", "ctl", registry="reg", url="https://agora.realms")
    assert Registry["reg"].description == 'Agora "the first"'
    assert fake_chain.state["calls"][-1][2].startswith('("Agora \\"the first\\"", "https://agora.realms", ""')
    fake_chain.state["replies"][("reg2", "register_realm")] = '(variant { Err = "unpaid" })'
    assert "refused" in call("realm_register", "ctl", registry="reg2")["error"] and Registry["reg2"] is None
    denied("realm_register", "alice", registry="reg")


@pytest.mark.parametrize("reply", ['(variant { Ok = "registered" })', '(variant { 17_724 = "registered" })',
                                   "(variant { Ok })"],
                         ids=["case by name", "case by number, as the IC writes a reply it has no interface for",
                              "case without a value"])
def test_a_registry_that_answers_ok_lists_the_realm_whether_its_case_is_named_or_numbered(reply):
    world.build()
    ok("setup_step", "ctl", step="realm", name="Agora")
    fake_chain.state["replies"][("reg", "register_realm")] = reply
    assert ok("realm_register", "ctl", registry="reg")["registry"] == "reg" and Registry["id", "reg"].description == "Agora"


@pytest.mark.parametrize("reply", ['(variant { Err = "unpaid" })', '(variant { 3_456_837 = "unpaid" })',
                                   '(variant { 1_234 = "registered" })', '(record { Ok = "registered" })',
                                   '("registered")', "(null)", "(vec {})", "()", "not candid"])
def test_a_registry_that_answers_anything_but_ok_lists_nothing(reply):
    world.build()
    ok("setup_step", "ctl", step="realm", name="Agora")
    fake_chain.state["replies"][("reg", "register_realm")] = reply
    out = call("realm_register", "ctl", registry="reg")
    assert not out["ok"] and "the registry refused" in out["error"] and Registry["id", "reg"] is None, out


def test_orchestration_decide_answers_the_casals_baton():
    world.build()
    assert "no Casals baton" in call("orchestration_decide", "ctl", action_id=7, decision="approve")["error"]
    ok("realm_configure_infrastructure", "ctl", baton_canister_id="baton")
    fake_chain.state["replies"][("baton", "submit_approval")] = json.dumps({"ok": True, "status": "APPROVED"})
    assert ok("orchestration_decide", "ctl", action_id=7, decision="approve")["reply"]["status"] == "APPROVED"
    fake_chain.state["replies"][("baton", "reject_action")] = json.dumps({"ok": False, "error": "already executed"})
    assert "already executed" in call("orchestration_decide", "ctl", action_id=7, decision="reject")["error"]
    assert "approve or reject" in call("orchestration_decide", "ctl", action_id=7, decision="maybe")["error"]
    denied("orchestration_decide", "alice", action_id=7, decision="approve")


def test_the_realm_keeps_its_casals_conductor_and_stand():
    world.build()
    ok("realm_configure_infrastructure", "ctl", conductor_canister_id="conductor", casals_stand="agora")
    assert Realm["1"].manifest_data["casals"] == {"conductor_canister_id": "conductor", "casals_stand": "agora"}
    assert "casals_stand" not in ok("setup_state", "ctl")["realm"]


def test_monitor_and_export():
    world.build()
    mon = ok("realm_monitor", "ctl")
    assert mon["rows"]["Member"] == len(world.PEOPLE) and mon["status"] == "setup"
    page = ok("realm_export", "ctl", entity="Member", count=3)
    assert [r["id"] for r in page["rows"]] == ["alice", "bob", "dana"] and page["next"] == 4
    assert "unknown entity" in call("realm_export", "ctl", entity="json")["error"]
    denied("realm_monitor", "alice")
    denied("realm_export", "alice", entity="Member")


def test_shell_calls_operations_as_the_caller(consoles):
    p = ok("proposal_create", "alice", title="Bike lane")["proposal"]
    out = ok("shell", "ctl", expr='ops.proposal_list({"status": "voting"})')["result"]
    assert [x["id"] for x in out["proposals"]] == [p]
    weak = ok("shell", "bob", expr=f'ops.proposal_finalize(proposal="{p}")')["result"]
    assert not weak["ok"] and "proposal.manage" in weak["error"]
    denied("shell", "dana", expr="1")


@pytest.mark.parametrize("args", [{"code": "ggg.proposal_create(title='Park')"}, {"expr": "ops.proposal_create(title='Park')"}])
def test_in_the_alpha_release_only_a_controller_uses_the_shell(consoles, monkeypatch, args):
    monkeypatch.undo()
    world.person("bob", "admin")
    ok("delegation_grant", "bob", delegate="claude-conn", groups=["admin", "propose"], expires_in=86400)
    refusal = "only a person who controls this realm's canister can use the shell in the alpha release"
    assert denied("shell", "alice", **args) == denied("shell", "bob", **args) == refusal
    assert denied("shell", "claude-conn", on_behalf_of="bob", **args) == refusal
    ok("task_create", "bob", name="park", steps=[{"op": "shell", "args": args}])
    assert ok("task_run", "bob", task="park")["status"] == "failed"
    assert typed("bob", "ggg.proposal_create(title='Park')") == f"Forbidden: {refusal}"
    assert Proposal.count() == 0 and not setup.consoles
    fake_chain.state["controllers"].add("cap")
    fake_chain.state["peers"]["cap"] = None  # a capital: a canister that controls its quarters
    ok("delegation_grant", "ctl", delegate="claude-conn", groups=["admin", "propose"], expires_in=86400)
    assert denied("shell", "cap", **args) == denied("shell", "claude-conn", on_behalf_of="ctl", **args) == refusal
    assert Proposal.count() == 0
    ok("shell", "ctl", **args)
    assert Proposal.count() == 1 and typed("ctl", "print(1 + 1)") == "2\n"


@pytest.fixture
def consoles(monkeypatch):
    """The world, with the shell open to whoever holds ``shell.execute``: alice and bob, and no console used yet."""
    monkeypatch.setattr(setup, "ALPHA_RELEASE", False)
    setup.consoles.clear()
    setup.roots.clear()
    world.build()
    world.profile("console", "shell.execute")
    for who in ("alice", "bob"):
        world.person(who, "member", "console")


def typed(who, code):
    """What the terminal shows ``who`` for ``code``, each wait for another canister answered at once."""
    fake_chain.state["caller"] = who
    gen = setup.terminal(code)
    try:
        while True:
            next(gen)
    except StopIteration as done:
        return done.value


def test_a_console_runs_python_as_its_user_and_shows_what_it_prints(consoles):
    assert typed("alice", "1 + 1") == "2\n" and typed("alice", "None") == ""
    out = typed("alice", "for t in ('Park', 'Bridge'):\n    print(ggg.proposal_create(title=t)['proposal'], t, sep=': ')")
    assert [line.split(": ")[1] for line in out.splitlines()] == ["Park", "Bridge"]
    assert {(e.user, e.by, e.origin) for e in rows(Event) if e.op == "proposal_create"} == {("alice", "alice", "shell")}
    assert typed("bob", "len(ggg.proposal_list()['proposals'])") == "2\n"


def test_a_console_says_why_a_call_is_refused_and_code_can_catch_it(consoles):
    assert typed("bob", "ggg.department_create(department='Parks')") == "Forbidden: department_create needs org.create\n"
    assert Department["Parks"] is None
    assert typed("bob", "try:\n    ggg.department_create(department='Parks')\nexcept Refused as e:\n    print('no')") == "no\n"
    assert typed("bob", "x = 1\n1 / 0") == "ZeroDivisionError: division by zero (line 2)\n"
    assert typed("bob", "x = (").startswith("SyntaxError")


def test_a_console_keeps_the_plain_values_of_its_own_user(consoles):
    typed("alice", "seen, _hidden = {'n': [1, 2.5, None, True, -3], 'who': 'Zoë'}, 1\nf = lambda: 1\nggg = 3")
    assert typed("alice", "seen['n'][4], seen['who']") == "(-3, 'Zoë')\n"
    for name in ("_hidden", "f"):
        assert typed("alice", name).startswith("NameError")
    assert typed("alice", "len(ggg.proposal_list()['proposals'])") == "0\n"
    assert typed("bob", "seen").startswith("NameError")
    typed("alice", "loop = []\nloop.append(loop)")
    assert typed("alice", "loop").startswith("NameError")


def test_a_console_drops_values_too_long_to_keep_and_the_consoles_used_longest_ago(consoles, monkeypatch):
    assert "none is kept" in typed("alice", f"x = 'a' * {setup.KEPT_MAX}")
    assert typed("alice", "x").startswith("NameError")
    monkeypatch.setattr(setup, "CONSOLES_MAX", 1)
    typed("alice", "x = 1")
    typed("bob", "x = 2")
    assert typed("alice", "x").startswith("NameError") and len(setup.consoles) == 1


@pytest.mark.parametrize("who", ["dana", fake_chain.ANONYMOUS])
def test_a_terminal_refuses_whoever_does_not_hold_the_console(consoles, who):
    shown = typed(who, "ggg.proposal_create(title='Park')")
    assert shown in ("Forbidden: shell needs shell.execute", "Unauthenticated: sign in first")
    assert Proposal.count() == 0 and not setup.consoles


@pytest.mark.parametrize("name, args, refusal", [
    ("role_revoke", {"profile": "console"}, "Forbidden: shell needs shell.execute"),
    ("user_set_status", {"status": "suspended", "reason": "debt"}, "Forbidden: shell needs shell.execute"),
    ("user_set_status", {"status": "banned", "reason": "fraud"}, "Forbidden: shell: alice is banned")])
def test_a_terminal_refuses_whoever_no_longer_holds_the_console_and_their_delegate(consoles, name, args, refusal):
    ok("delegation_grant", "alice", delegate="claude-conn", groups=["admin"], expires_in=86400)
    assert ok("shell", "claude-conn", on_behalf_of="alice", code="1 + 1")["output"] == typed("alice", "1 + 1") == "2\n"
    ok(name, "ctl", user="alice", **args)
    assert typed("alice", "ggg.proposal_create(title='Park')").startswith(refusal)
    denied("shell", "claude-conn", on_behalf_of="alice", code="ggg.proposal_create(title='Park')")
    assert Proposal.count() == 0


def test_a_power_of_attorney_opens_a_console_only_for_the_delegate_it_names(consoles):
    ok("delegation_grant", "alice", delegate="claude-conn", groups=["admin"], expires_in=86400)
    for who in ("bob", "dana"):
        assert "no active power of attorney from alice" in denied("shell", who, on_behalf_of="alice", code="1 + 1")
    assert not setup.consoles


def test_a_controllers_terminal_is_root_and_keeps_its_names(consoles):
    assert typed("ctl", "from ggg import User\nprint(User['alice'].id)") == "alice\n"
    assert typed("ctl", "print(User.count() > 1)\n1 / 0").startswith("True\nTraceback")
    assert typed("ctl", "print(ic is not None)") == "True\n" and not setup.consoles


def test_the_audit_log_names_a_console_call_without_its_code_or_output(consoles):
    typed("alice", "print('my private note')")
    [event] = [e for e in rows(Event) if e.op == "shell"]
    assert event.user == "alice" and "note" not in json.dumps([event.args, event.result])


def test_a_delegates_console_is_not_the_members(consoles):
    ok("delegation_grant", "alice", delegate="claude-conn", groups=["admin", "vote"], expires_in=86400)
    typed("alice", "secret = 1")
    out = ok("shell", "claude-conn", on_behalf_of="alice", code="secret")["output"]
    assert out.startswith("NameError")
    refused = ok("shell", "claude-conn", on_behalf_of="alice", code="ggg.proposal_create(title='Park')")["output"]
    assert refused.startswith("Forbidden") and "does not cover" in refused and Proposal.count() == 0


@pytest.fixture
def waits(consoles, monkeypatch):
    """An operation that waits for another canister, with what it did."""
    did = []

    def look(c, args):
        did.append(("asked", c.user))
        answer = yield "future"
        did.append(("answered", answer))
        return {"n": len(did)}
    monkeypatch.setitem(op.OPS, "look", {**op.ops()["shell"], "fn": look})
    return did


def test_a_console_waits_for_another_canister_and_runs_no_operation_twice(waits):
    code = "p = ggg.proposal_create(title='Park')['proposal']\nprint(ggg.look()['n'], ggg.look()['n'], p)"
    p = typed("alice", code).split()
    assert p[:2] == ["2", "4"] and Proposal.count() == 1 and Proposal[p[2]].title == "Park"
    assert waits == [("asked", "alice"), ("answered", None)] * 2


def test_code_that_hides_the_wait_does_nothing_until_it_is_answered(waits):
    code = "try:\n    n = ggg.look()['n']\nexcept Exception:\n    n = 0\nggg.proposal_create(title=str(n))"
    typed("alice", code)
    assert [p.title for p in rows(Proposal)] == ["2"]


def test_a_console_refuses_more_calls_after_too_many_waits_and_keeps_what_it_has(waits):
    shown = typed("alice", "n = 0\nwhile True:\n    ggg.look()\n    n += 1\n    print(n)")
    assert shown.splitlines()[-2] == str(setup.WAITS_MAX) and len(waits) == 2 * setup.WAITS_MAX
    assert shown.splitlines()[-1].startswith(f"Unavailable: this code has waited for other canisters {setup.WAITS_MAX}")
    assert typed("alice", "n") == f"{setup.WAITS_MAX}\n" and len([e for e in rows(Event) if e.op == "shell"]) == 2


def test_what_a_console_waited_for_is_committed_before_the_rest_runs(waits, monkeypatch):
    committed = []
    monkeypatch.setattr(fake_chain, "own_hook_effects", lambda effects: iter(committed.append((effects, len(waits))) or ()))
    typed("alice", "ggg.look()\nggg.look()")
    assert committed == [("[]", 2), ("[]", 4)]


def test_a_console_whose_commit_is_rejected_runs_nothing_more_and_says_what_is_done(waits, monkeypatch):
    def rejected(effects):
        raise Exception("the canister is stopping")
        yield
    monkeypatch.setattr(fake_chain, "own_hook_effects", rejected)
    shown = typed("alice", "ggg.look()\nggg.proposal_create(title='Park')")
    assert shown == ("Unavailable: the rest of the code did not run: the canister is stopping. These calls are done, so do not "
                     "send them again: look (1)")
    assert len(waits) == 2 and Proposal.count() == 0


def test_code_that_fails_after_a_wait_says_which_calls_are_done(waits):
    code = "ggg.look()\nggg.look()\nclass Bad(Exception):\n    def __str__(self): raise ValueError('no text')\nraise Bad"
    with pytest.raises(fake_chain.Trap, match=r"no text. These calls are done, so do not send them again: look \(2\)"):
        typed("alice", code)


def test_an_expression_that_hides_a_wait_traps(waits):
    with pytest.raises(fake_chain.Trap, match="look waits for another canister, which expr cannot do: use code"):
        call("shell", "alice", expr="ops.look()")


def test_only_a_persons_own_call_runs_code(consoles):
    typed("alice", "mine = 1")
    assert "a console runs code for the person who sends it" in typed("alice", "ggg.shell(code='mine')")
    assert typed("alice", "ggg.shell(expr='1 + 1')['result']") == "2\n"
    for origin in ("task", "replay", "extension", "codex", "confirmed"):
        reply = json.loads(op.run(op.dispatch("shell", '{"code": "mine"}', origin=origin, signer="alice", declared=("shell",))))
        assert not reply["ok"] and "output" not in reply


def test_a_console_survives_what_its_code_leaves_and_raises(consoles):
    for code in ("x = 10**5000", "x = [[0] * 30_000]", "globals()[1] = 1", "x = float('nan')", "x = {1: 2}", f"x = 'a' * {setup.KEPT_MAX}", "x = '\\ud800'", "import sys\nsys.exit(3)"):
        typed("alice", code)
        assert typed("alice", "1 + 1") == "2\n", code
    assert typed("alice", "raise SystemExit('bye')") == "SystemExit: bye\n"
    assert typed("alice", "print('a\\ud800b')") == "a?b\n"
    for broken in ('{"print": 1, "ggg": 1}', '{"__builtins__": 1}', "1"):
        setup.consoles["alice alice"] = broken
        typed("alice", "0")
        assert typed("alice", "print(len(ggg.proposal_list()['proposals']))") == "0\n"


def test_a_console_cuts_an_output_too_long_for_a_reply(consoles):
    shown = typed("alice", "print('\\U0001f600' * 1_000_000)")
    assert shown.endswith(f"(the output is longer than {setup.OUTPUT_MAX} characters: the rest is not shown)\n")
    assert len(json.dumps(shown)) < 2 * 1024 * 1024


def test_code_that_does_not_repeat_itself_traps(waits, monkeypatch):
    run, times = setup.sandbox.execute, []

    def changing(source, fn, kwargs, rpc, allowed):
        times.append(1)
        return run(source, fn, {**kwargs, "code": f"ggg.proposal_create(title='{len(times)}')\nggg.look()"}, rpc, allowed)
    monkeypatch.setattr(setup.sandbox, "execute", changing)
    with pytest.raises(fake_chain.Trap, match="did not repeat the calls"):
        typed("alice", "anything")


def test_a_test_flag_is_kept_under_the_name_the_shell_reads(test_build):
    """The CLI, the descriptors and the installer name a flag without ``test_mode_``; the shell reads it with."""
    world.build()
    Realm["1"].network = "local"
    ok("realm_configure", "ctl", test_mode=True, test_flags={
        "ii_bypass": True, "test_mode_skip_terms": True, "demo_notice_body": {"en": "Hello"}})
    assert Realm["1"].test_flags == {"test_mode_ii_bypass": True, "test_mode_skip_terms": True,
                                     "demo_notice_body": {"en": "Hello"}}


def test_a_realm_configured_with_the_bare_names_has_them_renamed_when_it_starts():
    world.build()
    Realm["1"].test_flags = {"ii_bypass": False, "user_self_registration": False}
    setup.start()
    assert Realm["1"].test_flags == {"test_mode_ii_bypass": False, "test_mode_user_self_registration": False}
    setup.start()  # nothing left to rename
    assert Realm["1"].test_flags == {"test_mode_ii_bypass": False, "test_mode_user_self_registration": False}



# ---- the root department's policy is somebody's decision before the launch


def ready_to_launch():
    """A realm in setup with a name and a quorum: all it lacks to launch is a decision on the root's policy."""
    world.build()
    ok("setup_step", "ctl", step="install", network="ic", founder="frank")
    ok("setup_step", "frank", step="realm", name="Agora")
    ok("governance_update", "frank", voting_quorum=world.QUORUM)


def test_a_realm_whose_root_policy_nobody_has_decided_does_not_launch_and_says_what_the_choice_means():
    ready_to_launch()
    state = ok("setup_state", "frank")["root_policy"]
    assert state == {"department": "Administration", "policy": {"m": 1, "n": 1, "quorum": 0, "veto": []},
                     "decided": False, "chosen_by": "", "shown": "1 of 1",
                     "realm_rule": {"threshold": 50 * PERCENT, "words": "more than 50 % of the votes cast"},
                     "by_one": True, "officer": ""}
    refused = call("setup_launch", "frank")
    assert refused["kind"] == "conflict" and "nobody has decided how Administration" in refused["error"]
    assert "one officer who holds a permission acts alone for the whole realm" in refused["error"]
    assert Realm["1"].status == "setup"


def test_the_wizard_reads_the_root_policy_in_the_words_a_notice_uses():
    ready_to_launch()
    ok("department_set_policy", "frank", department="Administration", m=1, n=1, threshold_of="cast")
    state = ok("setup_state", "frank")["root_policy"]
    assert (state["shown"], state["decided"], state["chosen_by"]) == ("a majority of the votes cast", True, "governance")


def test_a_root_that_votes_is_decided_by_the_realm_wide_rule_which_the_wizard_reads_in_words():
    ready_to_launch()
    ok("governance_update", "frank", voting_threshold=2 * ONE // 3)
    ok("department_set_policy", "frank", department="Administration", m=2, n=3)
    state = ok("setup_state", "frank")["root_policy"]
    assert state["shown"] == "2 of 3"  # the policy's words: a vote, but not the rule that decides it
    assert state["realm_rule"] == {"threshold": 2 * ONE // 3, "words": "more than 66.7 % of the votes cast"}


def test_a_founder_who_decides_one_of_one_launches():
    ready_to_launch()
    ok("department_set_policy", "frank", department="Administration", m=1, n=1)  # the founder holds org.set_policy
    ok("role_assign", "ctl", user="frank", profile="admin")  # the host makes the founder its administrator, as GaaS does
    state = ok("setup_state", "frank")["root_policy"]
    assert state["decided"] and (state["by_one"], state["officer"]) == (True, "frank")
    assert ok("setup_launch", "frank")["status"] == "alpha"
    assert "empty_root" not in setup.draft()


def test_a_controller_that_founds_the_realm_is_refused_a_role_assign_on_itself_in_setup():
    """`realms local start` names the local identity, which controls the canisters, the founder unless --founder names
    another: the realm refuses it the admin profile, in setup as after it, and gives it to somebody else. The CLI's
    stand-in realm (cli/tests/test_local_setup_launch.py) refuses the same."""
    world.build()
    ok("setup_step", "ctl", step="install", network="local", founder="ctl")
    refused = call("role_assign", "ctl", user="ctl", profile="admin")
    assert refused["ok"] is False and refused["error"] == "role_assign: you are a party to this matter"
    assert Realm["1"].status == "setup"
    ok("role_assign", "ctl", user="alice", profile="admin")


def one_officer_nobody_holds():
    """Ready to launch with a root that decides by one officer, and nobody but the controller holds a seat in it or
    what would let them fill it or change how it decides."""
    ready_to_launch()
    ok("department_set_policy", "frank", department="Administration", m=1, n=1)
    Department["Administration"].permissions = []  # the root's own permissions: none, so only "all" would do


def test_a_root_that_decides_by_one_officer_nobody_holds_does_not_launch_and_says_the_ways_out():
    one_officer_nobody_holds()
    assert ok("setup_state", "frank")["root_policy"]["officer"] == ""
    refused = call("setup_launch", "frank")
    assert refused["kind"] == "conflict"
    assert "after the launch no single officer could fill Administration" in refused["error"]
    for way in ("Seat an officer who holds one of them", "role_assign", "threshold_of cast", "empty_root true",
                "only a vote of all members could fill the root or change how it decides"):
        assert way in refused["error"], way
    assert Realm["1"].status == "setup"
    # The founder's setup profile holds org.set_policy, but the launch ends it: it does not count
    assert "org.set_policy" in auth.permissions("frank")


def test_with_empty_root_it_launches_and_the_audit_log_and_the_setup_record_keep_it():
    one_officer_nobody_holds()
    out = ok("setup_launch", "frank", empty_root=True)
    assert (out["status"], out["empty_root"]) == ("alpha", True)
    assert setup.draft()["empty_root"] is True
    from ggg import Event
    event = Event[str(Event.max_id())]
    assert (event.op, event.args, event.result.get("empty_root")) == ("setup_launch", {"empty_root": True}, True)
    # No single member fills the root or changes how it decides: the founder, a member now, is refused both, and a
    # call that the root decides becomes a vote of all members
    assert call("role_assign", "frank", user="frank", profile="admin")["ok"] is False
    filed = call("department_set_policy", "frank", department="Administration", m=1, n=1, threshold_of="cast")
    assert filed.get("requires_vote") or filed["ok"] is False


def test_empty_root_is_true_or_false():
    one_officer_nobody_holds()
    for value in ("yes", 1, None):
        reply = call("setup_launch", "frank", empty_root=value)
        assert reply["ok"] is False and "empty_root is true or false" in reply["error"], value


@pytest.mark.parametrize("who", ["seat", "admin profile", "direct grant", "position profile", "root's own permission"])
def test_somebody_who_could_fill_the_root_or_change_how_it_decides_lets_it_launch(who):
    one_officer_nobody_holds()
    root = Department["Administration"]
    if who == "seat":  # a seat whose profile appoints
        world.seat("administration.officer", "alice", root, "org.appoint")
    elif who == "admin profile":
        ok("role_assign", "ctl", user="alice", profile="admin")
    elif who == "direct grant":
        User["alice"].permissions = [Permission["org.set_policy"] or Permission(id="org.set_policy")]
    elif who == "position profile":  # a profile of one of the root's positions, given without the seat
        pos = world.seat("administration.clerk", "bob", root, "org.appoint").position
        Appointment["administration.clerk:bob"].status = "ended"
        User["alice"].profiles = list(User["alice"].profiles) + [pos.profile]
    else:  # a seat with no profile, in a root whose own permissions set its policy: the seat gives them
        world.seat("administration.officer", "alice", root)
        root.permissions = [Permission["org.set_policy"] or Permission(id="org.set_policy")]
    assert ok("setup_state", "frank")["root_policy"]["officer"] == "alice"
    out = ok("setup_launch", "frank")
    assert out["status"] == "alpha" and "empty_root" not in out


@pytest.mark.parametrize("who", ["seat with nothing", "direct grant of a lesser permission", "member profile"])
def test_somebody_who_could_neither_fill_the_root_nor_change_how_it_decides_counts_for_nobody(who):
    """Each of these acts for the root in something at most, and could neither appoint to it nor set its policy."""
    one_officer_nobody_holds()
    root = Department["Administration"]
    if who == "seat with nothing":  # a seat with no profile, in a root with no permissions of its own
        world.seat("administration.officer", "alice", root)
    elif who == "direct grant of a lesser permission":  # the root holds user.view, and so does alice
        root.permissions = [Permission["user.view"] or Permission(id="user.view")]
        User["alice"].permissions = [Permission["user.view"]]
    else:  # a root position with the member profile: every member would count
        pos = world.seat("administration.greeter", "bob", root).position
        pos.profile = UserProfile["member"]
    assert ok("setup_state", "frank")["root_policy"]["officer"] == ""
    assert "no single officer could fill" in call("setup_launch", "frank")["error"]


def test_a_controller_with_the_admin_profile_is_nobody_who_can_act():
    one_officer_nobody_holds()
    controller = User["ctl"] or User(id="ctl")
    controller.profiles = list(controller.profiles) + [UserProfile["admin"]]
    assert ok("setup_state", "frank")["root_policy"]["officer"] == ""
    assert "no single officer could fill" in call("setup_launch", "frank")["error"]


def test_a_suspended_or_banned_holder_is_nobody_who_can_act():
    one_officer_nobody_holds()
    root = Department["Administration"]
    world.seat("administration.officer", "alice", root, "org.appoint")
    ok("user_set_status", "ctl", user="alice", status="suspended")
    assert ok("setup_state", "frank")["root_policy"]["officer"] == ""
    assert "no single officer could fill" in call("setup_launch", "frank")["error"]
    ok("user_set_status", "ctl", user="alice", status="active")
    assert ok("setup_state", "frank")["root_policy"]["officer"] == "alice"
    ok("user_set_status", "ctl", user="alice", status="banned")
    assert ok("setup_state", "frank")["root_policy"]["officer"] == ""


def test_a_root_that_votes_launches_without_an_officer():
    ready_to_launch()
    ok("department_set_policy", "frank", department="Administration", m=1, n=1, threshold_of="cast")
    state = ok("setup_state", "frank")["root_policy"]
    assert (state["by_one"], state["officer"]) == (False, "")
    assert ok("setup_launch", "frank")["status"] == "alpha"


def test_a_founder_who_decides_a_vote_sets_it_without_one_and_launches_with_it():
    ready_to_launch()
    ok("department_set_policy", "frank", department="Administration", m=2, n=3)
    assert Department["Administration"].policy["m"] == 2  # set at once: in setup the root decides without a vote
    assert ok("setup_launch", "frank")["status"] == "alpha"
    assert ok("department_set_policy", "ctl", department="Administration", m=1, n=1)["requires_vote"]


def test_a_realm_launched_before_the_launch_asked_runs_on_and_realm_monitor_notes_its_root_policy():
    world.build()
    Realm["1"].status = "alpha"
    assert any("nobody has decided how Administration decides" in n for n in ok("realm_monitor", "ctl")["notes"])
    assert ok("proposal_create", "alice", title="Parks")["proposal"]
    ok("department_set_policy", "ctl", department="Administration", m=1, n=1)
    assert not any("Administration" in n for n in ok("realm_monitor", "ctl")["notes"])


@pytest.mark.parametrize("status, stored, given", [
    ("setup", setup.EARLIER_FOUNDER, setup.PROFILES["founder"]),  # the earlier release's founder profile, in setup
    ("setup", ["realm.configure"], ["realm.configure"]),  # one the realm changed stays
    ("alpha", setup.EARLIER_FOUNDER, setup.EARLIER_FOUNDER),  # a launched realm's founder profile is held by nobody
])
def test_a_realm_in_setup_gets_the_founder_profile_that_decides_the_root_policy(status, stored, given):
    from ggg import UserProfile

    world.build()
    Realm["1"].status = status
    UserProfile["founder"].allowed_to = list(stored)
    setup.start()
    assert list(UserProfile["founder"].allowed_to) == list(given)


@pytest.mark.parametrize("step, values, needs", [
    ("branding", {"primary_color": "#000000"}, "realm.configure.branding"),
    ("tokens", {"accounting_currency": "FAKE"}, "realm.configure.tokens"),
    ("infrastructure", {"marketplace_canister_id": "aaaaa-aa"}, "realm.configure.infrastructure"),
    ("trust_policy", {"require_marketplace_approval": False}, "realm.configure.trust_policy"),
])
def test_a_setup_step_needs_the_permission_of_the_operation_that_sets_its_fields(step, values, needs):
    """A holder of realm.configure alone, such as an officer who defines zones during setup, sets the realm's own
    fields and none of the steps the founder's other permissions cover."""
    world.build()
    ok("setup_step", "ctl", step="install", network="ic", founder="frank")
    world.profile("zoning", "realm.configure")
    world.person("zoe", "zoning")
    before = {k: getattr(Realm["1"], k) for k in values}
    refused = call("setup_step", "zoe", step=step, **values)
    assert refused.get("denied") and needs in refused["error"], refused
    assert {k: getattr(Realm["1"], k) for k in values} == before
    ok("setup_step", "zoe", step="realm", name="Agora")
    ok("setup_step", "frank", step=step, **values)


def test_a_setup_step_after_the_launch_calls_no_canister():
    world.build()
    ok("setup_step", "ctl", step="install", network="ic", founder="frank")
    ok("setup_step", "frank", step="realm", name="Agora")
    world.launch("frank")
    before = len(fake_chain.state["calls"])
    refused = call("setup_step", "ctl", step="tokens", accounting_currency="X", token_canister_id="their-ledger")
    assert refused["kind"] == "conflict" and "governed" in refused["error"]
    assert len(fake_chain.state["calls"]) == before
