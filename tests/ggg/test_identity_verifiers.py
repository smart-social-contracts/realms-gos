"""Identity proofs the realm verifies itself, through a verifier it trusts (core.verifiers): ic-passport-proof's
registry, played by a scripted peer. Its replies are written as candid_decode writes them without the types: every
field and case by its number."""

import importlib.util
from pathlib import Path

import fake_chain
import pytest
import world
from core import ic_keys, verifiers
from core import candid
from fake_chain import peer
from ggg import Identity, Realm, VerifierRequest
from kit import call, ok
from sites import Site

REGISTRY = "passport-registry"
VERIFIER = {"issuer": "ic-passport-proof", "protocol": "ic-passport-proof", "canister": REGISTRY,
            "kinds": ["passport"], "scope": "València", "mask": 2, "min_age": 18, "environments": ["production"]}
ALICE_PASSPORT, BOB_PASSPORT = "a1" * 32, "b2" * 32


def h(name):
    return f"{candid.idl_hash(name)}"


def blob(hex_text):
    return 'blob "' + "".join(f"\\{hex_text[i:i + 2]}" for i in range(0, len(hex_text), 2)) + '"'


def info(request, requester=fake_chain.SELF, scope="València"):
    return (f'(opt record {{ {h("request_id")} = {request} : nat64; {h("requester")} = principal "{requester}"; '
            f'{h("scope")} = "{scope}"; {h("min_age")} = 18 : nat8 }})')


def result(request, status="Verified", nullifier=ALICE_PASSPORT, environment="production", age=18):
    verified = (f'opt record {{ {h("request_id")} = {request} : nat64; {h("nullifier")} = {blob(nullifier)}; '
                f'{h("age_over")} = opt ({age} : nat8); {h("expiry_checked")} = false; '
                f'{h("chip_auth")} = variant {{ {h("none_unsupported")} }}; '
                f'{h("environment")} = "{environment}" }}') if status == "Verified" else "null"
    return (f'(opt record {{ {h("request_id")} = {request} : nat64; {h("status")} = variant {{ {h(status)} }}; '
            f'{h("verified")} = {verified}; {h("environment")} = "{environment}" }})')


def registry(**answers):
    """The registry: request numbers from 7, and ``answers`` per request number, as result() replies."""
    made = []

    def create(arg):
        made.append(arg)
        return f'(variant {{ {h("Ok")} = {6 + len(made)} : nat64 }})'

    def answer(arg):
        request = candid.Reader(arg).args()[0]
        return answers.get(str(request), result(request, status="Open"))

    # the requester is whoever calls, as the registry records its caller
    return peer(REGISTRY, create_request=create, request_info=lambda arg: info(candid.Reader(arg).args()[0], fake_chain.SELF),
                result=answer)


def trusting(*verifiers_):
    world.build()
    ok("realm_configure_trust_policy", "ctl", identity_verifiers=list(verifiers_ or [VERIFIER]))


def start(who):
    out = ok("identity_submit", who, kind="passport", issuer="ic-passport-proof", ref="")
    return out["identity"], out["ref"]


def test_a_trusted_verifier_verifies_a_passport_with_no_review():
    trusting()
    reg = registry(**{"7": result(7)})
    i, ref = start("alice")
    assert ref == f"ipp://request?c={REGISTRY}&r=7" and Identity[i].status == "pending"
    (spec,) = reg.sent("create_request")
    assert 'scope = "València"' in spec and "mask = 2 : nat8" in spec and "min_age = 18 : nat8" in spec
    out = ok("identity_submit", "alice", kind="passport", issuer="ic-passport-proof", ref=ref)
    assert out["status"] == "verified" and out["chip_auth"] == "none_unsupported"
    assert (Identity[i].status, Identity[i].subject, Identity[i].verified_at) == ("verified", ALICE_PASSPORT,
                                                                                    fake_chain.now())
    # the member's dashboard reads it from me, which keeps where the proof is and the identifier to the realm
    assert ok("me", "alice")["identities"] == [{"id": i, "kind": "passport", "issuer": "ic-passport-proof",
                                                 "status": "verified"}]
    assert "identities" not in ok("me", "bob") or ok("me", "bob")["identities"] == []


