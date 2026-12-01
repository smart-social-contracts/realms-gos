"""Identity proofs the realm verifies itself, through a verifier it trusts (core.verifiers): ic-passport-proof's
registry, played by a scripted peer. Its replies are written as candid_decode writes them without the types: every
field and case by its number."""

import fake_chain
import pytest
import world
from core import verifiers
from core import candid
from fake_chain import peer
from ggg import Identity
from kit import call, ok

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
        request = candid.number(arg)
        return answers.get(str(request), result(request, status="Open"))

    return peer(REGISTRY, create_request=create, request_info=lambda arg: info(candid.number(arg)), result=answer)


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
