"""Member email (realms-gos#893, api.email) in the packed wasm: the realm's own Cedar engine keeps ``email.deliver``
from every holder of ``all``, and the senders' vetKey is derived for ``email-senders:<epoch>`` on a subnet that holds
the key. tests/ggg/test_email.py has the flows; this checks what only the built canister shows.
"""

import hashlib

import pytest
from conftest import principal
from network import Network
from pocket_ic import SubnetConfig

DAY = 86400
G1_GENERATOR = (  # a valid transport public key: the generator of BLS12-381 G1, compressed
    "97f1d3a73197d7942695638c4fa9ac0fc3688c4f9774b905a14e3a3f171bac586c55e83ff97a1aeffb3af00adb22c6bb")
SENDER = principal("mail-sender")
SENDERS_OPS = (("email_queue", {}, True), ("email_done", {"items": []}, False),
               ("email_sender_key", {"transport_public_key": G1_GENERATOR}, False))


@pytest.fixture(scope="module")
def agora(wasm_of, people):
    net = Network(wasm_of("production"), people, SubnetConfig(application=1, fiduciary=True))
    realm = net.realm("agora", members=("alice",), ic_network="ic")
    realm.govern("email_configure", {"senders": [{"principal": SENDER, "name": "Mail"}]})
    return realm


def refused(realm, op, who, query, **args):
    out = realm.call(op, args, sender=realm.network.people.get(who, who), query=query)
    return not out["ok"]


def test_the_senders_operations_refuse_admins_controllers_the_installer_and_members(agora):
    for who in ("founder", "ctl", "installer", "alice"):
        for op, args, query in SENDERS_OPS:
            assert refused(agora, op, who, query, **args), (op, who)


def test_a_delegate_holding_everything_reaches_no_senders_operation(agora):
    agora.ok("delegation_grant", "founder", delegate=agora.network.people["claude-conn"], groups=["*"],
             expires_in=DAY)
    for op, args, query in SENDERS_OPS:
        assert refused(agora, op, "claude-conn", query, on_behalf_of=agora.network.people["founder"], **args), op


def test_the_sender_reads_the_queue_and_gets_its_key_of_the_epoch(agora):
    before = agora.pic.get_cycles_balance(agora.id)
    out = agora.ok("email_sender_key", SENDER, transport_public_key=G1_GENERATOR)
    cost = before - agora.pic.get_cycles_balance(agora.id)
    print(f"email_sender_key cost the realm {cost:,} cycles, the vetKD derivation included")
    # An encrypted vetKey is two G1 points and a G2 point; the public key one G2 point.
    assert (len(bytes.fromhex(out["encrypted_key"])), len(bytes.fromhex(out["public_key"])), out["epoch"]) == \
        (192, 96, 1)
    assert agora.ok("crypto_public_key", "alice")["public_key"] == out["public_key"]
    assert agora.ok("email_queue", SENDER, query=True)["items"] == []


def test_a_code_proves_an_address_and_a_notice_is_queued_as_its_title_and_link(agora):
    agora.ok("email_set", "alice", for_senders="ab" * 40, own_copy="cd" * 40, epoch=1)
    (item,) = agora.ok("email_queue", SENDER, query=True)["items"]
    code_hash = hashlib.sha256(f"{item['item']}:271828".encode()).hexdigest()
    agora.ok("email_done", SENDER, items=[{"item": item["item"], "status": "sent", "code_hash": code_hash}])
    assert refused(agora, "email_verify", "alice", False, code="000000")
    assert agora.ok("email_verify", "alice", code="271828")["email"]["verified"]
    agora.shell("from api.notifications import notify\n"
                f"notify('User:{agora.network.people['alice']}', 'Vote open', 'The body', '/proposal/P-1', 'vote')")
    (notice,) = agora.ok("email_queue", SENDER, query=True)["notices"]
    assert (notice["title"], notice["link"], notice["for_senders"]) == ("Vote open", "/proposal/P-1", "ab" * 40)
    assert "The body" not in str(notice)
