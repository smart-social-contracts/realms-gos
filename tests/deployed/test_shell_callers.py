"""``__shell__`` (basilisk's ``shell`` feature) runs Python in the canister for its controllers alone, on the real wasm
(tests/ggg/canister_methods.md): the anonymous principal and any other one are refused, and the code they sent never
runs; a controller's runs."""

import pytest
from ic.candid import Types, decode, encode
from ic.principal import Principal
from pic import CONTROLLER, Canister

MARK = "from core import chain\nchain._shell_probe = {who!r}\nprint('ran')"
READ = "from core import chain\nprint(getattr(chain, '_shell_probe', 'nobody'))"


@pytest.fixture(scope="module")
def realm(wasm_of, people):
    return Canister(wasm_of("production"), installer=people["installer"])


def shell_as(realm, sender, code):
    """``__shell__`` called by ``sender``: the text it printed, or the replica's refusal."""
    realm.pic.set_sender(Principal.from_str(sender))
    try:
        reply = realm.pic.update_call(realm.id, "__shell__", encode([{"type": Types.Text, "value": code}]))
    except Exception as e:  # noqa: BLE001  a trap or a reject, as the replica reports it
        return f"refused: {e}"
    return decode(bytes(reply))[0]["value"]


@pytest.mark.parametrize("who", ["anonymous", "alice"])
def test_the_shell_refuses_whoever_is_no_controller_and_runs_nothing_of_theirs(realm, people, who):
    sender = Principal.anonymous().to_str() if who == "anonymous" else people[who]
    out = shell_as(realm, sender, MARK.format(who=who))
    assert out.startswith("refused") and "ran" not in out.removeprefix("refused"), out
    assert shell_as(realm, CONTROLLER, READ).strip() == "nobody"


def test_the_shell_runs_a_controllers_code(realm):
    assert shell_as(realm, CONTROLLER, MARK.format(who="controller")).strip() == "ran"
    assert shell_as(realm, CONTROLLER, READ).strip() == "controller"
