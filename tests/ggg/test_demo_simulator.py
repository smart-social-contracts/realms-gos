"""The demo_simulator extension (extensions/extensions/demo_simulator) run by the realm as an installed extension: its
backend's source, through extension_call, with the operations its manifest declares and nothing else. It keeps its
settings in its own task, fills this canister with keyless members on that task's schedule, and stops at a quarter's
capacity."""

import base64
import json
from pathlib import Path

import fake_chain
import pytest
import world
from ggg import Department, Extension, Member, Proposal, Realm, Task, User
import runpy

from kit import call, fire_timers, ok, rows

EXT = Path(__file__).resolve().parents[2] / "extensions" / "extensions" / "demo_simulator"
if not (EXT / "backend" / "entry.py").exists():  # a checkout without the extensions submodule
    pytest.skip("the extensions submodule is not checked out", allow_module_level=True)
MANIFEST = json.loads((EXT / "manifest.json").read_text())
PERMS = ("extension.call", "realm.monitor", "task.create", "task.edit", "task.delete", "task.schedule", "user.add")


def installed():
    """Agora, on a test network (a quarter takes 10 members), with the extension installed as extension_install
    leaves it, and ada an administrator who may use it."""
    world.build()
    from ggg import Realm

    Realm["1"].network = "test"
    world.profile("admin", *PERMS)
    world.person("ada", "admin")
    Extension(id="demo_simulator", version=MANIFEST["version"], source=(EXT / "backend" / "entry.py").read_text(),
              operations=MANIFEST["operations"], access={"profiles": MANIFEST["profiles"], "departments": []},
              manifest=MANIFEST)


def sim(function, who="ada", **args):
    out = ok("extension_call", who, extension="demo_simulator", function=function, args=args)
    return out["result"]


def members():
    return Member.count_by("status", "active")


def principal_bytes(text: str) -> bytes:
    """The bytes of a principal's text: base32 of a CRC-32 and the bytes, in groups of five. With no ic-py: CI's ggg
    tests run without it (realms-gos#836's backend check failed on the import)."""
    letters = text.replace("-", "").upper()
    return base64.b32decode(letters + "=" * (-len(letters) % 8))[4:]


def simulated():
    """The users that are simulated members: a 29-byte principal ending in 0x02 whose bytes start with ``rsim``."""
    def made(uid):
        try:
            raw = principal_bytes(uid)
        except Exception:  # noqa: BLE001  a test world's users are named, not principals
            return False
        return len(raw) == 29 and raw[-1] == 2 and raw[:4] == b"rsim"
    return [u for u in User.load_some(1, 1000) if made(u.id)]


def test_the_manifest_declares_a_backend_and_no_host_import():
    # The backend runs in the realm's sandbox (extension_call); the page is mounted in the realm page, not sandboxed.
    assert MANIFEST["backend"] is True and "runtime" not in MANIFEST
    source = (EXT / "backend" / "entry.py").read_text()
    assert not [line for line in source.splitlines() if line.startswith(("import ", "from "))]
    assert sorted(p.name for p in (EXT / "backend").iterdir() if p.suffix == ".py") == ["entry.py"]


def test_a_batch_adds_keyless_members_with_valid_principals_until_the_quarter_is_full():
    installed()
    before = members()
    out = sim("run_once")
    assert out["added"] == 10 - before and out["status"] == "ok" and members() == 10  # a test quarter's capacity
    made = simulated()
    assert len(made) == 10 - before and len({u.id for u in made}) == len(made)
    assert all(" " in u.nickname for u in made)  # a first and a last name
    assert sim("run_once")["status"] == "full" and members() == 10


def test_a_target_above_the_capacity_and_the_batch_size_are_kept():
    installed()
    sim("update_config", batch_size=7, target=30, interval_seconds=2)
    status = sim("get_status")
    assert (status["batch_size"], status["target"], status["interval_seconds"], status["running"]) == (7, 30, 2, False)
    before = members()
    assert sim("run_once")["added"] == 7 and members() == before + 7


def test_the_schedule_runs_batches_until_the_target_then_stops_itself():
    """Left on, a full canister's schedule went on asking every few seconds: on a local network the 30 quarters of
    a demo València froze out of cycles overnight (29 Nov 2026)."""
    installed()
    sim("update_config", batch_size=4, target=25, interval_seconds=3)
    assert sim("toggle", enabled=True)["running"]
    t = Task["demo_simulator"]
    assert t is not None and [s.repeat_every for s in t.schedules] == [3]
    for _ in range(10):  # each firing of the schedule is a batch
        fake_chain.state["now"] += 3
        fire_timers()
        if members() >= 25:
            break
    assert members() == 25
    fake_chain.state["now"] += 3
    fire_timers()  # the batch that finds it full
    assert members() == 25
    status = sim("get_status")
    assert not status["running"] and status["population"] == 25 and status["batch_size"] == 4  # keeps its settings
    assert all(s.disabled for s in Task["demo_simulator"].schedules)
    assert sim("toggle", enabled=True, target=30)["running"]  # started again, it goes on to the new target
    for _ in range(5):
        fake_chain.state["now"] += 3
        fire_timers()
    assert members() == 30 and not sim("get_status")["running"]


