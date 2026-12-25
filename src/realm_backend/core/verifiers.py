"""Identity proofs the realm verifies itself, through verifiers it trusts: no review by a person.

An interim ahead of GGG's own rule (smart-social-contracts/ggg#78), decided by the user on 1 Dec 2026: a realm records
a proof that a machine can check as verified at once. The realm's ``identity_verifiers`` (realm_configure_trust_policy,
governed) lists each verifier it takes an answer from:

- ``issuer``: the name an identity_submit gives, such as ``ic-passport-proof``;
- ``protocol``: how the realm asks it; today only ``ic-passport-proof`` (its registry canister);
- ``canister``: the verifier's canister;
- ``kinds``: the identity kinds it verifies, such as ``passport``;
- ``scope``: the label the holder's app shows them ("València"). A passport gives one identifier per realm and scope,
  so the scope stays fixed for good: a new one gives every passport a new identifier;
- ``mask`` and ``min_age``: what the request asks besides the identifier (ic-passport-proof: 2 asks the age, 4 that
  the document has not expired);
- ``environments``: the verifier's environments the realm accepts, ``production`` by default. ``test`` (made-up
  passports) is accepted only by a test build on a non-production network.

With ic-passport-proof the realm is the requester: only the realm can make a request, and an answer counts only for
the request the realm made for that member. identity_submit with the verifier's ``issuer`` and an empty ``ref`` makes
the request and keeps a pending identity whose ``ref`` is the request's link (``ipp://request?c=…&r=…``, the QR code
the member scans). identity_submit again with that ``ref`` reads the answer: Verified by the realm's checks, the
identity is verified; failed, expired or superseded, rejected; not answered yet, still pending.

The verifier's identifier for the person (a passport's nullifier) is kept as the identity's ``subject``. Among one
issuer's verified identities it belongs to one person: another member presenting it is refused (Conflict).

In a realm with quarters the capital is the one requester, and the quarters reach the verifier through it. The verifier
gives a person one identifier per requester and scope, and refuses a second answer from the same passport within them:
with each quarter its own requester, one passport could make a member in every quarter. So a quarter asks its capital
(quarter_identity_request, quarter_identity_answer), which makes the request with its own verifier settings, keeps which
quarter it made it for (VerifierRequest) and passes the verifier's replies back unread; only that quarter reads them.
The identity, its status and its subject stay in the quarter, which checks the answer as a realm on its own does, with
the capital as the requester. The quarters keep the capital's ``identity_verifiers`` (api.quarters.SYNCED).
"""

import json

from core import build_variant, candid, chain
from core.db import PAGE_MAX, Conflict, Fail, Forbidden, each, find, next_id, page
from ggg import Human, Identity, Quarter, Realm, VerifierRequest

PROTOCOLS = ("ic-passport-proof",)
ENVIRONMENTS = ("production", "test")
REQUEST_SECONDS = 15 * 60  # how long the member has to answer with the phone
LINK = "ipp://request?c={canister}&r={request}"
# The identity proofs one person may have waiting at once, reviewed by a person or asked of a verifier: each is a row the
# realm keeps for good, and a verifier's answer is checked against every verified one (verified_by).
PENDING_MAX = 10
# A request's status as the registry reports it: still open, answered and checked, or over without a verified answer.
WAITING, VERIFIED, OVER = ("Open", "Verifying"), "Verified", ("Failed", "Expired", "Superseded")


