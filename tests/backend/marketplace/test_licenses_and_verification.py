"""Unit tests for api/licenses.py, api/config.py, api/verification.py."""

import pytest

from marketplace_backend.api import config as cfg_api
from marketplace_backend.api import extensions as ext_api
from marketplace_backend.api import licenses as lic_api
from marketplace_backend.api import verification as ver_api
from marketplace_backend.core import models

from .conftest import grant_license


def _create_ext(extension_id="voting", developer="dev-1", **overrides):
    """Publish a listing, licensing ``developer`` first — publishing is gated."""
    grant_license(developer)
    return ext_api.create_extension(**{**dict(
        developer=developer,
        extension_id=extension_id,
        name=extension_id,
        description="",
        version="0.1.0",
        price_e8s=0,
        icon="",
        categories="other",
        screenshots="",
        file_registry_canister_id="rrkah-fqaaa-aaaaa-aaaaq-cai",
        file_registry_namespace=f"ext/{extension_id}/0.1.0",
    ), **overrides})


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

def test_only_controller_can_set_config(as_caller):
    as_caller("anon-1", controller=False)
    r = cfg_api.set_file_registry_canister_id("nfs6d-saaaa-aaaae-qkjya-cai")
    assert r["success"] is False

    as_caller("admin", controller=True)
    r2 = cfg_api.set_file_registry_canister_id("nfs6d-saaaa-aaaae-qkjya-cai")
    assert r2["success"] is True
    assert cfg_api.get_file_registry_canister_id() == "nfs6d-saaaa-aaaae-qkjya-cai"


def test_only_controller_can_set_casals_frontend(as_caller):
    as_caller("anon-1", controller=False)
    r = cfg_api.set_casals_frontend_canister_id("nfs6d-saaaa-aaaae-qkjya-cai")
    assert r["success"] is False

    as_caller("admin", controller=True)
    r2 = cfg_api.set_casals_frontend_canister_id("nfs6d-saaaa-aaaae-qkjya-cai")
    assert r2["success"] is True
    assert cfg_api.get_casals_frontend_canister_id() == "nfs6d-saaaa-aaaae-qkjya-cai"


def test_init_config_from_args_idempotent(as_caller):
    cfg_api.init_config_from_args("fr-1", "billing-1")
    assert cfg_api.get_file_registry_canister_id() == "fr-1"
    assert cfg_api.get_billing_service_principal() == "billing-1"
    # Empty strings don't clobber
    cfg_api.init_config_from_args("", "")
    assert cfg_api.get_file_registry_canister_id() == "fr-1"


def test_default_license_pricing():
    p = cfg_api.get_license_pricing()["pricing"]
    assert p["license_price_usd_cents"] == cfg_api.DEFAULT_LICENSE_PRICE_USD_CENTS
    assert p["license_duration_seconds"] == cfg_api.DEFAULT_LICENSE_DURATION_SECONDS
    assert p["license_price_usd_cents"] == 2000
    assert p["license_duration_seconds"] == 30 * 24 * 3600


def test_migrates_legacy_yearly_license_pricing(as_caller):
    as_caller("admin", controller=True)
    cfg_api.set_license_pricing(9900, 365 * 24 * 3600)
    p = cfg_api.get_license_pricing()["pricing"]
    assert p["license_price_usd_cents"] == 2000
    assert p["license_duration_seconds"] == 30 * 24 * 3600


# ---------------------------------------------------------------------------
# Licenses
# ---------------------------------------------------------------------------

def test_record_license_payment_rejects_non_billing_principal(as_caller):
    as_caller("ryjl3-tyaaa-aaaaa-aaaba-cai", controller=False)
    cfg_api.set_file_registry_canister_id  # smoke

    # Configure billing principal as someone else.
    as_caller("admin", controller=True)
    cfg_api.set_billing_service_principal("rrkah-fqaaa-aaaaa-aaaaq-cai")

    # Now a different non-controller principal tries.
    as_caller("attacker", controller=False)
    r = lic_api.record_license_payment(
        principal="dev-1", stripe_session_id="cs_x", duration_seconds=86400
    )
    assert r["success"] is False
    assert "Unauthorized" in r["error"]


