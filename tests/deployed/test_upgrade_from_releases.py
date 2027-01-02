"""Upgrades to this release from the releases realms run today: v0.8.2 and v0.8.3.

``REALM_RELEASE_WASMS`` names their wasms (each release's ``realm-backend-<tag>.wasm.gz``, unpacked), separated by
``os.pathsep``; the module skips without it. Each realm is seeded through its release's own API: members, an invoice,
a department whose four seats were paid for the running period by that release's payroll (transfers that name no
seat), a codex replaced and reverted to, and a task that runs every hour. It is upgraded over itself first, which
stores its entity schema, so that ic-python-db's schema check runs as on a realm upgraded before; then to this build.

Afterwards every row is there as it was, no Json field reads as text (the fields this release adds included), the
lists members read answer as before, a payroll of the running period pays nobody twice, the task and the restored
codex go on, and a second upgrade changes nothing of it.
"""

import json
import os

import mock_ledger
import pytest
from pic import CONTROLLER, Canister
from test_upgrade_chain import ENTITIES, JSON_AS_TEXT, LISTS, RATE_LIMIT, UNEXPORTED, export, lost, ok, same_in_ggg_json

RELEASES = [w for w in os.environ.get("REALM_RELEASE_WASMS", "").split(os.pathsep) if w]
PERIOD = {"department": "Works", "period": "2026-12"}
HOUR = 3600
# What members and officers read about what this test seeds, beside test_upgrade_chain's lists.
READS = LISTS + (("transfer_list", "ctl", {}), ("task_list", "ctl", {}), ("codex_status", "ctl", {}),
                 ("treasury_view", "ctl", {}))
# The fields v0.8.3 added to rows an earlier release wrote, and what such a row reads for each.
NEW_FIELDS = """import json
from ggg import Codex, Member, Transfer, Treasury
print(json.dumps({
    "Transfer": sorted({(t.seat, t.salary) for t in Transfer.load_some(1, Transfer.max_id())}),
    "Codex": [c.schedules for c in Codex.load_some(1, Codex.max_id())],
    "Treasury": [t.payrolls_done for t in Treasury.load_some(1, max(Treasury.max_id(), 1))] if Treasury.max_id() else [],
    "Member": sorted({m.status_reason for m in Member.load_some(1, Member.max_id())}),
}))"""
EXECUTIONS = "from ggg import TaskExecution\nprint(TaskExecution.count())"
# What realm_export never gives (api.setup.realm_export): their rows are counted instead.
NOT_EXPORTED = ("RealmSecret", "MemberEmail")
COUNTS = "import json, ggg\nprint(json.dumps({n: getattr(ggg, n).count() for n in %r if hasattr(ggg, n)}))" % (NOT_EXPORTED,)


def codex_of(version):
    """A codex that changes nothing in how the realm decides: under dominion or its like, the next install is a vote."""
    return {"manifest": {"id": "house", "version": version, "name": "House", "codex_api_version": 2, "hooks": ["init"]},
            "source": "from ggg_sdk import hook\n\n@hook\ndef init(args):\n    return {}\n"}


