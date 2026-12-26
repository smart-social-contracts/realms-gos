"""An extension installed from an address (api.installs: the url and checksum of its package's list) on the real wasm:
a frontend file of the most the realm copies (api.extensions.FRONTEND_FILE_MAX) arrives by HTTPS outcall and goes to
the realm's frontend whole, with its headers and its checksum, each message within its instructions. The registry's
path is test_registry_path.py's test_a_file_up_to_the_limit_is_copied_whole_within_the_instructions_of_a_message.

The frontend is a stub in the canister's interpreter that records what it is sent, as test_registry_path.py's: the
realm does not hash a package's frontend files, the asset canister checks them against the checksum each carries.
"""

import hashlib
import json

import pytest
from ic.candid import Types, decode, encode
from network import Network

SITE = "https://raw.example.test/org/repo/0123abcd/board/"
LIST = "realms-package.json"
# The header an extension's file is served with (core.frontend.EXT_POLICY): its sandboxed page loads its own site's files.
EXT_POLICY = ("sandbox allow-scripts allow-modals; default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
              "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'none'; frame-src 'none'; object-src 'none'; "
              "base-uri 'none'; form-action 'none'")
BOARD = {"id": "board", "version": "1.0.0", "operations": ["proposal_list"], "profiles": ["member"]}

STUB = r'''
from core import chain
from ggg import Realm

if not hasattr(chain, "_real_call"):
    chain._real_call = chain.call
chain._stored = []


def stubbed(cid, method, candid="()", cycles=0):
    if cid != "frontend-stub":
        return (yield from chain._real_call(cid, method, candid, cycles))
    if method == "create_chunk":
        chain.candid_encode(candid)  # what the call does with its argument, which costs the most
        chain._stored.append({"key": None, "bytes": candid.count("\\78"), "sha256": "",  # "x" is \78 in Candid text
                              "headers": "", "instructions": chain.instructions()})
    yield from chain._real_call("aaaaa-aa", "raw_rand", "()")  # each call is an await, as a real one
    if method == "create_batch":
        return "(record { batch_id = 1 : nat })"
    if method == "create_chunk":
        return f"(record {{ chunk_id = {len(chain._stored)} : nat }})"
    if method == "commit_batch":
        open_ = [e for e in chain._stored if e["key"] is None]
        for entry, part in zip(open_, candid.split("variant { SetAssetContent")[1:]):
            entry["key"] = part.split('key = "', 1)[1].split('"', 1)[0]
            entry["sha256"] = part.split("sha256 = ", 1)[1].split(" }", 1)[0]
        for entry, part in zip([e for e in chain._stored if not e["headers"]],
                               candid.split("variant { CreateAsset")[1:]):
            entry["headers"] = part.split("headers = ", 1)[1].rsplit(" } }", 1)[0]
    return "()"


chain.call = stubbed
r = Realm["1"]
r.frontend_canister_id, r.require_marketplace_approval = "frontend-stub", False
print("stubbed")
'''
UNSTUB = r'''
from core import chain
chain.call = chain._real_call
print("restored")
'''


@pytest.fixture(scope="module")
def net(wasm_of, people):
    return Network(wasm_of("production"), people)


@pytest.fixture(scope="module")
def realm(net):
    realm = net.realm("packages")
    assert realm.shell(STUB).strip() == "stubbed"
    yield realm
    assert realm.shell(UNSTUB).strip() == "restored"


def frontend_file_max(realm):
    return int(realm.shell("from api import extensions\nprint(extensions.FRONTEND_FILE_MAX)"))


def serve(net, files):
    """Serve ``files`` (``{path: bytes}``) and their list under SITE; the arguments that name the package."""
    entries = [{"path": path, "sha256": hashlib.sha256(body).hexdigest(), "size": len(body)}
               for path, body in sorted(files.items())]
    listed = json.dumps({"kind": "realms-gos/package", "format": 1, "files": entries}).encode()
    for path, body in {**files, LIST: listed}.items():
        net.web.serve(SITE + path, body)
    return {"url": SITE + LIST, "checksum": "sha256:" + hashlib.sha256(listed).hexdigest()}


def test_a_frontend_file_of_the_most_the_realm_copies_installs_from_an_address(net, realm, costs):
    size = frontend_file_max(realm)
    body = b"x" * size
    args = {**serve(net, {"manifest.json": json.dumps(BOARD).encode(), "frontend/a.js": body}),
            "extension": "board", "version": "1.0.0"}
    out = realm.call("extension_install", args, sender=net.people["ctl"])
    assert out["ok"] and out.get("job"), out
    job = out["job"]

    def ended():
        return realm.ok("install_job", "alice", query=True, job=job)["job"]["status"] in ("done", "failed")

    net.wait_until(ended, step=5, rounds=4, limit=400)
    done = realm.ok("install_job", "alice", query=True, job=job)["job"]
    assert done["status"] == "done", done
    [stored] = json.loads(realm.shell("import json\nfrom core import chain\nprint(json.dumps(chain._stored))"))
    assert (stored["key"], stored["bytes"]) == ("/ext/board/1.0.0/frontend/a.js", size)
    expected = "".join("\\" + hashlib.sha256(body).hexdigest()[i:i + 2] for i in range(0, 64, 2))
    assert stored["sha256"] == f'opt blob "{expected}"'
    assert f'"Content-Security-Policy"; "{EXT_POLICY}"' in stored["headers"]
    assert [e["id"] for e in realm.ok("extension_list", "alice", query=True)["extensions"]] == ["board"]
    costs.report(f"extension_install from an address: the message that takes the outcall's reply and stores a "
                 f"frontend file of {size:,} bytes", stored["instructions"])
    assert stored["instructions"] < 20_000_000_000  # half of what a message may run


HEADER = Types.Record({"name": Types.Text, "value": Types.Text})
RESPONSE = Types.Record({"status": Types.Nat, "headers": Types.Vec(HEADER), "body": Types.Vec(Types.Nat8)})
TRANSFORM_ARGS = Types.Record({"response": RESPONSE, "context": Types.Vec(Types.Nat8)})


def transformed(realm, body):
    """``http_transform`` called as the replica calls it, on a reply of ``body`` with two headers: its raw reply."""
    reply = {"status": 200, "body": body,
             "headers": [{"name": "date", "value": "Sat, 26 Dec 2026 10:00:00 GMT"}, {"name": "etag", "value": '"a1"'}]}
    arg = encode([{"type": TRANSFORM_ARGS, "value": {"response": reply, "context": b""}}])
    return bytes(realm.pic.query_call(realm.id, "http_transform", arg))


def test_the_transform_of_an_outcalls_reply_of_the_most_the_realm_copies_answers_within_a_query(net, realm):
    """The replica passes every node's reply to an outcall through ``http_transform``, a query of the realm, before it
    compares them, and a query may run 5 billion instructions. The reply that carries a frontend file of the most the
    realm copies goes through it whole, its status and body as they came and its headers dropped. A small reply is
    decoded in full; the large one is read by its bytes, which ic-py would take minutes to decode: the same reply but
    for the body and its length, two bytes longer in LEB128."""
    small = b"x" * 100
    out = transformed(realm, small)
    [answered] = decode(out, RESPONSE)
    assert (answered["value"]["status"], answered["value"]["headers"], bytes(answered["value"]["body"])) == (200, [], small)
    size = frontend_file_max(realm)
    body = b"x" * size
    large = transformed(realm, body)
    assert body in large and len(large) - size == len(out) - len(small) + 2
