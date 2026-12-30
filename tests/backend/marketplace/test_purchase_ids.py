"""A purchase's id fits its field (128 characters) whatever the principal of the realm that buys and the id of the
listing: it is the purchase's kind, its row and its time."""
from marketplace_backend.api import assistants as asst_api
from marketplace_backend.api import codices as codex_api
from marketplace_backend.api import extensions as ext_api
from marketplace_backend.core.models import PurchaseEntity

from .test_assistants import _create as create_assistant
from .test_codices import _create as create_codex
from .test_extensions import _create as create_extension

REALM = "7fmw5-dyg37-hqjg5-w3eyf-vqz6d-kzune-cfq7l-hawuw-ktesm-e3poz-7ae"  # 63 characters, the longest a principal is
LONG = "x" * 120


def test_a_realm_buys_a_listing_of_the_longest_id(as_caller):
    as_caller("dev-1")
    assert create_extension(extension_id=LONG)["success"]
    assert create_codex(codex_id=f"{LONG[:60]}/{LONG[:60]}")["success"]
    assert create_assistant(assistant_id=f"{LONG[:60]}/{LONG[:59]}y")["success"]
    as_caller(REALM)
    bought = [ext_api.buy_extension(REALM, LONG), codex_api.buy_codex(REALM, f"{LONG[:60]}/{LONG[:60]}"),
              asst_api.buy_assistant(REALM, f"{LONG[:60]}/{LONG[:59]}y")]
    assert all(b["success"] and b["action"] == "created" for b in bought), bought
    assert all(len(b["purchase_id"]) <= 128 for b in bought) and PurchaseEntity.count() == 3
    assert ext_api.buy_extension(REALM, LONG)["action"] == "exists"