def test_an_unanswered_request_stays_pending_and_one_that_failed_is_rejected():
    trusting()
    registry(**{"8": result(8, status="Failed")})
    i, ref = start("alice")
    assert ok("identity_submit", "alice", kind="passport", issuer="ic-passport-proof", ref=ref)["status"] == "pending"
    j, ref2 = start("alice")
    out = ok("identity_submit", "alice", kind="passport", issuer="ic-passport-proof", ref=ref2)
    assert (out["status"], out["answer"], Identity[j].status, Identity[i].status) == ("rejected", "Failed", "rejected",
                                                                                     "pending")


def test_one_passport_proves_one_member_of_the_realm():
    trusting()
    registry(**{"7": result(7), "8": result(8), "9": result(9, nullifier=BOB_PASSPORT)})
    _, ref = start("alice")
    ok("identity_submit", "alice", kind="passport", issuer="ic-passport-proof", ref=ref)
    i, ref = start("bob")
    refused = call("identity_submit", "bob", kind="passport", issuer="ic-passport-proof", ref=ref)
    assert "another member" in refused["error"] and Identity[i].status == "pending"
    _, ref = start("bob")
    assert ok("identity_submit", "bob", kind="passport", issuer="ic-passport-proof", ref=ref)["status"] == "verified"


def test_an_answer_counts_only_for_the_member_and_the_request_the_realm_made():
    trusting()
    reg = registry(**{"7": result(7)})
    _, ref = start("alice")
    assert "no pending" in call("identity_submit", "bob", kind="passport", issuer="ic-passport-proof", ref=ref)["error"]
    other = f"ipp://request?c={REGISTRY}&r=99"
    assert "no pending" in call("identity_submit", "alice", kind="passport", issuer="ic-passport-proof",
                                ref=other)["error"]
    reg.answer("request_info", info(7, requester="someone-else"))
    assert "not one this realm made" in call("identity_submit", "alice", kind="passport", issuer="ic-passport-proof",
                                              ref=ref)["error"]
    reg.answer("request_info", info(7, scope="Elsewhere"))
    assert "not one this realm made" in call("identity_submit", "alice", kind="passport", issuer="ic-passport-proof",
                                              ref=ref)["error"]


def test_an_answer_below_the_age_or_from_a_test_registry_is_refused(monkeypatch):
    trusting({**VERIFIER, "environments": ["production", "test"]})
    registry(**{"7": result(7, age=16), "8": result(8, environment="test")})
    _, young = start("alice")
    assert "at least 18" in call("identity_submit", "alice", kind="passport", issuer="ic-passport-proof",
                                 ref=young)["error"]
    i, ref = start("alice")
    assert "'test' environment" in call("identity_submit", "alice", kind="passport", issuer="ic-passport-proof",
                                        ref=ref)["error"]
    monkeypatch.setattr(verifiers.build_variant, "test_flags_allowed", lambda network, can: True)
    assert ok("identity_submit", "alice", kind="passport", issuer="ic-passport-proof", ref=ref)["status"] == "verified"


def test_an_issuer_the_realm_does_not_trust_waits_for_a_review():
    trusting()
    reg = registry()
    out = ok("identity_submit", "alice", kind="passport", issuer="ES", ref="vault:alice-passport")
    assert Identity[out["identity"]].status == "pending" and reg.calls == []
    out = ok("identity_submit", "alice", kind="email", issuer="ic-passport-proof", ref="vault:alice-mail")
    assert Identity[out["identity"]].status == "pending" and reg.calls == []


@pytest.mark.parametrize("bad, says", [
    ({**VERIFIER, "protocol": "rarime"}, "the protocols are"),
    ({k: v for k, v in VERIFIER.items() if k != "scope"}, "lacks scope"),
    ({**VERIFIER, "canister": "not a principal"}, "no principal"),
    ({**VERIFIER, "environments": ["staging"]}, "the environments are"),
    ({**VERIFIER, "mask": 300}, "mask is a number"),
])
def test_the_realm_refuses_a_verifier_it_cannot_use(bad, says):
    world.build()
    assert says in call("realm_configure_trust_policy", "ctl", identity_verifiers=[bad])["error"]
    assert says_twice() in call("realm_configure_trust_policy", "ctl", identity_verifiers=[VERIFIER, VERIFIER])["error"]