def test_record_license_payment_works_for_billing_principal(as_caller):
    as_caller("admin", controller=True)
    cfg_api.set_billing_service_principal("ryjl3-tyaaa-aaaaa-aaaba-cai")

    as_caller("ryjl3-tyaaa-aaaaa-aaaba-cai", controller=False)
    r = lic_api.record_license_payment(
        principal="dev-1",
        stripe_session_id="cs_xyz",
        duration_seconds=86400,
        amount_usd_cents=2000,
    )
    assert r["success"] is True
    assert lic_api.has_active_license("dev-1") is True
    # amount_usd_cents persisted for audit trail.
    chk = lic_api.check_license("dev-1")
    assert chk["success"] is True
    assert chk["license"]["last_payment_amount_usd_cents"] == 2000
    assert chk["license"]["last_payment_id"] == "cs_xyz"


def test_a_payment_is_applied_once_and_a_repeated_message_is_answered_as_done(as_caller):
    as_caller("admin", controller=True)

    def paid(session):
        r = lic_api.record_license_payment(principal="dev-1", stripe_session_id=session, duration_seconds=86400)
        assert r["success"] is True
        return r["action"], r["license"]["expires_at"]

    created, first = paid("cs_1")
    models.by_alias(models.DeveloperLicenseEntity, "dev-1").applied_payment_ids = ""  # a row of the release before
    assert (created, paid("cs_1")) == ("created", ("already_applied", first))
    extended, second = paid("cs_2")
    assert extended == "extended" and second > first
    assert paid("cs_1") == paid("cs_2") == ("already_applied", second)
    assert paid("")[0] == paid("")[0] == "extended"  # a payment without an id is not recognised


def test_grant_manual_license_controller_only(as_caller):
    as_caller("anon", controller=False)
    r = lic_api.grant_manual_license(principal="dev-1", duration_seconds=3600, note="hi")
    assert r["success"] is False

    as_caller("admin", controller=True)
    r2 = lic_api.grant_manual_license(principal="dev-1", duration_seconds=3600, note="hi")
    assert r2["success"] is True
    assert lic_api.has_active_license("dev-1") is True


def test_license_expiry(as_caller, advance_time):
    as_caller("admin", controller=True)
    lic_api.grant_manual_license(principal="dev-1", duration_seconds=10, note="short")
    assert lic_api.has_active_license("dev-1") is True
    advance_time(seconds_from_now=20)
    assert lic_api.has_active_license("dev-1") is False


def test_revoke_license_controller_only(as_caller):
    as_caller("admin", controller=True)
    lic_api.grant_manual_license(principal="dev-1", duration_seconds=3600, note="")
    as_caller("anon", controller=False)
    assert lic_api.revoke_license("dev-1")["success"] is False
    as_caller("admin", controller=True)
    assert lic_api.revoke_license("dev-1")["success"] is True
    assert lic_api.has_active_license("dev-1") is False


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------

def test_request_audit_requires_license(as_caller):
    # Publishing itself needs a license, so an unlicensed owner is now only
    # reachable by losing the license after the listing exists.
    as_caller("dev-1", controller=False)
    _create_ext()
    as_caller("admin", controller=True)
    assert lic_api.revoke_license("dev-1")["success"] is True

    as_caller("dev-1", controller=False)
    r = ver_api.request_audit(caller="dev-1", item_kind="ext", item_id="voting")
    assert r["success"] is False
    assert "license" in r["error"].lower()

    # Renew the license, retry.
    as_caller("admin", controller=True)
    lic_api.grant_manual_license(principal="dev-1", duration_seconds=3600, note="")
    as_caller("dev-1", controller=False)
    r2 = ver_api.request_audit(caller="dev-1", item_kind="ext", item_id="voting")
    assert r2["success"] is True
    assert r2["verification_status"] == "pending_audit"


def test_request_audit_only_owner(as_caller):
    as_caller("admin", controller=True)
    lic_api.grant_manual_license(principal="dev-2", duration_seconds=3600, note="")
    as_caller("dev-1", controller=False)
    _create_ext(developer="dev-1")
    as_caller("dev-2", controller=False)
    r = ver_api.request_audit(caller="dev-2", item_kind="ext", item_id="voting")
    assert r["success"] is False
    assert "owner" in r["error"].lower()


def test_set_verification_status_reviewers_only(as_caller):
    _create_ext()
    as_caller("anon", controller=False)
    r = ver_api.set_verification_status(item_kind="ext", item_id="voting", status="verified", notes="x")
    assert r["success"] is False
    assert "reviewers only" in r["error"]

    # An appointed reviewer decides without holding the canister's upgrade key.
    as_caller("admin", controller=True)
    assert cfg_api.add_reviewer("reviewer-1")["success"] is True
    as_caller("reviewer-1", controller=False)
    r2 = ver_api.set_verification_status(item_kind="ext", item_id="voting", status="rejected", notes="ok")
    assert r2["success"] is True
    e = ext_api.get_extension_details("voting")["extension"]
    assert e["verification_status"] == "rejected"
    assert e["verification_notes"] == "ok"


