"""What a member realm spends on the largest vote another realm may list for it, on the real wasm: the reply that lists it
is parsed, listed() checks the vote's size, then sealed() hashes it (federation.freeze) to compare it with the hash it
was published with. Hashing is what costs: a visit hashes new votes up to HASHED_MAX characters, and that, like
parsing the largest reply, must stay well below the instructions a message may spend."""

MESSAGE_LIMIT = 40_000_000_000  # instructions an update message, or a timer, may spend on the IC (with time slicing)
REPLY_LARGEST = 2_000_000  # bytes of the largest reply another canister can send

SETUP = '''
import json
from api import federation, member_realms
base = {"op": "governance_update", "args": {}, "title": ""}
action = {**base, "title": "t" * (member_realms.ACTION_MAX - len(json.dumps(base)))}
start = {"voters": "member_realms", "at_least": {"realms": 55000000, "population": 65000000}, "absent": "no",
         "window": 604800, "note": ""}
rule = {**start, "note": "n" * (member_realms.RULE_MAX - len(json.dumps(start)))}
vote = {"id": "FV-1", "action": action, "rule": rule, "deadline": 2000000000, "status": "open",
        "hash": federation.freeze(action, rule, 2000000000)}
reply = json.dumps({"ok": True, "votes": [vote] * 5, "next": None})
'''
PARTS = {
    "dumps": "json.dumps(vote)",
    "freeze": "federation.freeze(action, rule, 2000000000)",
    "readable": "member_realms.readable(vote)",
    "loads": "json.loads(reply)",
}


def spent(realm, what):
    code = SETUP + f"_spent = ic.performance_counter(0)\n_out = {PARTS[what]}\n_spent = ic.performance_counter(0) - _spent\n"
    out = realm.shell(code + "print(len(json.dumps(vote)), len(reply), bool(_out), _spent)")
    assert "Traceback" not in out, out
    whole, replied, truthy, instructions = out.strip().splitlines()[-1].split()
    return int(whole), int(replied), truthy == "True", int(instructions)


def test_checking_and_hashing_the_largest_vote_a_member_realm_accepts(realm, costs):
    whole, replied, fine, readable = spent(realm, "readable")
    assert fine and whole <= 26_000
    parts = {what: spent(realm, what)[3] for what in ("dumps", "freeze", "loads")}
    costs.report(f"member realms: readable() of the largest vote accepted ({whole} characters)", readable)
    costs.report(f"member realms: json.dumps of that vote ({whole} characters)", parts["dumps"])
    costs.report("member realms: federation.freeze of that vote", parts["freeze"])
    costs.report(f"member realms: json.loads of a reply of 5 of them ({replied} characters)", parts["loads"])
    most = int(realm.shell("from api import member_realms\nprint(member_realms.HASHED_MAX)").strip().splitlines()[-1])
    per_character = parts["freeze"] / whole
    hashed = int(per_character * most)  # the most one visit hashes: member_realms.HASHED_MAX characters
    parsed = int(parts["loads"] / replied * REPLY_LARGEST)
    costs.report(f"member realms: hashing HASHED_MAX ({most:,}) characters, one visit's most", hashed)
    costs.report(f"member realms: json.loads of the largest reply a call brings ({REPLY_LARGEST:,} bytes)", parsed)
    print("COSTS", readable, parts, hashed, parsed)
    assert hashed < MESSAGE_LIMIT // 4 and parsed < MESSAGE_LIMIT // 4
