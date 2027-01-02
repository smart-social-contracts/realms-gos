"""How long a text a call may file: a name, title, subject, kind, ref, issuer, hash or label of at most SHORT code
points, a body or a description of at most LONG, a nickname of at most NICKNAME (the Account page's limit), by operation
and argument (``LIMITS``). ``check`` refuses a longer one before the operation runs or is filed as a proposal, as
core.ranges does for numbers, so a refused call stores nothing; rows stored before stay as they are.

These limits keep a row, and so a page of rows, within what a reply can carry (core.db.sized ends a page by size as
well). They protect the software and say nothing about how a realm decides. A text the realm writes itself (the title of
a governed call it files, a federal vote's legs) does not come through them.
"""
import json

from core.db import Fail

SHORT, LONG, NICKNAME, NOTE = 256, 65_536, 40, 2_048

# The fields that store JSON (a Json field of their row): a record or a list is measured as its JSON there. Any other
# field takes text only, so that a record given for a text field is refused here and never reaches its row.
JSON = {("request_file", "body")}
# ``"users[].nickname"`` names the ``nickname`` of each element of the list ``users``.
LIMITS = {
    "proposal_create": {"title": SHORT, "description": LONG, "kind": SHORT, "matter": SHORT},
    "federal_vote_propose": {"title": SHORT},
    "tender_create": {"title": SHORT, "description": LONG, "kind": SHORT, "procedure": SHORT},
    "bid_submit": {"payload_ref": LONG, "payload_hash": SHORT, "lot": SHORT},  # the ref holds the bid's ciphertext
    "dispute_file": {"title": SHORT, "subject": SHORT, "description_ref": SHORT},
    "evidence_submit": {"ref": SHORT, "hash": SHORT},
    "appeal_file": {"grounds_ref": SHORT},
    "request_file": {"subject": SHORT, "kind": SHORT, "body": LONG},
    "filing_message": {"body": LONG},
    "entitlement_apply": {"subject": SHORT, "kind": SHORT, "evidence_ref": SHORT, "land": SHORT},
    "entitlement_renew": {"evidence_ref": SHORT},
    "identity_submit": {"ref": SHORT, "issuer": SHORT, "category": SHORT, "kind": SHORT},
    "attribute_submit": {"kind": SHORT, "ref": SHORT, "issuer": SHORT, "value": LONG},
    "dependant_register": {"ref": SHORT},
    "payment_account_add": {"address": SHORT, "label": SHORT, "network": SHORT, "symbol": SHORT},
    "zone_set": {"name": SHORT, "kind": SHORT},
    "crypto_grant": {"scope": SHORT},
    "delegation_grant": {"label": SHORT, "description": NOTE},
    "delegation_request": {"label": SHORT, "description": NOTE},  # an AI connection's own label is about 230
    "profile_update": {"nickname": NICKNAME},
    "realm_join": {"nickname": NICKNAME},
    "user_add": {"nickname": NICKNAME},
    "user_import": {"users[].nickname": NICKNAME},
}


def weight(value, stores_json):
    """How long ``value`` is, in code points: a text as it is, and in a field that stores JSON (``JSON``) a record or a
    list as its JSON is written. None for a value the field cannot hold."""
    if isinstance(value, str):
        return len(value)
    if stores_json and isinstance(value, (dict, list)):
        return len(json.dumps(value))
    return None


def check(name, args):
    """Refuse a text argument of operation ``name`` that is longer than LIMITS allows, or is no text."""
    for path, most in LIMITS.get(name, {}).items():
        field, _, inner = path.partition("[].")
        values = [x.get(inner) for x in args.get(field) or [] if isinstance(x, dict)] if inner else [args.get(field)]
        for value in values:
            size = None if value is None else weight(value, (name, path) in JSON)
            if value is not None and (size is None or size > most):
                raise Fail(f"a {inner or field} is a text of at most {most} characters")
