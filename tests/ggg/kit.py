import json

import fake_chain
from core import op

MIRROR = None  # set by conftest to mirror.call


def call(name, caller="ctl", /, **args):
    """Run an operation as ``caller``; returns the decoded reply. With GGG_MIRROR set, through its ggg_ method."""
    if MIRROR is not None:
        return MIRROR(name, caller, args, direct)
    return direct(name, caller, **args)


def direct(name, caller="ctl", /, **args):
    fake_chain.state["caller"] = caller
    return json.loads(op.run(op.dispatch(name, json.dumps(args), outward=op.endpoint_reply())))


def ok(name, caller="ctl", /, **args):
    out = call(name, caller, **args)
    assert out["ok"], out
    return out


def denied(name, caller, /, **args):
    out = call(name, caller, **args)
    assert not out["ok"], out
    return out["error"]


def touch():
    """A write to the database, as the operation a test stands in for makes one: a call that writes nothing leaves no
    audit event (core.op.dispatch)."""
    from ic_python_db import Database

    Database.get_instance().save("_test", "touched", {})


def later(seconds):
    fake_chain.state["now"] += seconds


def timers_but_the_look():
    """The timers set so far, but the daily listing look that every realm's start arms (api.listing.resume)."""
    from api import listing

    return [timer for timer in fake_chain.state["timers"] if timer[1] is not listing.look]


def fire_timers():
    """Run the timers set so far, as the replica would once their delay had passed."""
    timers, fake_chain.state["timers"] = fake_chain.state["timers"], []
    for _, cb in timers:
        out = cb()
        if out is not None:
            op.run(out)


def fire_schedules():
    """fire_timers, then the runs its schedules start: each repeated run has a message of its own (api/tasks.fire)."""
    fire_timers()
    at_once = [t for t in fake_chain.state["timers"] if not t[0]]
    fake_chain.state["timers"] = [t for t in fake_chain.state["timers"] if t[0]]
    for _, cb in at_once:
        out = cb()
        if out is not None:
            op.run(out)


def rows(cls):
    """Every row of ``cls``: for checking results in tests, never in canister code."""
    return cls.load_some(1, max(cls.max_id(), 1))


def stored_by_the_release_before(entity, alias, *fields):
    """Save the row of ``entity`` named ``alias`` as the release before this one stored it, without ``fields``, and
    forget the loaded copy: what the realm reads after an upgrade."""
    from ic_python_db import Database

    db = Database.get_instance()
    row = {k: v for k, v in db.load(entity.__name__, entity[alias]._id).items() if k not in fields}
    db.save(entity.__name__, entity[alias]._id, row)
    db.clear_registry()