def validate(verifiers):
    """Refuse an ``identity_verifiers`` list that is not one this release can use."""
    if not isinstance(verifiers, list):
        raise Fail("identity_verifiers is a list of verifiers")
    issuers = set()
    for v in verifiers:
        if not isinstance(v, dict):
            raise Fail("each identity verifier is an object: issuer, protocol, canister, kinds, scope")
        missing = [k for k in ("issuer", "protocol", "canister", "kinds", "scope") if not v.get(k)]
        if missing:
            raise Fail(f"identity verifier {v.get('issuer') or '?'} lacks {', '.join(missing)}")
        if v["protocol"] not in PROTOCOLS:
            raise Fail(f"identity verifier {v['issuer']}: the protocols are {', '.join(PROTOCOLS)}")
        if not chain.is_principal(v["canister"]):
            raise Fail(f"identity verifier {v['issuer']}: canister {v['canister']!r} is no principal")
        if not (isinstance(v["kinds"], list) and all(isinstance(k, str) and k for k in v["kinds"])):
            raise Fail(f"identity verifier {v['issuer']}: kinds is a list of identity kinds")
        for key in ("mask", "min_age"):
            if not (isinstance(v.get(key, 0), int) and 0 <= v.get(key, 0) <= 255):
                raise Fail(f"identity verifier {v['issuer']}: {key} is a number from 0 to 255")
        if not set(v.get("environments", ["production"])) <= set(ENVIRONMENTS):
            raise Fail(f"identity verifier {v['issuer']}: the environments are {', '.join(ENVIRONMENTS)}")
        if v["issuer"] in issuers:
            raise Fail(f"identity verifier {v['issuer']} is listed twice")
        issuers.add(v["issuer"])


def trusted(issuer, kind):
    """The verifier the realm trusts for ``issuer`` and ``kind``, or None."""
    for v in Realm["1"].identity_verifiers or []:
        if issuer and v.get("issuer") == issuer and kind in v.get("kinds", []):
            return v
    return None


def submit(c, args, v, person):
    """identity_submit for a trusted verifier ``v``; ``person`` gives the caller's Human. A generator."""
    if args.get("ref"):
        return (yield from check(c, args["ref"], v, person))
    return (yield from ask(c, args, v, person))


def refuse_more_waiting(human):
    """Refuse a new identity proof for ``human`` (a Human, or None before their first) while PENDING_MAX of theirs
    wait already."""
    waiting = sum(1 for i in (human.identities if human else []) if i.status == "pending")
    if waiting >= PENDING_MAX:
        raise Conflict(f"{waiting} of your identity proofs wait already: at most {PENDING_MAX} wait at once")


def ask(c, args, v, person):
    """Make the request at the verifier and keep a pending identity whose ``ref`` is its link."""
    refuse_more_waiting(next(each(Human, "user", c.user), None))
    reply = yield from (relay("quarter_identity_request", v, args["kind"]) if in_quarter() else create(v))
    ok = made(v, reply)
    i = Identity(id=next_id(Identity, "ID"), human=person(c.user), kind=args["kind"], issuer=v["issuer"],
                 ref=LINK.format(canister=v["canister"], request=ok), request=f"{v['canister']}:{ok}")
    return {"identity": i.id, "status": i.status, "ref": i.ref}


def check(c, ref, v, person):
    """Read the verifier's answer to the request behind ``ref``, the caller's own pending identity of it: one the realm
    made that request for (ask), never one whose ``ref`` a member wrote."""
    request = request_of(ref, v)
    mine = held(c.user, v, ref, request)
    if mine is None:
        raise Fail(f"you have no pending {v['issuer']} identity for {ref}: start again with an empty ref")
    if in_quarter():
        replies = yield from relay("quarter_identity_answer", v, find(Identity, mine).kind, request=request)
    else:
        replies = yield from read(v, request)
    info, answer = first(replies[0]), first(replies[1])
    i = find(Identity, mine)  # read again: the calls ended the message
    if i.status != "pending":
        return {"identity": i.id, "status": i.status}
    if not (isinstance(info, dict) and isinstance(answer, dict)):
        raise Fail(f"{v['issuer']} knows no request {request}")
    info, answer = named(info), named(answer)
    if field(info, "requester") != requester() or field(info, "scope") != v["scope"]:
        raise Fail(f"request {request} at {v['issuer']} is not one this realm made")
    status = state(field(answer, "status"))
    if status in WAITING:
        return {"identity": i.id, "status": "pending", "answer": status}
    if status in OVER:
        i.status = "rejected"
        return {"identity": i.id, "status": i.status, "answer": status}
    if status != VERIFIED:
        raise Fail(f"{v['issuer']} gave an answer this realm cannot read for request {request}")
    proof = named(field(answer, "verified"))
    environment = field(proof, "environment")
    if environment not in accepted(v):
        raise Fail(f"{v['issuer']} answered from its {environment!r} environment, which this realm does not accept")
    age = field(proof, "age_over")
    if v.get("min_age") and not (isinstance(age, int) and age >= v["min_age"]):
        raise Fail(f"{v['issuer']} did not confirm an age of at least {v['min_age']}")
    subject = field(proof, "nullifier")
    if not isinstance(subject, bytes) or not subject:
        raise Fail(f"{v['issuer']} gave no identifier for the person")
    subject = subject.hex()
    taken = next((o for o in verified_by(v["issuer"]) if o.subject == subject and owner(o) != owner(i)), None)
    if taken is not None:
        raise Conflict(f"this {i.kind} already proves the identity of another member of this realm")
    i.status, i.verified_at, i.subject = "verified", chain.now(), subject
    return {"identity": i.id, "status": i.status, "chip_auth": state(field(proof, "chip_auth"))}