def test_set_verification_status_validates_status(as_caller):
    _create_ext()
    as_caller("admin", controller=True)
    r = ver_api.set_verification_status(item_kind="ext", item_id="voting", status="bogus", notes="")
    assert r["success"] is False


def test_list_pending_audits_reviewers_only(as_caller):
    # Both queued statuses belong in the queue: a fresh submission sits in
    # pending_review, and an audit request moves a listing to pending_audit.
    _create_ext("voting")
    _create_ext("treasury")
    as_caller("dev-1", controller=False)
    assert ver_api.request_audit(
        caller="dev-1", item_kind="ext", item_id="treasury"
    )["success"] is True

    as_caller("anon", controller=False)
    assert ver_api.list_pending_audits() == []

    as_caller("admin", controller=True)
    cfg_api.add_reviewer("reviewer-1")
    as_caller("reviewer-1", controller=False)
    rows = ver_api.list_pending_audits()
    assert {row["item_id"] for row in rows} == {"voting", "treasury"}


# ── sheet-driven grants (admin_grant_license / admin_status) ─────────────────


def test_json_grant_is_admin_only(as_caller):
    as_caller("op-1", controller=False)
    r = lic_api.grant_publisher_from_json('{"principal": "op-1", "duration_seconds": 3600}')
    assert r["success"] is False and "admins only" in r["error"]
    assert lic_api.has_active_license("op-1") is False


def test_json_grant_licenses_the_principal_and_reads_back_in_status(as_caller):
    as_caller("conductor", controller=True)
    r = lic_api.grant_publisher_from_json('{"principal": "op-1", "duration_seconds": 315360000, "note": "sheet", "reviewer": true}')
    assert r["success"] is True and r["reviewer"] is True
    assert lic_api.has_active_license("op-1") is True
    assert lic_api.publishing_status() == {"reviewers": ["op-1"], "admins": [], "licensed": ["op-1"], "names": []}


def test_json_grant_is_idempotent_for_the_same_principal(as_caller):
    as_caller("conductor", controller=True)
    lic_api.grant_publisher_from_json('{"principal": "op-1", "duration_seconds": 3600, "reviewer": true}')
    lic_api.grant_publisher_from_json('{"principal": "op-1", "duration_seconds": 3600, "reviewer": true}')
    assert lic_api.publishing_status() == {"reviewers": ["op-1"], "admins": [], "licensed": ["op-1"], "names": []}


def test_json_grant_without_reviewer_flag_only_licenses(as_caller):
    as_caller("conductor", controller=True)
    lic_api.grant_publisher_from_json('{"principal": "op-1", "duration_seconds": 3600}')
    assert lic_api.publishing_status() == {"reviewers": [], "admins": [], "licensed": ["op-1"], "names": []}


