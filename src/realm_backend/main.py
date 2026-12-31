"""The realm canister. Every operation is called by name: ``read`` for queries, ``run`` for changes.

``read("ops_list", "{}")`` lists them all, with their permission, flags and description. The methods of the
GGG standard (ggg.did) are in ggg_methods.
"""
import json

from basilisk import Async, StableBTreeMap, ic, init, inspect_message, post_upgrade, query, text, update, void
from basilisk.canisters.management import HttpResponse, HttpTransformArgs
from ic_python_db import Database

Database.init(db_storage=StableBTreeMap[str, str](memory_id=1, max_key_size=256, max_value_size=100_000))

# Before anything reads a row: ic-python-db parses each one with json.loads, which is slow in a canister.
from core import fastjson  # noqa: E402

fastjson.install()

from api import setup  # noqa: E402
from core import journal_signing  # noqa: E402
from core.op import endpoint, refusal, run as drive  # noqa: E402
# basilisk calls a method by looking its name up among main's globals. Reading ``__all__`` loads the module.
from ggg_methods import *  # noqa: E402, F401, F403

# basilisk bundles what main imports: the layered codex library ships with the realm, which runs its own copy
# (docs/codices/layered-codex.md §12). Nothing runs until the runtime loads a chapter through it. The same goes for
# the storage rules of a layered codex, until the install task imports them.
import realms.legislation  # noqa: E402, F401
import core.layered_codex  # noqa: E402, F401


@init
def init_(installer: text) -> void:
    setup.start(installer)
    journal_signing.resume()


@post_upgrade
def post_upgrade_() -> void:
    setup.refuse_release_realm()  # before any row is read: basilisk's schema check runs after this function
    setup.start()
    journal_signing.resume()  # timers do not survive an upgrade


@inspect_message
def inspect_message_() -> void:
    refused = refusal(ic.method_name(), ic.arg_data_raw_size(), ic.arg_data_raw)
    if refused:
        ic.trap(refused)  # the caller reads why; not accepting alone gives no reason
    ic.accept_message()


@query
def read(name: text, args: text) -> text:
    return drive(endpoint(name, args, query=True))


@update
def run(name: text, args: text) -> Async[text]:
    return (yield from endpoint(name, args))


@update
def set_join_screen(value: text) -> Async[text]:
    """``host_join_screen`` for Casals, which calls a method with one text: the join screen, as plain text and not as JSON."""
    return (yield from endpoint("host_join_screen", json.dumps({"text": value})))


@update
def hook_effects(effects: text) -> Async[text]:
    """One hook subject matter's effects, in a message of their own so that a trap in one ends only that message. Only
    the realm itself calls it (core.legislation)."""
    from core import legislation

    return (yield from legislation.hook_effects(effects))


@update
def frontend_pin(args: text) -> Async[text]:
    """Operation ``frontend_pin`` (api.setup) as a method of one text to one text, the only call a Casals multisig can
    make (its CallCanister action): a controller pins the realm's folders on its frontend without a key of its own.
    The same permission check as through ``run``. Pinning again changes nothing; the reply lists the pins."""
    return (yield from endpoint("frontend_pin", "{}" if args == "" else args))


@query
def http_transform(args: HttpTransformArgs) -> HttpResponse:
    """What every node's reply to an HTTPS outcall (core.chain.http_get) is passed through before the replica
    compares them: the headers differ from node to node, the body must not."""
    response = args["response"]
    response["headers"] = []
    return response


@update
def __shell__(code: text) -> Async[text]:
    """A terminal on the realm (api.setup.terminal): root for a controller; ``shell`` answers the rest."""
    return (yield from setup.terminal(str(code)))
