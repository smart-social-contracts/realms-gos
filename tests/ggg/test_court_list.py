"""court_list: the realm's courts, as whoever may file a dispute reads them, a page at a time. A read and nothing more:
it names no court as a default and decides nothing about which court takes a dispute."""
from ggg import Court
from kit import denied, ok
from test_justice import agora

SHOWN = {"id", "name", "operator", "level", "jurisdiction", "parent", "status"}


def courts(user="alice", **args):
    out, start = [], 1
    while start:
        page = ok("court_list", user, **{"from": start, "count": 1, **args})
        out, start = out + page["courts"], page["next"]
    return out


def test_whoever_may_file_a_dispute_reads_every_court_with_who_runs_it():
    a = agora()
    shown = courts()
    assert [c["id"] for c in shown] == [a["appeals"], a["north"]]
    north = shown[1]
    assert set(north) == SHOWN
    assert (north["name"], north["operator"], north["level"], north["parent"], north["status"]) == (
        "North First Instance Court", "Department:Justice", "first_instance", a["appeals"], "active")
    assert ok("court_list", "alice")["next"] is None


def test_a_closed_court_is_shown_as_closed():
    a = agora()
    Court[a["north"]].status = "closed"
    assert {c["id"]: c["status"] for c in courts()} == {a["appeals"]: "active", a["north"]: "closed"}


def test_it_is_refused_without_the_permission_to_file_a_dispute():
    agora()
    assert "dispute.create" in denied("court_list", "eve")
    assert ok("court_list", "ctl")["courts"]