def says_twice():
    return "listed twice"


# ---- A realm with quarters: the capital is the realm's one requester, and the quarters keep the identities

def federation(network="", verifier=VERIFIER):
    """A capital installed on ``network`` that trusts ``verifier``, and two quarters, installed with no network as
    Casals builds them, that took its settings at their first sync."""
    capital_site = Site("capital")
    quarters_ = Site("north", capital_site), Site("south", capital_site)
    for q in quarters_:
        capital_site.register(q)
    with capital_site.here():
        Realm["1"].identity_verifiers, Realm["1"].network = [verifier], network
    for q in quarters_:
        assert q.catch_up() == ""
    return (capital_site, *quarters_)


def test_a_quarter_s_member_is_verified_through_the_capital_and_the_identity_stays_in_the_quarter():
    capital_site, north, south = federation()
    reg = registry(**{"7": result(7), "8": result(8, nullifier=BOB_PASSPORT)})
    with north.here():
        assert Realm["1"].identity_verifiers == [VERIFIER]
        i, ref = start("alice")
        assert ref == f"ipp://request?c={REGISTRY}&r=7"
        # the registry names its caller as the requester: only the capital's call passes the quarter's check
        out = ok("identity_submit", "alice", kind="passport", issuer="ic-passport-proof", ref=ref)
        assert (out["status"], Identity[i].subject) == ("verified", ALICE_PASSPORT)
    with south.here():
        j, ref = start("bob")
        assert ok("identity_submit", "bob", kind="passport", issuer="ic-passport-proof", ref=ref)["status"] == "verified"
    (spec_north, spec_south) = reg.sent("create_request")
    assert spec_north.split("expires_at_ns")[0] == spec_south.split("expires_at_ns")[0]  # one scope for the realm
    with capital_site.here():
        assert (VerifierRequest[f"{REGISTRY}:7"].quarter, VerifierRequest[f"{REGISTRY}:8"].quarter) == ("north", "south")
        assert not list(verifiers.verified_by("ic-passport-proof"))  # the capital keeps no one's identity


def test_only_the_quarter_a_request_was_made_for_reads_its_answer():
    capital_site, north, south = federation()
    registry(**{"7": result(7)})
    with north.here():
        start("alice")
    with capital_site.here():
        asked = {"issuer": "ic-passport-proof", "kind": "passport", "request": 7}
        assert "not made for quarter south" in call("quarter_identity_answer", "south", **asked)["error"]
        assert "not made for quarter" in call("quarter_identity_answer", "north", **{**asked, "request": 8})["error"]
        assert ok("quarter_identity_answer", "north", **asked)["result"]
        # a member is no quarter: the relay is for the quarters' canisters
        assert "error" in call("quarter_identity_request", "alice", issuer="ic-passport-proof", kind="passport")
        assert "trusts no" in call("quarter_identity_request", "north", issuer="ES", kind="passport")["error"]
    with north.here():  # a quarter asks for no one
        assert "its capital does" in call("quarter_identity_request", "capital", issuer="ic-passport-proof",
                                          kind="passport")["error"]


def test_a_quarter_keeps_the_capital_s_verifiers_and_cannot_change_them_itself():
    capital_site, north, _ = federation()
    with north.here():
        refused = call("realm_configure_trust_policy", "ctl", identity_verifiers=[])
        assert "kept in sync from the capital" in refused.get("error", "")
        assert Realm["1"].identity_verifiers == [VERIFIER]


def variant_test():
    """The realm as built by ``pack_realm_backend.py --variant test``; the checked-in variant is production."""
    source = Path(__file__).parents[2] / "scripts" / "build_variants" / "test.py"
    spec = importlib.util.spec_from_file_location("test_build_variant", source)
    variant = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(variant)
    return variant


def test_a_quarter_runs_on_its_capital_s_network_where_a_test_build_takes_test_proofs(monkeypatch):
    """The local València: quarters Casals built, installed with no network, refused a test registry's answer that the
    capital, on ``local``, takes. A quarter runs on its capital's network, so it takes it too."""
    monkeypatch.setattr(verifiers, "build_variant", variant_test())
    capital_site, north, _ = federation("local", {**VERIFIER, "environments": ["production", "test"]})
    registry(**{"7": result(7, environment="test")})
    with north.here():
        assert (Realm["1"].network, Realm["1"].can_test_mode, ic_keys.key_name()) == ("local", False, "dfx_test_key")
        _, ref = start("alice")
        assert ok("identity_submit", "alice", kind="passport", issuer="ic-passport-proof", ref=ref)["status"] == "verified"


