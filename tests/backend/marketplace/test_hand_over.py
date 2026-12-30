"""A listing that changes hands moves on the file registry first: the registry gives the new owner every namespace the
former owner publishes in the listing's folder (ext/<first part> for extensions and codices, assistant/<first part>)
and takes them from the former owner (hand_over_package). Then every listing of the former owner in that folder
changes hands, as the registry gives the folder to one developer. A registry that refuses leaves every listing with
its owner, and says why."""
import json

import pytest

from marketplace_backend.api import config as config_api
from marketplace_backend.api import developers as dev_api
from marketplace_backend.api import transfers as transfers_api
from marketplace_backend.core.models import (AssistantListingEntity, CodexListingEntity, ExtensionListingEntity,
                                             TransferOfferEntity)

from .conftest import grant_license, settle
from .test_assistants import _create as create_assistant
from .test_codices import _create as create_codex
from .test_extensions import _create as create_extension

A, B = "dev-1", "dev-2"
REGISTRY = "rrkah-fqaaa-aaaaa-aaaaq-cai"
ADMIN = "admin-1"


class Registry:
    """The file registry's hand_over_package: it keeps what it was asked, and settle answers for it."""

    def __init__(self):
        self.asked = []

    def hand_over_package(self, args):
        self.asked.append(json.loads(args))
        return args


@pytest.fixture
def registry(as_caller, monkeypatch):
    as_caller("controller", controller=True)
    assert config_api.set_file_registry_canister_id(REGISTRY)["success"]
    assert config_api.add_admin(ADMIN)["success"]
    fake = Registry()
    monkeypatch.setattr(dev_api, "FileRegistryHandOverService", lambda principal: fake)
    monkeypatch.setattr(dev_api.Principal, "from_str", staticmethod(lambda v: v), raising=False)
    return fake


def owner(entity_cls, key):
    return str(entity_cls[entity_cls.__alias__, key].developer)


def vault_of_a(as_caller):
    as_caller(A)
    assert create_extension(developer=A, extension_id="vault")["success"]
    assert create_codex(developer=A, codex_id="vault/tools")["success"]
    assert create_extension(developer=A, extension_id="other")["success"]


def test_an_admins_transfer_hands_the_folder_over_on_the_registry_and_every_listing_in_it(as_caller, registry):
    vault_of_a(as_caller)
    as_caller(ADMIN)
    r = settle(dev_api.transfer_listing(ADMIN, "ext", "vault", B), '{"ok": true, "namespaces": ["ext/vault/1.0.0"]}')
    assert r["action"] == "transferred" and r["also"] == ["codex:vault/tools"], r
    assert registry.asked == [{"root": "ext/vault", "from": A, "to": B}]
    assert owner(ExtensionListingEntity, "vault") == B and owner(CodexListingEntity, "vault__tools") == B
    assert owner(ExtensionListingEntity, "other") == A  # another folder


def test_a_registry_that_refuses_leaves_every_listing_with_its_owner(as_caller, registry):
    vault_of_a(as_caller)
    as_caller(ADMIN)
    r = settle(dev_api.transfer_listing(ADMIN, "codex", "vault/tools", B), '{"error": "ext/vault/2.0.0 is not dev-1\'s"}')
    assert r["success"] is False and "did not hand over ext/vault: ext/vault/2.0.0 is not dev-1's" in r["error"]
    assert owner(ExtensionListingEntity, "vault") == A and owner(CodexListingEntity, "vault__tools") == A


def test_an_accepted_offer_hands_the_folder_over_from_the_offerer(as_caller, registry):
    vault_of_a(as_caller)
    as_caller(A)
    assert settle(dev_api.transfer_listing(A, "codex", "vault/tools", B))["action"] == "offered"
    assert registry.asked == []  # an offer moves nothing
    grant_license(B)
    as_caller(B)
    r = settle(transfers_api.accept_listing_transfer(B, "codex", "vault/tools"))
    assert r["action"] == "transferred" and r.get("also") == ["ext:vault"], r
    assert registry.asked == [{"root": "ext/vault", "from": A, "to": B}]
    assert owner(ExtensionListingEntity, "vault") == B and owner(CodexListingEntity, "vault__tools") == B


def test_an_assistants_folder_is_its_own(as_caller, registry):
    as_caller(A)
    assert create_assistant(developer=A, assistant_id="org/helper")["success"]
    assert create_assistant(developer=A, assistant_id="org/other")["success"]
    assert create_extension(developer=A, extension_id="org")["success"]
    as_caller(ADMIN)
    r = settle(dev_api.transfer_listing(ADMIN, "assistant", "org/helper", B))
    assert r["also"] == ["assistant:org/other"] and registry.asked[0]["root"] == "assistant/org"
    assert owner(AssistantListingEntity, "org__other") == B and owner(ExtensionListingEntity, "org") == A


def vault_of_three(as_caller):
    vault_of_a(as_caller)
    assert create_codex(developer=A, codex_id="vault/admin")["success"]


def test_an_offer_names_every_listing_that_goes_along_and_both_sides_read_it(as_caller, registry):
    vault_of_three(as_caller)
    as_caller(A)
    offered = settle(dev_api.transfer_listing(A, "codex", "vault/tools", B))
    assert offered["action"] == "offered" and offered["along"] == "codex:vault/admin, ext:vault"
    assert transfers_api.transfer_offers(A)["by_me"][0]["along"] == "codex:vault/admin, ext:vault"
    assert transfers_api.transfer_offers(B)["to_me"][0]["along"] == "codex:vault/admin, ext:vault"
    grant_license(B)
    as_caller(B)
    r = settle(transfers_api.accept_listing_transfer(B, "codex", "vault/tools"))
    assert r["action"] == "transferred" and r["also"] == ["codex:vault/admin", "ext:vault"], r
    assert {owner(CodexListingEntity, "vault__admin"), owner(ExtensionListingEntity, "vault")} == {B}


def test_an_offer_whose_listings_going_along_changed_is_refused_and_moves_nothing(as_caller, registry):
    vault_of_a(as_caller)
    as_caller(A)
    assert settle(dev_api.transfer_listing(A, "codex", "vault/tools", B))["along"] == "ext:vault"
    assert create_codex(developer=A, codex_id="vault/later")["success"]
    grant_license(B)
    as_caller(B)
    r = settle(transfers_api.accept_listing_transfer(B, "codex", "vault/tools"))
    assert r["success"] is False and "named ext:vault to go along, and codex:vault/later, ext:vault would now" in r["error"]
    assert "makes a new offer" in r["error"] and registry.asked == []
    assert owner(CodexListingEntity, "vault__tools") == A and transfers_api.transfer_offers(B)["to_me"] == []


def test_an_offer_made_before_offers_named_their_listings_goes_with_the_twin_alone(as_caller, registry):
    vault_of_a(as_caller)
    as_caller(A)
    assert settle(dev_api.transfer_listing(A, "ext", "other", B))["action"] == "offered"
    TransferOfferEntity["offer_id", "ext:other"].along = None  # as an offer stored before was
    assert transfers_api.transfer_offers(B)["to_me"][0]["along"] == ""
    grant_license(B)
    as_caller(B)
    assert settle(transfers_api.accept_listing_transfer(B, "ext", "other"))["action"] == "transferred"
    assert settle(dev_api.transfer_listing(A, "codex", "vault/tools", B))["action"] == "offered"
    TransferOfferEntity["offer_id", "codex:vault__tools"].along = None
    r = settle(transfers_api.accept_listing_transfer(B, "codex", "vault/tools"))
    assert r["success"] is False and "named no other listing to go along" in r["error"]
