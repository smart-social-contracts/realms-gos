"""A realm of a few hundred members enters beta under our codices, Agora and Syntropia, on the real wasm.

Both answer ``on_stage_change`` to beta with a membership invoice and a notice for every member who is not an admin
(``realm.bill_members``) and a payroll run for each salaried department; Syntropia also asks every member for their
identity. A legacy codex's hook and all of its effects run in the message that calls it, and ``realm_stage_set`` is
decided by a vote of the whole realm: the message that closes the vote, here its deadline's, runs the hook.

Each realm launches with its codex and enrolls its members in the heap, as ``user_import`` enrolls them (which would
take a vote after the launch). Then a fifth of the members vote yes to enter beta, the quorum the codices declare, and
the week they declare for a vote passes. What a realm of each size gets: the vote concludes, the realm is in beta,
every member has exactly one membership invoice and one notice of it, Syntropia's members one request for their
identity each, and a second try bills nobody again: closing the proposal again is refused, and another vote to enter
beta concludes failed.

``test_one_message_carries_the_stage_change`` measures what the stage change spends in the heap, at three sizes, and
undoes it by trapping: the costs table has each count and how many members one update message (40 B instructions)
bears.
"""

import json
import pathlib

import pytest
from conftest import principal
from network import Network

CODICES = pathlib.Path(__file__).resolve().parents[2] / "codices" / "codices"
LIMIT = 40_000_000_000  # the instructions of one update message
WEEK = 7 * 86400  # the voting window both codices declare
HOUR = 3600
# A long message runs in slices of 2 B instructions, a round each (deterministic time slicing): one that reaches the
# limit takes 20 rounds.
ROUNDS = 50
ENROLLED = 250  # members enrolled per shell message
MEASURED = (100, 200, 300)  # members at which the stage change is measured


def codex_of(name):
    folder = CODICES / name
    return {"manifest": json.loads((folder / "manifest.json").read_text()),
            "source": (folder / "backend" / "hooks.py").read_text()}


@pytest.fixture(scope="module")
def net(wasm_of, people):
    return Network(wasm_of("production"), people)


def launched(net, codex, name):
    """A realm in alpha under ``codex``, its currency DOM registered, with the founder as its only member."""
    realm = net.realm(name, members=(), launch=False)
    assert realm.ok("codex_install", "founder", **codex_of(codex))["init"]["ok"]
    realm.ok("setup_step", "founder", step="tokens", accounting_currency="DOM", accounting_currency_decimals=8)
    realm.ok("token_register", "installer", symbol="DOM", ledger=net.people["installer"], decimals=8, fee=10_000)
    realm.launch(net.people["founder"])
    return realm


ENROLL = '''
from api.members import enroll
for i, who in %(people)r:
    enroll(who, "member " + str(i))
print("enrolled")
'''


def enroll(realm, start, end):
    """Members ``start`` to ``end`` (not included) of ``realm``; returns their principals."""
    people = [principal(f"{realm.name}-member-{i}") for i in range(start, end)]
    for at in range(0, len(people), ENROLLED):
        batch = list(enumerate(people[at:at + ENROLLED], start + at))
        out = realm.shell(ENROLL % {"people": batch})
        assert "enrolled" in out, out
    return people


# The stage change as the vote's message runs its action (api.proposals.run_action), then a trap that undoes it all.
TRIAL = '''
import json
from core.op import call
_start = ic.performance_counter(0)
_out = call("realm_stage_set", {"stage": "beta"}, user=%(founder)r, origin="replay")
ic.trap("TRIAL " + json.dumps({"instructions": ic.performance_counter(0) - _start, "ok": _out.get("ok")}))
'''


def spent_on_the_stage_change(realm):
    """The instructions the stage change spends now, or None when it exceeds the limit of a message."""
    try:
        realm.shell(TRIAL % {"founder": realm.network.people["founder"]})
    except Exception as e:  # noqa: BLE001  the trap that undoes it is how the count comes back
        text = str(e)
        if "TRIAL " not in text:
            assert "instructions for single message execution" in text, text
            return None
        body = text[text.index("TRIAL ") + len("TRIAL "):]
        trial = json.loads(body[:body.rindex("}") + 1])
        assert trial["ok"], trial
        return trial["instructions"]
    raise AssertionError("the trial did not trap")


