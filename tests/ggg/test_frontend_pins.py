"""The realm pins the folders it writes on its own frontend, ``/ext/`` (extension bundles) and ``/custom/`` (its
branding images), so that a deploy of its website keeps them (api.setup.frontend_pin, core.frontend.pin). A website
deploy replaces every file the new bundle does not hold; the frontend asset canister (ic-frontend) keeps what is under a
pinned prefix. Staging's realm made through the portal on 20 Dec 2026 had none pinned (list_pinned_directories was
``vec {}``) while serving 24 extensions under ``/ext/``."""

import fake_chain
import world
from ggg import Realm
from kit import call, ok


def frontend_with_pins(listed=None):
    """A frontend that keeps the prefixes it is asked to pin, and lists them, or ``listed`` when given."""
    pins = []

    def pin(arg):
        prefix = arg.split('"')[1]
        if prefix not in pins:
            pins.append(prefix)
        return "()"

    def lists(_):
        shown = pins if listed is None else listed
        return "(vec { " + "; ".join(f'"{p}"' for p in shown) + " })"

    return fake_chain.peer("frontend", pin_directory=pin, list_pinned_directories=lists)


def realm(frontend="frontend"):
    world.build()
    Realm["1"].frontend_canister_id = frontend


def test_the_realm_pins_ext_and_custom_on_its_own_frontend_and_reports_them():
    realm()
    peer = frontend_with_pins()
    out = ok("frontend_pin", "ctl")
    assert peer.sent("pin_directory") == ['(record { prefix = "/ext/" })', '(record { prefix = "/custom/" })']
    assert out["frontend"] == "frontend" and set(out["pinned"]) >= {"/ext/", "/custom/"}


def test_pinning_again_is_harmless():
    realm()
    frontend_with_pins()
    first = ok("frontend_pin", "ctl")["pinned"]
    assert ok("frontend_pin", "ctl")["pinned"] == first


def test_a_frontend_without_pinning_is_a_failure_that_names_it():
    # DFINITY's stock asset canister has no pin_directory: the realm says so instead of reporting the folders safe.
    realm()
    fake_chain.peer("frontend")
    out = call("frontend_pin", "ctl")
    assert not out["ok"] and "frontend" in str(out["error"]) and "/ext/" in str(out["error"])


def test_a_frontend_that_does_not_list_the_pins_afterwards_is_a_failure():
    realm()
    frontend_with_pins(listed=["/custom/"])
    out = call("frontend_pin", "ctl")
    assert not out["ok"] and "/ext/" in str(out["error"])


def test_a_realm_without_a_frontend_of_its_own_calls_nobody():
    realm(frontend="")
    out = call("frontend_pin", "ctl")
    assert not out["ok"] and "no frontend" in str(out["error"]) and fake_chain.state["calls"] == []


def test_a_member_cannot_pin():
    realm()
    peer = frontend_with_pins()
    out = call("frontend_pin", "alice")
    assert not out["ok"] and "realm.configure.infrastructure" in str(out["error"]) and peer.calls == []