def seed(realm, people):
    """A launched realm of three members, an invoice to Alice, the department Works with its fund ROADS and four paid
    seats (Alice holds two, one of each salary), a codex restored after its version 99.0.0 replaced it, and a task that tells
    Alice of each new week every hour. Returns the checksum of the active codex."""
    founder, ctl, alice, bob, mallory = (people[n] for n in ("founder", "ctl", "alice", "bob", "mallory"))
    ok(realm, "setup_step", people["installer"], step="install", network="local", founder=founder)
    ok(realm, "setup_step", founder, step="realm", name="Agora", open_registration=True)
    ok(realm, "setup_step", founder, step="trust_policy", require_marketplace_approval=False)
    ok(realm, "setup_step", founder, step="tokens", accounting_currency="DOM", accounting_currency_decimals=8)
    realm.launch(founder)
    for member in (alice, bob, mallory):
        ok(realm, "realm_join", member)
    ok(realm, "token_register", ctl, symbol="DOM", ledger=mock_ledger.install(realm.pic, 10**12), decimals=8, fee=10)
    ok(realm, "invoice_create", ctl, payer=alice, amount=5_000, symbol="DOM", reason="dues: 2026",
       items=[{"concept": "Membership 2026", "amount": 5_000}])
    ok(realm, "department_create", ctl, department="Works")
    ok(realm, "fund_create", ctl, fund="ROADS", department="Works")
    ok(realm, "position_create", ctl, department="Works", position="works.engineer", headcount=2, salary=4_000)
    ok(realm, "position_create", ctl, department="Works", position="works.clerk", headcount=2, salary=1_000)
    for position, user in (("works.engineer", alice), ("works.engineer", bob), ("works.clerk", mallory),
                           ("works.clerk", alice)):
        ok(realm, "appoint", ctl, position=position, user=user)
    # What the fund received before: the ledger the realm books its deposits from is not part of this test.
    realm.shell("from ggg import Fund\nf = Fund['ROADS']\nf.balances = {**(f.balances or {}), 'DOM': 1_000_000}")
    paid = ok(realm, "payroll_run", ctl, **PERIOD)
    assert paid["seats"] == 4 and {t["status"] for t in paid["transfers"]} == {"completed"}, paid
    first = ok(realm, "codex_install", ctl, **codex_of("1.0.0"))["codex"]
    ok(realm, "codex_install", ctl, **codex_of("99.0.0"))
    assert ok(realm, "codex_revert", ctl)["codex"] == first
    ok(realm, "task_create", ctl, name="weekly-note", steps=[{"op": "notification_send", "wait": 0, "args": {
        "recipient": f"User:{alice}", "title": "Week", "body": "A new week"}}])
    ok(realm, "task_add_schedule", ctl, task="weekly-note", repeat_every=HOUR)
    realm.wait(HOUR + 60)
    return ok(realm, "codex_status", ctl, query=True)["codex"]["checksum"]


def payroll_transfers(realm):
    return [t for t in ok(realm, "transfer_list", CONTROLLER, query=True)["transfers"] if t.get("payroll")]


def upgrade(realm, wasm):
    realm.wait(RATE_LIMIT)
    realm.upgrade(wasm)  # raises if a field was added without a default or a migrate()
    while not ok(realm, "db_convert_indexes", CONTROLLER)["done"]:
        pass


@pytest.fixture(scope="module", params=RELEASES or [None], ids=lambda w: os.path.basename(w or "none"))
def upgraded(request, wasm_of, people):
    """The release's realm, seeded, upgraded over itself and then to this build, with what it held and listed before."""
    if not request.param:
        pytest.skip("REALM_RELEASE_WASMS names no wasm")
    realm = Canister(request.param, installer=people["installer"])
    checksum = seed(realm, people)
    realm.wait(RATE_LIMIT)
    realm.upgrade()  # the release over itself: its schema is stored now
    fields = realm.shell(NEW_FIELDS)
    before = {**snapshot(realm, people, json.loads(realm.shell(ENTITIES))), "transfers": payroll_transfers(realm),
              "fields": json.loads(fields) if fields.startswith("{") else None,  # a release without them answers an error
              "executions": int(realm.shell(EXECUTIONS)), "codex": checksum}
    upgrade(realm, wasm_of("production"))
    return realm, before


def snapshot(realm, people, entities):
    """Every row of ``entities`` (counted, for those the export never gives) and the replies of ``READS``, now."""
    entities = [e for e in entities if e not in NOT_EXPORTED]
    return {"entities": entities, "rows": export(realm, entities), "counts": json.loads(realm.shell(COUNTS)),
            "reads": [ok(realm, op, people.get(who, who), query=True, **args) for op, who, args in READS]}


def as_read_now(op, reply):
    """``reply`` of an earlier release as this one reads the same row. treasury_view gives a token's rounding as the
    decimals legislation counts it in (api.treasury.rounding_of): a token stored without one, as before 0.8.3, counts
    in cents, which an earlier release reported as None. The row keeps None (the export compares it)."""
    if op != "treasury_view":
        return reply
    return {**reply, "tokens": [{**t, "rounding": min(2, t["decimals"])} if t.get("rounding", 0) is None else t
                                for t in reply.get("tokens", [])]}


