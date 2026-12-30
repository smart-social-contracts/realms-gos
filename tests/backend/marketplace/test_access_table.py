"""access_table.md: every method of the marketplace canister, called as every kind of caller, answers as the table says.

The table is the expected answer. Each cell runs on a fresh marketplace, set up by a controller: an admin, a reviewer and
the billing service named, the owner and another developer licensed, and one listing of each kind (``item``) owned by
the owner. The method is called through main.py, with arguments that work for an allowed caller. "refused" means the
reply is a refusal (an ``Err``, ``success: false``, or nothing of what was asked) and nothing stored changed. Any other
error fails the cell, since it would not show what the guard does.
"""

import importlib
import importlib.util
import json
import re
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from . import conftest
from .conftest import grant_license, mock_ic

ROOT = Path(__file__).resolve().parents[3]
MARKETPLACE = ROOT / "src" / "marketplace_backend"
TABLE = Path(__file__).with_name("access_table.md")
DID = MARKETPLACE / "marketplace_backend.did"
ADDED_BY_BUILD = {"__get_candid_interface_tmp_hack"}

ANONYMOUS = "2vxsx-fae"
PRINCIPALS = {
    "anonymous": ANONYMOUS,
    "stranger": "stranger-principal",
    "developer": "developer-principal",
    "owner": "owner-principal",
    "reviewer": "reviewer-principal",
    "admin": "admin-principal",
    "billing": "ryjl3-tyaaa-aaaaa-aaaba-cai",  # the billing relay's principal is checked as one
    "controller": "controller-principal",
}
REGISTRY = "rrkah-fqaaa-aaaaa-aaaaq-cai"


# -- the canister, loaded as a plain module ----------------------------------------------------------------------------