def test_on_a_realm_whose_root_department_votes_an_import_is_proposed_once_and_the_schedule_stops():
    """A realm whose root department decides by vote files each user_import as a proposal: a batch adds nobody, says
    so, and cancels the schedule, rather than filing one every few seconds."""
    installed()
    Realm["1"].status = "alpha"  # launched: the root department decides by its policy from now on
    world.policy(Department["Administration"], 2, 2)
    before = members()
    out = sim("run_once")
    assert (out["success"], out["status"], out["added"]) == (False, "proposed", 0)
    assert Proposal[out["proposal"]].status == "voting" and members() == before
    assert sim("import_members", users=[{"user": "aaaaa-aa", "nickname": "Ada"}])["status"] == "proposed"
    assert sim("toggle", enabled=True, batch_size=4, interval_seconds=3)["running"]
    for _ in range(3):  # the schedule's first batch is filed too, and stops it
        fake_chain.state["now"] += 3
        fire_timers()
    assert not sim("get_status")["running"] and members() == before
    assert len([p for p in rows(Proposal) if (p.action or {}).get("op") == "user_import"]) == 3


def test_a_controller_who_is_no_member_starts_the_schedule_and_its_batches_run():
    """A quarter the realm grew has no members and no administrator: its capital, one of its controllers, starts the
    simulator there (quarter_extension_call), and the task's batches run as the capital. Until 28 Nov 2026 the
    extension was "not available" to a principal with no profile, controller or not."""
    installed()
    assert fake_chain.is_controller("ctl") and not (User["ctl"] and User["ctl"].profiles)
    assert sim("toggle", who="ctl", enabled=True, batch_size=4, target=20, interval_seconds=3)["running"]
    for _ in range(10):
        fake_chain.state["now"] += 3
        fire_timers()
        if members() >= 20:
            break
    assert members() == 20


def test_a_member_is_named_by_the_canister_the_seed_and_the_population_when_added():
    installed()
    sim("update_config", batch_size=3, seed=7, target=30)
    before = members()
    sim("run_once")
    entry = runpy.run_path(str(EXT / "backend" / "entry.py"))
    expected = {entry["simulated"](fake_chain.SELF, 7, before + i) for i in range(3)}
    assert {u.id for u in simulated()} == expected


def test_only_an_administrator_uses_it_and_it_calls_only_what_it_declares():
    installed()
    world.person("bob")
    assert "not available to you" in call("extension_call", "bob", extension="demo_simulator",
                                          function="get_status", args={})["error"]
    assert "proposal_create" not in MANIFEST["operations"] and "user_add" not in MANIFEST["operations"]


def keyed(n, start=0):
    """Rows as geister's roster gives them: principals made from public keys (here, made-up 29-byte ones that do not
    start with ``rsim``), with a first and a last name."""
    out = []
    for i in range(start, start + n):
        raw = b"key" + i.to_bytes(8, "big") + bytes(17) + b"\x02"
        text = base64.b32encode(fake_crc(raw) + raw).decode().lower().rstrip("=")
        out.append({"user": "-".join(text[j:j + 5] for j in range(0, len(text), 5)), "nickname": f"Resident {i}"})
    return out


def fake_crc(raw):
    import zlib

    return zlib.crc32(raw).to_bytes(4, "big")


def test_import_members_adds_the_rows_it_is_given_and_tells_the_population():
    """The user, 4 Dec 2026: València's quarters hold geister's agents, whose keys the swarm holds, so the caller makes
    the rows (the sandbox cannot make a principal from a public key) and the capital runs this in each quarter."""
    installed()
    before = members()
    out = sim("import_members", who="ctl", users=keyed(4))
    assert out["added"] == 4 and out["population"] == before + 4 and members() == before + 4
    assert {User[u["user"]].nickname for u in keyed(4)} == {f"Resident {i}" for i in range(4)}
    assert not simulated()  # none of them is a keyless member
    assert sim("get_status")["population"] == before + 4


def refusal(users):
    """What the realm says when import_members refuses ``users``: the call traps, so the message changes nothing."""
    try:
        out = call("extension_call", "ada", extension="demo_simulator", function="import_members", args={"users": users})
    except fake_chain.Trap as e:
        return str(e)
    assert not out.get("ok"), out
    return out.get("error")


def test_import_members_adds_nobody_when_one_is_known_or_the_batch_is_too_big():
    installed()
    sim("import_members", users=keyed(2))
    before = members()
    assert "already known" in refusal(keyed(3, start=1))  # the second is a member already
    assert "no users" in refusal([])
    assert "at most 1000" in refusal(keyed(1001))
    assert "each user is" in refusal([{"nickname": "no principal"}])
    assert members() == before