def create(v):
    """create_request at ``v``, this realm the requester, for ``REQUEST_SECONDS``: the verifier's reply. A generator."""
    spec = (f"(record {{ scope = {candid.quote(v['scope'])}; mask = {int(v.get('mask', 0))} : nat8; "
            f"min_age = {int(v.get('min_age', 0))} : nat8; "
            f"expires_at_ns = {(chain.now() + REQUEST_SECONDS) * 1_000_000_000} : nat64 }})")
    return (yield from called(v, "create_request", spec))


def made(v, reply):
    """The request number in ``v``'s reply to create_request; Fail with its error when it made none."""
    ok, err = case(first(reply), "Ok"), case(first(reply), "Err")
    if not isinstance(ok, int) or isinstance(ok, bool):
        raise Fail(f"{v['issuer']} refused the request: {err if isinstance(err, str) else reply[:200]}")
    return ok


def read(v, request):
    """The verifier's replies to request_info and result for ``request``: [info, result]. A generator."""
    info = yield from called(v, "request_info", f"({request} : nat64)")
    answer = yield from called(v, "result", f"({request} : nat64)")
    return [info, answer]


def in_quarter():
    """Whether this realm is a quarter of a federation (api.quarters.federated, which core does not import)."""
    realm = Realm["1"]
    return bool(realm.is_quarter and not realm.is_capital)


def requester():
    """Who asks the verifier for this realm: the capital, which is this realm itself unless it is a quarter."""
    return Realm["1"].federation_realm_id if in_quarter() else chain.self_id()


def relay(name, v, kind, **more):
    """On a quarter: ask the capital, the realm's requester, to call ``v`` for it with operation ``name``; its reply
    carries the verifier's own. A generator."""
    capital = requester()
    try:
        text = yield from chain.call_op(capital, name, {"issuer": v["issuer"], "kind": kind, **more})
        reply = json.loads(text or '{"ok": false, "error": "no reply"}')
    except Exception as e:  # noqa: BLE001  chain.call raises for a capital that cannot be reached
        raise Fail(f"the capital {capital}, which asks {v['issuer']} for the realm, cannot be reached: {str(e)[:200]}")
    if not reply.get("ok"):
        raise Fail(f"the capital {capital} did not ask {v['issuer']}: {reply.get('error')}")
    return reply["reply"] if name == "quarter_identity_request" else [reply["info"], reply["result"]]


def for_quarter(c, args):
    """On a capital: the quarter calling and the verifier the realm trusts for its ``issuer`` and ``kind``."""
    if in_quarter():
        raise Forbidden("a quarter asks no verifier for another: its capital does, for the whole realm")
    if Quarter["id", c.by] is None:
        raise Forbidden(f"{c.by} is not a registered quarter canister")
    quarter = c.by
    v = trusted(args.get("issuer", ""), args.get("kind", ""))
    if v is None:
        raise Fail(f"the realm trusts no {args.get('issuer')!r} verifier for {args.get('kind')!r}")
    return quarter, v