def load_main():
    """main.py, with the short module names it imports pointing at the marketplace's, and Database.init left to the
    test database the conftest made."""
    names = {"_cdk": sys.modules["_cdk_marketplace"], "core": importlib.import_module("marketplace_backend.core"),
             "core.models": importlib.import_module("marketplace_backend.core.models"),
             "core.legal_texts": importlib.import_module("marketplace_backend.core.legal_texts"),
             "api": importlib.import_module("marketplace_backend.api")}
    for path in sorted((MARKETPLACE / "api").glob("*.py")):
        if path.stem != "__init__":
            names[f"api.{path.stem}"] = importlib.import_module(f"marketplace_backend.api.{path.stem}")
    saved = {name: sys.modules.get(name) for name in names}
    sys.modules.update(names)
    try:
        from ic_python_db import Database

        with patch.object(Database, "init", lambda *args, **kwargs: None):
            spec = importlib.util.spec_from_file_location("marketplace_main", MARKETPLACE / "main.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
    finally:
        for name, before in saved.items():
            if before is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = before
    return module


main = load_main()


def act_as(column):
    mock_ic.caller.return_value = PRINCIPALS[column]
    mock_ic.is_controller.return_value = column == "controller"


class FakeRegistry:
    """The file registry on the other side of the marketplace's calls: it agrees to everything."""

    def __getattr__(self, method):
        return lambda *args, **kwargs: '{"ok": true, "file_count": 1}'


def drive(reply):
    """The value an async method returns, its calls to the registry answered by FakeRegistry."""
    if not hasattr(reply, "send"):
        return reply
    to_send = None
    while True:
        try:
            reply.send(to_send)
        except StopIteration as stop:
            return stop.value
        to_send = '{"ok": true, "file_count": 1}'


# -- the realm the cells run in ----------------------------------------------------------------------------------------

def listing(kind):
    common = dict(name="Item", description="", version="1.0.0", price_e8s=0, icon="", categories="",
                  file_registry_canister_id=REGISTRY, file_registry_namespace=f"{kind}/item/1.0.0")
    if kind == "ext":
        return {**common, "extension_id": "item", "screenshots": "", "download_url": ""}
    if kind == "codex":
        return {**common, "codex_id": "item", "realm_type": ""}
    return {**common, "assistant_id": "item", "pricing_summary": "", "runtime": "", "endpoint_url": "", "base_model": "",
            "requested_role": "", "requested_permissions": "", "domains": "", "languages": "",
            "training_data_summary": "", "eval_report_url": ""}


def set_up(monkeypatch):
    main.init_legal_texts(conftest._storage)
    act_as("controller")
    assert "Ok" in main.set_file_registry_canister_id(REGISTRY)
    assert "Ok" in main.set_billing_service_principal(PRINCIPALS["billing"])
    assert "Ok" in main.add_admin(PRINCIPALS["admin"])
    assert "Ok" in main.add_reviewer(PRINCIPALS["reviewer"])
    for who in ("owner", "developer"):
        grant_license(PRINCIPALS[who])
    act_as("owner")
    assert "Ok" in main.create_extension(listing("ext"))
    assert "Ok" in main.create_codex(listing("codex"))
    assert "Ok" in main.create_assistant(listing("assistant"))
    # an offer, for the rows below
    assert "Ok" in drive(main.transfer_listing("assistant", "item", PRINCIPALS["developer"]))
    approval = sys.modules["marketplace_backend.api.approval"]
    uploads = sys.modules["marketplace_backend.api.uploads"]
    for module in (approval, uploads):
        monkeypatch.setattr(module, "FileRegistryService", lambda principal: FakeRegistry(), raising=False)
        monkeypatch.setattr(module.Principal, "from_str", staticmethod(lambda value: value), raising=False)


def http(method="GET", url="/version"):
    return {"method": method, "url": url, "headers": [], "body": b"", "certificate_version": None}


# The call each row makes. A row name with "[…]" is a second case of a method.
CALLS = {
    "status": lambda: main.status(),
    "get_marketplace_config": lambda: main.get_marketplace_config(),
    "get_file_registry_canister_id_q": lambda: main.get_file_registry_canister_id_q(),
    "set_file_registry_canister_id": lambda: main.set_file_registry_canister_id(REGISTRY),
    "get_casals_frontend_canister_id_q": lambda: main.get_casals_frontend_canister_id_q(),
    "set_casals_frontend_canister_id": lambda: main.set_casals_frontend_canister_id(REGISTRY),
    "list_reviewers": lambda: main.list_reviewers(),
    "add_reviewer": lambda: main.add_reviewer("someone-principal"),
    "remove_reviewer": lambda: main.remove_reviewer(PRINCIPALS["reviewer"]),
    "list_admins": lambda: main.list_admins(),
    "add_admin": lambda: main.add_admin("someone-principal"),
    "remove_admin": lambda: main.remove_admin(PRINCIPALS["admin"]),
    "get_my_roles": lambda: main.get_my_roles(),
    "admin_list_listings": lambda: main.admin_list_listings(),
    "admin_list_listings_page": lambda: main.admin_list_listings_page(0, 50),
    "admin_set_listing_active": lambda: main.admin_set_listing_active("ext", "item", False),
    "admin_delete_listing": lambda: main.admin_delete_listing("ext", "item"),
    "admin_list_users": lambda: main.admin_list_users(),
    "admin_list_users_page": lambda: main.admin_list_users_page(0, 50),
    "admin_set_user_suspended": lambda: main.admin_set_user_suspended(PRINCIPALS["developer"], True, "spam"),
    "review_listing": lambda: main.review_listing("ext", "item", False, "not this one"),
    "review_packages": lambda: main.review_packages(json.dumps({"reviews": [
        {"kind": "ext", "id": "item", "version": "1.0.0", "digest": "sha256:" + "ab" * 32, "approve": True}]})),
    "review_package": lambda: main.review_package("ext", "item", "1.0.0", "sha256:" + "ab" * 32, True, "fine"),
    "check_upload": lambda: main.check_upload("ext", "item", "1.0.0"),
    "prepare_upload": lambda: main.prepare_upload("ext", "item", "1.0.0"),
    "admin_approve_namespace": lambda: main.admin_approve_namespace("ext/first-party/1.0.0", "sha256:" + "cd" * 32,
                                                                   ""),
    "get_billing_service_principal_q": lambda: main.get_billing_service_principal_q(),
    "set_billing_service_principal": lambda: main.set_billing_service_principal("nfs6d-saaaa-aaaae-qkjya-cai"),
    "get_license_pricing_q": lambda: main.get_license_pricing_q(),
    "set_license_pricing": lambda: main.set_license_pricing(2500, 2592000),
    "set_terms": lambda: main.set_terms("# Terms of Use\nBe kind."),
    "set_privacy": lambda: main.set_privacy("# Privacy Policy\nWe keep little."),
    "set_developer_terms": lambda: main.set_developer_terms("# Developer Terms\nBe kind.\n☐ I am kind."),
    "set_join_screen": lambda: main.set_join_screen("# Before you join\nBe kind.\n☐ I am kind."),
    "get_legal_text": lambda: main.get_legal_text('{"doc": "terms"}'),
    "create_extension": lambda: main.create_extension({**listing("ext"), "extension_id": "new"}),
    "update_extension": lambda: main.update_extension({**listing("ext"), "version": "1.1.0"}),
    "delist_extension": lambda: main.delist_extension("item"),
    "get_extension_details": lambda: main.get_extension_details("item"),
    "list_marketplace_extensions": lambda: main.list_marketplace_extensions(0, 20, False),
    "search_extensions": lambda: main.search_extensions("Item", False),
    "list_marketplace_extensions_page": lambda: main.list_marketplace_extensions_page(0, 20, False),
    "search_extensions_page": lambda: main.search_extensions_page("Item", 0, 20, False),
    "get_my_extensions": lambda: main.get_my_extensions(),
    "create_codex": lambda: main.create_codex({**listing("codex"), "codex_id": "new"}),
    "update_codex": lambda: main.update_codex({**listing("codex"), "version": "1.1.0"}),
    "delist_codex": lambda: main.delist_codex("item"),
    "get_codex_details": lambda: main.get_codex_details("item"),
    "list_marketplace_codices": lambda: main.list_marketplace_codices(0, 20, False),
    "search_codices": lambda: main.search_codices("Item", False),
    "list_marketplace_codices_page": lambda: main.list_marketplace_codices_page(0, 20, False),
    "search_codices_page": lambda: main.search_codices_page("Item", 0, 20, False),
    "get_my_codices": lambda: main.get_my_codices(),
    "create_assistant": lambda: main.create_assistant({**listing("assistant"), "assistant_id": "new"}),
    "update_assistant": lambda: main.update_assistant({**listing("assistant"), "version": "1.1.0"}),
    "delist_assistant": lambda: main.delist_assistant("item"),
    "get_assistant_details": lambda: main.get_assistant_details("item"),
    "list_marketplace_assistants": lambda: main.list_marketplace_assistants(0, 20, False),
    "search_assistants": lambda: main.search_assistants("Item", False),
    "list_marketplace_assistants_page": lambda: main.list_marketplace_assistants_page(0, 20, False),
    "search_assistants_page": lambda: main.search_assistants_page("Item", 0, 20, False),
    "get_my_assistants": lambda: main.get_my_assistants(),
    "get_purchases_enabled": lambda: main.get_purchases_enabled(),
    "set_purchases_enabled": lambda: main.set_purchases_enabled(False),
    "buy_extension": lambda: main.buy_extension("item"),
    "buy_codex": lambda: main.buy_codex("item"),
    "buy_assistant": lambda: main.buy_assistant("item"),
    "has_purchased_extension": lambda: main.has_purchased_extension("realm", "item"),
    "has_purchased_codex": lambda: main.has_purchased_codex("realm", "item"),
    "has_purchased_assistant": lambda: main.has_purchased_assistant("realm", "item"),
    "get_my_purchases": lambda: main.get_my_purchases(),
    "like_item": lambda: main.like_item("ext", "item"),
    "unlike_item": lambda: main.unlike_item("ext", "item"),
    "has_liked": lambda: main.has_liked(PRINCIPALS["owner"], "ext", "item"),
    "my_likes": lambda: main.my_likes(),
    "recount_listing_likes": lambda: main.recount_listing_likes(),
    "top_extensions_by_downloads": lambda: main.top_extensions_by_downloads(10, False),
    "top_extensions_by_likes": lambda: main.top_extensions_by_likes(10, False),
    "top_codices_by_downloads": lambda: main.top_codices_by_downloads(10, False),
    "top_codices_by_likes": lambda: main.top_codices_by_likes(10, False),
    "top_assistants_by_downloads": lambda: main.top_assistants_by_downloads(10, False),
    "top_assistants_by_likes": lambda: main.top_assistants_by_likes(10, False),
    "check_license": lambda: main.check_license(PRINCIPALS["owner"]),
    "get_license_status": lambda: main.get_license_status(),
    "record_license_payment": lambda: main.record_license_payment(
        {"principal": PRINCIPALS["stranger"], "stripe_session_id": "cs_1", "duration_seconds": 2592000,
         "amount_usd_cents": 2000, "payment_method": "stripe", "note": ""}),
    "grant_manual_license": lambda: main.grant_manual_license(PRINCIPALS["stranger"], 2592000, ""),
    "admin_grant_publisher": lambda: main.admin_grant_publisher(
        json.dumps({"principal": PRINCIPALS["stranger"], "duration_seconds": 2592000})),
    "admin_add_reviewer": lambda: main.admin_add_reviewer(json.dumps({"principal": PRINCIPALS["stranger"]})),
    "admin_set_developer_name": lambda: main.admin_set_developer_name(
        json.dumps({"principal": PRINCIPALS["owner"], "name": "Owner"})),
    "transfer_listing": lambda: main.transfer_listing("ext", "item", PRINCIPALS["developer"]),
    "accept_listing_transfer": lambda: main.accept_listing_transfer("assistant", "item"),
    "cancel_listing_transfer": lambda: main.cancel_listing_transfer("assistant", "item"),
    "get_my_transfer_offers": lambda: main.get_my_transfer_offers(),
    "admin_status": lambda: main.admin_status(),
    "revoke_license": lambda: main.revoke_license(PRINCIPALS["developer"]),
    "request_audit": lambda: main.request_audit("ext", "item"),
    "set_verification_status": lambda: main.set_verification_status("ext", "item", "pending_review", ""),
    "list_pending_audits": lambda: main.list_pending_audits(),
    "list_pending_audits_page": lambda: main.list_pending_audits_page(0, 50),
    "greet": lambda: main.greet("you"),
    "listing_indexes_ready": lambda: main.listing_indexes_ready(),
    "resume_reindex": lambda: main.resume_reindex(),
    "http_request": lambda: main.http_request(http()),
    "http_request_update": lambda: main.http_request_update(http("POST")),
}

# A refusal says why: the caller is not signed in, holds no right to it, or is not who the listing belongs to.
REFUSAL = re.compile(r"(?i)unauthori[sz]ed|not the owner|sign in|admins only|controller|reviewer|license|licence|"
                     r"suspended|not allowed|only the|permission|not a publisher|may not|belongs to another")
# Reads of the caller's own rows: an empty answer, or no licence, is the answer for whoever has none, not a refusal.
OWN = {"get_my_extensions", "get_my_codices", "get_my_assistants", "get_my_purchases", "my_likes",
       "get_license_status", "get_my_transfer_offers"}


def answer(reply, own=False):
    """``allowed`` or ``refused``, read from a method's reply; ``error: …`` for a failure that is not a refusal. A read
    of the caller's ``own`` rows is allowed whatever it finds."""
    reply = drive(reply)
    if own:
        return "allowed"
    if isinstance(reply, str):
        try:
            reply = json.loads(reply)
        except ValueError:
            return "allowed"
    if isinstance(reply, dict):
        for rows in ("listings", "users"):
            if rows in reply and "next_cursor" in reply:  # a page: refused callers get an empty one
                return "allowed" if reply[rows] else "refused"
        if "Err" in reply:
            message = str(reply["Err"])
            return "refused" if REFUSAL.search(message) else f"error: {message[:100]}"
        if set(reply) == {"error"}:  # a JSON text reply that is only an error
            message = str(reply["error"])
            return "refused" if REFUSAL.search(message) else f"error: {message[:100]}"
        if reply.get("success") is False or reply.get("ok") is False:
            message = str(reply.get("error", ""))
            return "refused" if REFUSAL.search(message) else f"error: {message[:100]}"
        return "allowed"
    if isinstance(reply, list):
        return "allowed" if reply else "refused"
    return "allowed"


def table():
    rows, columns = {}, None
    for line in TABLE.read_text().splitlines():
        if not line.startswith("| ") or line.startswith("|---"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if cells[0] == "method":
            columns = cells[1:-1]
            continue
        rows[cells[0]] = dict(zip(columns, cells[1:-1]))
    return rows, columns


ROWS, COLUMNS = table()
CELLS = [(method, column) for method in ROWS for column in COLUMNS]


def did_methods():
    service = DID.read_text().split("service :", 1)[1]
    return set(re.findall(r"^\s*\"?([a-z_][a-z0-9_]*)\"?\s*:", service, re.M)) - ADDED_BY_BUILD


def test_every_method_of_the_did_has_a_row_and_every_row_a_method():
    assert set(CALLS) == {name.split("[")[0].strip() for name in ROWS}
    assert {name.split("[")[0].strip() for name in ROWS} == did_methods()


def test_the_columns_are_the_callers():
    assert COLUMNS == list(PRINCIPALS)


@pytest.mark.parametrize("method, column", CELLS)
def test_cell(method, column, monkeypatch):
    set_up(monkeypatch)
    expected = ROWS[method][column]
    act_as(column)
    before = dict(conftest._storage.data)
    name = method.split("[")[0].strip()
    got = answer(CALLS[name](), own=name in OWN)
    assert got == expected, f"{method} as {column}: {got}"
    if expected == "refused":
        assert conftest._storage.data == before, f"{method} as {column} changed what is stored"