def test_a_quarter_of_a_production_capital_refuses_test_proofs_even_on_a_test_build(monkeypatch):
    monkeypatch.setattr(verifiers, "build_variant", variant_test())
    capital_site, north, _ = federation("ic", {**VERIFIER, "environments": ["production", "test"]})
    registry(**{"7": result(7, environment="test")})
    with north.here():
        assert (Realm["1"].network, ic_keys.key_name()) == ("ic", "key_1")
        _, ref = start("alice")
        assert "'test' environment" in call("identity_submit", "alice", kind="passport", issuer="ic-passport-proof",
                                            ref=ref)["error"]


def test_a_realm_stored_before_identity_verifiers_reads_them_as_a_list_not_as_text():
    """tests/deployed/test_upgrade_chain.py found ``Realm@1.identity_verifiers = '[]'`` on a realm of an earlier build:
    ic-python-db's default for a Json field a stored row lacks is the field's stored text, which Json encodes again.
    Realm.migrate gives each such field its default as data."""
    row = Realm._hydrate("earlier-build", {"name": "Earlier", "__version__": 0})
    assert (row.identity_verifiers, row.languages) == ([], [])


def forged(who, ref):
    """A pending identity ``who`` writes through the path a person reviews: the verifier's issuer, a kind it does not
    verify, and the link of a request the realm made for someone else."""
    return ok("identity_submit", who, kind="passport-copy", issuer="ic-passport-proof", ref=ref)["identity"]


def test_an_answer_counts_only_for_the_identity_the_realm_made_the_request_for():
    trusting()
    registry(**{"7": result(7)})
    i, ref = start("alice")
    forged("mallory", ref)
    refused = call("identity_submit", "mallory", kind="passport", issuer="ic-passport-proof", ref=ref)
    assert "no pending" in refused["error"]
    assert ok("identity_submit", "alice", kind="passport", issuer="ic-passport-proof", ref=ref)["status"] == "verified"
    assert Identity[i].subject == ALICE_PASSPORT
    assert [x.id for x in verifiers.verified_by("ic-passport-proof")] == [i]


def test_a_capital_s_member_never_takes_the_answer_to_a_request_made_for_a_quarter():
    capital_site, north, _ = federation()
    registry(**{"7": result(7)})
    with north.here():
        _, ref = start("alice")
    with capital_site.here():
        world.person("mallory")
        forged("mallory", ref)
        assert "no pending" in call("identity_submit", "mallory", kind="passport", issuer="ic-passport-proof",
                                    ref=ref)["error"]
        assert not list(verifiers.verified_by("ic-passport-proof"))
    with north.here():
        assert ok("identity_submit", "alice", kind="passport", issuer="ic-passport-proof", ref=ref)["status"] == "verified"


def test_a_person_has_at_most_ten_identity_proofs_waiting_at_once():
    trusting()
    registry()
    for n in range(verifiers.PENDING_MAX - 1):
        ok("identity_submit", "alice", kind="registry", issuer="ES", ref=f"vault:{n}")
    _, ref = start("alice")  # the tenth, asked of the verifier
    for refused in (call("identity_submit", "alice", kind="registry", issuer="ES", ref="vault:more"),
                    call("identity_submit", "alice", kind="passport", issuer="ic-passport-proof", ref="")):
        assert refused["kind"] == "conflict" and "at most 10 wait at once" in refused["error"], refused
    assert sum(1 for i in Identity.load_some(1, Identity.max_id()) if i.status == "pending") == verifiers.PENDING_MAX
    assert ok("identity_submit", "alice", kind="passport", issuer="ic-passport-proof", ref=ref)["status"] == "pending"
    ok("identity_review", "ctl", identity=Identity.load_some(1, 1)[0].id, status="rejected")
    ok("identity_submit", "alice", kind="registry", issuer="ES", ref="vault:again")
    assert ok("identity_submit", "bob", kind="registry", issuer="ES", ref="vault:bob")["identity"]