@pytest.mark.parametrize("codex", ["agora", "syntropia"])
def test_one_message_carries_the_stage_change(net, costs, codex):
    realm = launched(net, codex, f"{codex}-measured")
    spent, have = {}, 0
    for size in MEASURED:
        enroll(realm, have, size)
        have = size
        spent[size] = spent_on_the_stage_change(realm)
        assert spent[size] is not None, f"{codex}: entering beta with {size} members exceeds one message"
        costs.report(f"{codex}: entering beta with {size} members", spent[size])
    low, high = MEASURED[0], MEASURED[-1]
    per_member = (spent[high] - spent[low]) // (high - low)
    costs.report(f"{codex}: entering beta, per member", per_member)
    costs.report(f"{codex}: entering beta, members one message bears", high + (LIMIT - spent[high]) // per_member)


TALLY = '''
import json
from ggg import Invoice, Notification
def tally(cls, keep, key):
    counted, start = {}, 1
    while True:
        rows = cls.load_some(start, 500)
        for row in rows:
            if keep(row):
                counted[key(row)] = counted.get(key(row), 0) + 1
        if len(rows) < 500:
            return counted
        start = int(rows[-1]._id) + 1
print(json.dumps({
    "invoices": tally(Invoice, lambda i: i.reason == "membership", lambda i: i.payer),
    "billing": tally(Notification, lambda n: n.topic == "billing", lambda n: n.recipient),
    "identity": tally(Notification, lambda n: n.topic == "identity", lambda n: n.recipient)}))
'''


def tallies(realm):
    """Per member (``User:<id>``): their membership invoices, billing notices and identity requests."""
    out = realm.shell(TALLY)
    assert "Traceback" not in out, out
    return json.loads(out.strip().splitlines()[-1])


def stage(realm):
    return realm.ok("realm_info", "founder", query=True)["realm"]["status"]


def file_beta(realm):
    return realm.call("proposal_create", {"title": "Enter beta", "action": {"op": "realm_stage_set",
                                                                          "args": {"stage": "beta"}}},
                      sender=realm.network.people["founder"])


def vote_a_fifth(realm, pid, members):
    """The founder and the first of ``members`` vote yes, as many as the quorum of a fifth of the electorate takes."""
    eligible = realm.proposal(pid)["tally"]["eligible"]
    for who in [realm.network.people["founder"], *members][:-(-eligible // 5)]:
        realm.ok("proposal_vote", who, proposal=pid, choice="yes")


def finalize(realm, pid):
    """What closing the proposal again gets: its reply, or the replica's refusal when its message traps."""
    try:
        return realm.call("proposal_finalize", {"proposal": pid}, sender=realm.network.people["ctl"])
    except Exception as e:  # noqa: BLE001
        return {"trapped": str(e)[:300]}


# One message carries the stage change of about 490 members under Agora 1.1.0 and about 330 under Syntropia 1.3.0
# (test_one_message_carries_the_stage_change): a realm of 600 cannot enter beta yet under either. Its vote is undone
# as a whole, and can be withdrawn. Strict: the mark goes once the codices bill in pages.
TOO_MANY = pytest.mark.xfail(strict=True, reason="one message carries the stage change of about 490 members under "
                             "Agora and about 330 under Syntropia")


@pytest.mark.parametrize("members", [300, pytest.param(600, marks=TOO_MANY)])
@pytest.mark.parametrize("codex", ["agora", "syntropia"])
def test_the_vote_to_enter_beta_concludes_and_bills_each_member_once(net, codex, members):
    realm = launched(net, codex, f"{codex}-{members}")
    people = enroll(realm, 0, members)
    billed = {f"User:{p}" for p in [net.people["founder"], *people]}  # every member: none is an admin
    filed = file_beta(realm)
    assert filed["ok"], filed
    pid = filed["proposal"]
    vote_a_fifth(realm, pid, people)
    net.wait(WEEK + 1, rounds=ROUNDS)  # the deadline: its timer closes the vote and runs the action

    status = realm.proposal(pid)["status"]
    assert status == "executed", (f"{codex}, {members} members: the vote is {status} after its deadline, the realm in "
                                  f"{stage(realm)} with {len(tallies(realm)['invoices'])} membership invoices; closing "
                                  f"it again: {finalize(realm, pid)}")
    assert stage(realm) == "beta"

    def each_billed_at_most_once():
        counted = tallies(realm)
        assert max(counted["invoices"].values(), default=0) <= 1, "a member has two membership invoices"
        return set(counted["invoices"]) == billed

    net.wait_until(each_billed_at_most_once, step=HOUR, rounds=ROUNDS, limit=48)  # what follows the vote, in two days
    net.wait(2 * 86400, rounds=ROUNDS)  # and nothing more comes after
    counted = tallies(realm)
    assert counted["invoices"] == {m: 1 for m in billed}
    assert counted["billing"] == {m: 1 for m in billed}
    assert counted["identity"] == ({m: 1 for m in billed} if codex == "syntropia" else {})
    health = realm.ok("codex_status", "founder", query=True)
    assert health["healthy"], health["problem"]

    again = finalize(realm, pid)
    assert not again.get("ok") and again.get("kind") == "conflict", again
    refiled = file_beta(realm)
    assert refiled["ok"], refiled
    vote_a_fifth(realm, refiled["proposal"], people)
    net.wait(WEEK + 1, rounds=ROUNDS)
    second = realm.proposal(refiled["proposal"])
    assert second["status"] == "failed" and "cannot enter beta" in second["result"]["error"], second
    assert tallies(realm) == counted