def kept(realm, people, before):
    """What of the rows and the reads of ``before`` the realm no longer holds as it did."""
    after, changes = export(realm, before["entities"]), []
    counts = json.loads(realm.shell(COUNTS))
    changes += [f"{n}: {c} rows before, {counts.get(n)} after" for n, c in before["counts"].items() if counts.get(n, -1) < c]
    for entity, rows in before["rows"].items():
        if len(after[entity]) < len(rows):
            changes.append(f"{entity}: {len(rows)} rows before, {len(after[entity])} after")
        skipped = UNEXPORTED.get(entity, ())
        for old, new in zip(rows, after[entity]):
            changes += [f"{entity}{line}" for line in lost({k: v for k, v in old.items() if k not in skipped}, new)]
    for (op, who, args), reply in zip(READS, before["reads"]):
        changes += [f"{op}{line}" for line in lost(as_read_now(op, reply), ok(realm, op, people.get(who, who), query=True, **args),
                                                     same=same_in_ggg_json)]
    return changes


def test_every_row_and_every_read_is_kept(upgraded, people):
    realm, before = upgraded
    changes = kept(realm, people, before)
    assert not changes, changes


def test_no_json_field_reads_as_text_and_the_new_fields_read_their_defaults(upgraded):
    realm, before = upgraded
    assert json.loads(realm.shell(JSON_AS_TEXT)) == []
    new = json.loads(realm.shell(NEW_FIELDS))
    if before["fields"]:
        assert new == before["fields"]
        return
    assert new["Transfer"] == [["", 0]]  # the release's payroll named no seat and no salary
    assert all(schedules == {} for schedules in new["Codex"]) and new["Codex"]
    assert all(done == [] for done in new["Treasury"])
    assert new["Member"] == [""]


def test_a_token_of_the_release_is_active_and_keeps_its_ledger(upgraded, people):
    realm, _ = upgraded
    [token] = ok(realm, "treasury_view", people["ctl"], query=True)["tokens"]
    assert (token["id"], token["active"]) == ("DOM", True)
    refused = realm.call("token_register", {"symbol": "DOM", "ledger": realm.id.to_str()}, sender=people["ctl"])
    assert refused["kind"] == "conflict" and f"DOM keeps its ledger, {token['ledger']}," in refused["error"], refused


def test_a_payroll_of_the_running_period_pays_nobody_twice(upgraded, people):
    realm, before = upgraded
    ctl = people["ctl"]
    assert "already ran" in realm.call("payroll_run", PERIOD, sender=ctl)["error"]  # without a limit, as before
    # In batches, each seat the release paid counts as paid, Alice's two included; a seat added since is paid once.
    ok(realm, "position_create", ctl, department="Works", position="works.driver", headcount=1, salary=500)
    ok(realm, "appoint", ctl, position="works.driver", user=people["mallory"])
    first, again = (ok(realm, "payroll_run", ctl, **PERIOD, limit=100) for _ in range(2))
    assert (first["seats"], first["unpaid"], again["seats"], again["unpaid"]) == (1, 0, 0, 0), (first, again)
    transfers = payroll_transfers(realm)
    assert len(transfers) == len(before["transfers"]) + 1
    # GGG 0.3.1's JSON writes money as its digits
    assert [(t["to"], int(t["amount"])) for t in transfers[len(before["transfers"]):]] == [(people["mallory"], 500)]


def test_the_task_runs_on_and_the_restored_codex_stays(upgraded, people):
    realm, before = upgraded
    status = ok(realm, "codex_status", people["ctl"], query=True)
    assert (status["codex"]["checksum"], status["codex"]["version"]) == (before["codex"], "1.0.0")
    runs = int(realm.shell(EXECUTIONS))
    assert runs >= before["executions"]
    realm.wait(HOUR + 60)
    assert int(realm.shell(EXECUTIONS)) > runs  # the hourly schedule fires after the upgrade too


def test_a_second_upgrade_keeps_it_all(upgraded, wasm_of, people):
    realm, before = upgraded
    now = snapshot(realm, people, before["entities"])
    transfers, runs = payroll_transfers(realm), int(realm.shell(EXECUTIONS))
    upgrade(realm, wasm_of("production"))
    changes = kept(realm, people, now)
    assert not changes, changes
    assert payroll_transfers(realm) == transfers
    assert ok(realm, "payroll_run", people["ctl"], **PERIOD, limit=100)["seats"] == 0
    assert json.loads(realm.shell(JSON_AS_TEXT)) == []
    realm.wait(HOUR + 60)
    assert int(realm.shell(EXECUTIONS)) > runs