def _local_sheet_rows(*methods):
    """The local sheet's config rows for ``methods``, with their principals filled in as the conductor does."""
    import json
    from pathlib import Path

    sheet = json.loads((Path(__file__).resolve().parents[3] / "casals.local.json").read_text())
    found = []

    def walk(node):
        if isinstance(node, dict):
            if node.get("method") in methods:
                found.append(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(sheet)
    fill = {"$principal:operator": "op-1", "$principal:reviewer": "reviewer-1"}
    return [(row["method"], json.dumps({k: fill.get(v, v) for k, v in row["args"].items()})) for row in found]


def test_the_local_sheets_publisher_and_reviewer_rows_run_again_without_change(as_caller):
    """The conductor runs every row each time: a second run succeeds and takes no reviewer seat away, also from an
    operator who still holds one from an earlier sheet."""
    run = {"admin_grant_publisher": lic_api.grant_publisher_from_json,
           "admin_add_reviewer": cfg_api.add_reviewer_from_json}
    rows = _local_sheet_rows(*run)
    assert sorted(method for method, _ in rows) == ["admin_add_reviewer", "admin_grant_publisher"]
    as_caller("conductor", controller=True)
    cfg_api.add_reviewer("op-1")
    for _ in range(2):
        for method, args in rows:
            assert run[method](args)["success"] is True, method
        assert lic_api.publishing_status() == {"reviewers": ["op-1", "reviewer-1"], "admins": [],
                                               "licensed": ["op-1"], "names": []}
    assert lic_api.has_active_license("reviewer-1") is False


def test_json_grant_rejects_bad_input(as_caller):
    as_caller("conductor", controller=True)
    assert lic_api.grant_publisher_from_json("not json")["success"] is False
    assert lic_api.grant_publisher_from_json('{"duration_seconds": 5}')["success"] is False
    assert lic_api.grant_publisher_from_json('{"principal": "x", "duration_seconds": 0}')["success"] is False
    assert lic_api.grant_publisher_from_json('{"principal": "x", "duration_seconds": "soon"}')["success"] is False


def test_status_omits_expired_licenses(as_caller):
    as_caller("conductor", controller=True)
    lic_api.grant_publisher_from_json('{"principal": "old", "duration_seconds": 1}')
    lic_api.grant_publisher_from_json('{"principal": "new", "duration_seconds": 3600}')
    from .conftest import mock_ic
    mock_ic.time.return_value += 10 * 1_000_000_000
    assert lic_api.publishing_status()["licensed"] == ["new"]


@pytest.mark.parametrize("kind,item_id", [("ext", "voting"), ("codex", "syntropia/membership"),
                                          ("assistant", "smart-social-contracts/ashoka")])
def test_verified_is_written_by_a_review_that_stamps_the_package_alone(as_caller, kind, item_id):
    """set_verification_status puts a listing back to pending_review or rejects it, never verifies it: a listing is
    verified when review_listing stamped its package on the file registry."""
    from .test_assistants import _create as create_assistant
    from .test_codices import _create as create_codex

    as_caller("dev-1")
    {"ext": _create_ext, "codex": create_codex, "assistant": create_assistant}[kind]()
    as_caller("admin", controller=True)
    assert cfg_api.add_reviewer("reviewer-1")["success"]
    as_caller("reviewer-1", controller=False)
    refused = ver_api.set_verification_status(item_kind=kind, item_id=item_id, status="verified", notes="")
    assert refused["success"] is False and "use review_listing" in refused["error"]
    assert ver_api._get_listing(kind, item_id).verification_status == "pending_review"
    for status in ("rejected", "pending_review"):
        assert ver_api.set_verification_status(item_kind=kind, item_id=item_id, status=status, notes="")["success"]


@pytest.mark.parametrize("kind,item_id", [("ext", "voting"), ("codex", "syntropia/membership"),
                                          ("assistant", "smart-social-contracts/ashoka")])
def test_an_update_or_a_decision_that_a_field_refuses_changes_nothing(as_caller, kind, item_id):
    from .conftest import mark_verified
    from .test_assistants import _create as create_assistant
    from .test_codices import _create as create_codex

    create = {"ext": _create_ext, "codex": create_codex, "assistant": create_assistant}[kind]
    as_caller("dev-1")
    create()
    mark_verified(kind, item_id)
    stored = ver_api._get_listing(kind, item_id).serialize()
    for refused in ({"file_registry_namespace": "n" * 257}, {"icon": 5}, {"categories": "c" * 1025}):
        with pytest.raises((ValueError, TypeError)):
            create(name="Another", version="0.2.0", **refused)
        assert ver_api._get_listing(kind, item_id).serialize() == stored
    as_caller("admin", controller=True)
    with pytest.raises(ValueError, match="verification_notes"):
        ver_api.set_verification_status(item_kind=kind, item_id=item_id, status="rejected", notes="n" * 1025)
    assert ver_api._get_listing(kind, item_id).serialize() == stored
    assert create(name="Another", version="0.2.0")["success"]
    after = ver_api._get_listing(kind, item_id)
    assert (after.name, after.version, after.verification_status) == ("Another", "0.2.0", "pending_review")


def test_a_payment_that_a_field_refuses_extends_no_license():
    grant_license("dev-1")
    stored = lic_api.by_alias(lic_api.DeveloperLicenseEntity, "dev-1").serialize()
    for refused in ({"stripe_session_id": "s" * 129}, {"payment_method": "m" * 33}, {"note": "n" * 513}):
        with pytest.raises(ValueError):
            lic_api._apply_license_payment(**{"principal": "dev-1", "stripe_session_id": "cs", "duration_seconds": 60, **refused})
        assert lic_api.by_alias(lic_api.DeveloperLicenseEntity, "dev-1").serialize() == stored