def request_for(c, args):
    """On a capital: make a request at the verifier for quarter ``c.by``, with the capital's settings of it, and keep
    which quarter it is for. Returns the verifier's ``reply``. A generator."""
    quarter, v = for_quarter(c, args)
    reply = yield from create(v)
    number = made(v, reply)
    VerifierRequest(id=f"{v['canister']}:{number}", quarter=quarter, issuer=v["issuer"], made_at=chain.now())
    return {"reply": reply}


def answer_for(c, args):
    """On a capital: the verifier's replies about ``request``, for the quarter it was made for alone. Returns ``info``
    and ``result``, unread. A generator."""
    quarter, v = for_quarter(c, args)
    request = args.get("request")
    if not isinstance(request, int) or isinstance(request, bool):
        raise Fail("request is the request's number at the verifier")
    kept = VerifierRequest['id', f"{v['canister']}:{request}"]
    if kept is None or kept.quarter != quarter:
        raise Forbidden(f"request {request} at {v['issuer']} was not made for quarter {quarter}")
    info, answer = yield from read(v, request)
    return {"info": info, "result": answer}


def verified_by(issuer):
    """Every verified identity from ``issuer``, a page at a time. A scan: Identity has no index on the issuer, and a
    realm holds an identity or two per member who submitted one."""
    start = 1
    while start is not None:
        rows, start = page(Identity, {"from": start, "count": PAGE_MAX},
                           lambda r: r.issuer == issuer and r.status == "verified")
        yield from rows


def owner(identity):
    return identity.human.id if identity.human else ""


def accepted(v):
    """The environments the realm takes ``v``'s answers from: ``test`` only on a test build off production."""
    wanted = v.get("environments") or ["production"]
    realm = Realm["1"]
    test_ok = build_variant.test_flags_allowed(realm.network, realm.can_test_mode)
    return [e for e in wanted if e != "test" or test_ok]


def held(user, v, ref, request):
    """The id of ``user``'s pending identity from ``v`` with ``ref``, for which the realm made ``request`` at ``v``
    (ask), or None."""
    human = next(each(Human, "user", user), None)
    made_for = f"{v['canister']}:{request}"
    for i in (human.identities if human else []):
        if i.issuer == v["issuer"] and i.ref == ref and i.request == made_for and i.status == "pending":
            return i.id
    return None


def request_of(ref, v):
    """The request number in ``ref``, a link to a request at ``v``'s canister."""
    head = LINK.format(canister=v["canister"], request="")
    number = ref[len(head):] if ref.startswith(head) else ""
    if not number.isdigit():
        raise Fail(f"{ref!r} is no request at {v['issuer']}: its links start {head}")
    return int(number)


def called(v, method, arg):
    try:
        return (yield from chain.call(v["canister"], method, arg))
    except Exception as e:  # noqa: BLE001  the verifier rejected the call, trapped or is not there
        raise Fail(f"{v['issuer']}'s {method} failed: {str(e)[:200]}")


def first(reply):
    """The first value of a candid reply, parsed; None when it is unreadable or empty."""
    try:
        values = candid.Reader(reply).args()
    except Exception:  # noqa: BLE001  a reply the realm cannot read says nothing
        return None
    return values[0] if values else None


def named(value):
    """A parsed record's or variant's fields by Candid number: a decoder that knows no names prints numbers."""
    if not isinstance(value, dict):
        return {}
    return {candid.idl_hash(k) if isinstance(k, str) else k: val for k, val in value.items()}


def field(record, name):
    return record.get(candid.idl_hash(name))


def case(variant, name):
    return named(variant).get(candid.idl_hash(name))


def state(variant):
    """The name of a payload-less variant's case among the registry's names, or ""."""
    cases = named(variant)
    names = WAITING + (VERIFIED,) + OVER + ("none_unsupported", "aa_fresh", "aa_skipped")
    return next((n for n in names if candid.idl_hash(n) in cases), "")