# A batch of the payroll of January, as an upgrade in the middle of it leaves it: the engineers' two seats booked by
# reserve, as pay_batch books them, Alice's sent (its ledger call went out, and its answer is lost with the upgrade),
# Bob's not yet. Prints their ids.
STOPPED_BATCH = """import json
from api import treasury
from core import chain
from ggg import Fund
note, fund, p = "payroll 2027-01 Works", Fund["ROADS"], treasury.period()
booked = []
for user, sent in ((%r, True), (%r, False)):
    part = {"payroll": note, "seat": f"works.engineer:{user}", "salary": 4_000, "user": user}
    t = treasury.reserve(p, fund, user, "DOM", 4_000, "payroll", f"{note}: {user}", **part)
    if sent:
        t.sent_at = chain.now()
    booked.append(t.id)
print(json.dumps(booked))"""
BOOKS = """import json
from ggg import Fund, Transfer
print(json.dumps({"balance": Fund["ROADS"].balances.get("DOM", 0),
                  "transfers": [[t.id, t.status, t.seat, t.amount] for t in Transfer.load_some(1, Transfer.max_id())
                                if t.payroll == "payroll 2027-01 Works"]}))"""
JANUARY = {"department": "Works", "period": "2027-01"}
IN_FLIGHT = 600  # api.treasury.IN_FLIGHT
FEE = 10  # what token_register set for DOM


def test_a_batch_an_upgrade_stopped_is_taken_up_once_and_pays_no_seat_twice(upgraded, wasm_of, people):
    realm, _ = upgraded
    alice, bob, ctl = people["alice"], people["bob"], people["ctl"]
    realm.wait(RATE_LIMIT)  # first: the upgrade below comes right after the booking, as it would have
    start = json.loads(realm.shell(BOOKS))["balance"]
    sent, unsent = json.loads(realm.shell(STOPPED_BATCH % (alice, bob)))
    realm.upgrade(wasm_of("production"))
    while not ok(realm, "db_convert_indexes", CONTROLLER)["done"]:
        pass

    def books():
        state = json.loads(realm.shell(BOOKS))
        return state["balance"], {t: (status, seat, amount) for t, status, seat, amount in state["transfers"]}

    # Before IN_FLIGHT, an answer may still come: the batch may be running, and neither seat is paid again.
    early = ok(realm, "payroll_run", ctl, **JANUARY, limit=100)
    _, rows = books()
    assert (rows[sent][0], rows[unsent][0]) == ("sending", "sending"), rows
    paid_early = {seat for status, seat, _ in rows.values() if status != "sending"}
    assert early["seats"] == len(paid_early) and not {f"works.engineer:{alice}", f"works.engineer:{bob}"} & paid_early

    # After it, the batch is taken for stopped: the sent one is unconfirmed, as the ledger may have it, and is not paid
    # again; the unsent one is given back, and its seat is paid once.
    realm.wait(IN_FLIGHT + 60)
    late = ok(realm, "payroll_run", ctl, **JANUARY, limit=100)
    again = ok(realm, "payroll_run", ctl, **JANUARY, limit=100)
    balance, rows = books()
    assert (rows[sent][0], rows[unsent][0]) == ("unconfirmed", "failed"), rows
    assert (late["seats"], late["unpaid"], again["seats"], again["unpaid"]) == (1, 0, 0, 0), (late, again)
    assert "sending" not in {status for status, _, _ in rows.values()}, rows
    held = [seat for status, seat, _ in rows.values() if status not in ("failed", "cancelled")]
    assert sorted(held) == sorted(set(held)), rows  # each seat once
    assert held.count(f"works.engineer:{bob}") == 1 and held.count(f"works.engineer:{alice}") == 1
    # The fund's books: what it holds is what it held, less each transfer that stands and its fee.
    assert balance == start - sum(amount + FEE for status, _, amount in rows.values() if status not in ("failed", "cancelled"))
