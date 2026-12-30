"""status, check_license, admin_status, get_marketplace_config, get_billing_service_principal_q and the role lists tell a stranger only what the public
pages need: the version, whether the caller is a controller, the catalogue's size, whether a principal is licensed and
until when. Who the billing relay, the admins and the reviewers are, what was bought and liked, and a licence's payment
are an admin's to read (controllers count as admins)."""

import json

from marketplace_backend.api import config as config_api

from .conftest import grant_license
from .test_access_table import main
from .test_extensions import _create as create_extension

BILLING = "ryjl3-tyaaa-aaaaa-aaaba-cai"


def _marketplace(as_caller):
    as_caller("controller", controller=True)
    assert "Ok" in main.set_billing_service_principal(BILLING)
    assert config_api.add_admin("admin-1")["success"]
    assert config_api.add_reviewer("reviewer-1")["success"]
    as_caller("dev-1")
    assert create_extension()["success"]  # and dev-1's licence


def test_a_strangers_status_has_what_the_pages_need_and_an_admins_everything(as_caller):
    _marketplace(as_caller)
    as_caller("stranger")
    s = main.status()["Ok"]
    assert (s["status"], s["extensions_count"], s["is_caller_controller"]) == ("ok", 1, False)
    assert (s["billing_service_principal"], s["licenses_count"], s["dependencies"], s["python_version"]) == (
        "", 0, [], "")
    as_caller("admin-1")
    s = main.status()["Ok"]
    assert (s["billing_service_principal"], s["licenses_count"]) == (BILLING, 1) and s["python_version"]


def test_a_licence_tells_a_stranger_whether_and_until_when_and_its_holder_and_admins_the_rest(as_caller):
    _marketplace(as_caller)
    grant_license("dev-1")
    as_caller("stranger")
    lic = main.check_license("dev-1")["Ok"]
    assert lic["is_active"] is True and lic["expires_at"] > 0
    assert (lic["last_payment_id"], lic["last_payment_amount_usd_cents"], lic["payment_method"], lic["note"]) == (
        "", 0, "", "")
    for who in ("dev-1", "admin-1"):
        as_caller(who)
        lic = main.check_license("dev-1")["Ok"]
        assert (lic["payment_method"], lic["note"]) == ("manual", "test license"), who


def test_who_may_publish_review_and_administer_is_an_admins_to_read(as_caller):
    _marketplace(as_caller)
    as_caller("stranger")
    assert json.loads(main.admin_status()) == {"error": "Unauthorized: admins only"}
    assert main.list_admins() == [] and main.list_reviewers() == []
    assert main.get_marketplace_config()["Ok"]["billing_service_principal"] == ""
    for who, controller in (("admin-1", False), ("conductor", True)):
        as_caller(who, controller=controller)
        status = json.loads(main.admin_status())
        assert (status["admins"], status["reviewers"], status["licensed"]) == (["admin-1"], ["reviewer-1"], ["dev-1"])
        assert main.list_admins() == ["admin-1"] and main.list_reviewers() == ["reviewer-1"]
        assert main.get_marketplace_config()["Ok"]["billing_service_principal"] == BILLING


def test_the_billing_relay_is_an_admins_to_read_from_its_own_query_too(as_caller):
    _marketplace(as_caller)
    for who in ("stranger", "dev-1", "reviewer-1", BILLING):
        as_caller(who)
        assert main.get_billing_service_principal_q() == "", who
    for who, controller in (("admin-1", False), ("conductor", True)):
        as_caller(who, controller=controller)
        assert main.get_billing_service_principal_q() == BILLING, who
