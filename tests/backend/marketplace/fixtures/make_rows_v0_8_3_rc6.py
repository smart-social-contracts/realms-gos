"""Writes marketplace-rows-v0.8.3-rc6.json: the rows the v0.8.3-rc6 marketplace stores, written by its own code
through its own api, as its canister would, and then upgraded as its post_upgrade does.

It runs inside a v0.8.3-rc6 tree, with that release's pins (ic-python-db 0.16.0), not this one:

    git archive v0.8.3-rc6 src/marketplace_backend tests/__init__.py tests/backend/marketplace pyproject.toml \
        | tar -x -C /tmp/rc6
    python3 -m venv /tmp/rc6-venv
    /tmp/rc6-venv/bin/pip install pytest -r /tmp/rc6/src/marketplace_backend/requirements.txt
    cp tests/backend/marketplace/fixtures/make_rows_v0_8_3_rc6.py /tmp/rc6/tests/backend/marketplace/test_make_rows.py
    (cd /tmp/rc6 && ROWS_OUT=$PWD/marketplace-rows-v0.8.3-rc6.json \
        /tmp/rc6-venv/bin/python -m pytest -q tests/backend/marketplace/test_make_rows.py)

test_rows_of_v0_8_3_rc6.py loads the file into this release's code.
"""

import json
import os

from ic_python_db import Database

from marketplace_backend.api import assistants as asst_api
from marketplace_backend.api import codices as codex_api
from marketplace_backend.api import config as cfg_api
from marketplace_backend.api import developers as dev_api
from marketplace_backend.api import extensions as ext_api
from marketplace_backend.api import licenses as lic_api
from marketplace_backend.api import likes as likes_api
from marketplace_backend.api import verification as ver_api
from marketplace_backend.core import models

from .conftest import mock_ic

T0 = 1_796_083_200  # 1 Dec 2026, 00:00 UTC
YEAR = 365 * 24 * 3600
REGISTRY = "nfs6d-saaaa-aaaae-qkjya-cai"
FRONTEND = "rrkah-fqaaa-aaaaa-aaaaq-cai"
BILLING = "ryjl3-tyaaa-aaaaa-aaaba-cai"


def at(seconds):
    mock_ic.time.return_value = (T0 + seconds) * 1_000_000_000


def ok(reply):
    assert isinstance(reply, dict) and reply.get("success") is not False, reply
    return reply


def extension(developer, ext_id, version, registry=REGISTRY, **extra):
    return ok(ext_api.create_extension(
        developer=developer, extension_id=ext_id, name=ext_id.title(), description=f"The {ext_id} extension",
        version=version, price_e8s=0, icon="", categories="governance", screenshots="shots/one.png",
        file_registry_canister_id=registry, file_registry_namespace=f"ext/{ext_id}/{version}",
        download_url=f"https://example.org/{ext_id}.tar.gz", **extra))


def codex(developer, codex_id, version):
    return ok(codex_api.create_codex(
        developer=developer, codex_id=codex_id, realm_type="city", name=codex_id, description="A codex",
        version=version, price_e8s=0, icon="", categories="law", file_registry_canister_id=REGISTRY,
        file_registry_namespace=f"codex/{codex_id}/{version}"))


def assistant(developer, assistant_id, version):
    return ok(asst_api.create_assistant(
        developer=developer, assistant_id=assistant_id, name=assistant_id.title(), description="An assistant",
        version=version, price_e8s=0, pricing_summary="free", icon="", categories="help", runtime="",
        endpoint_url="https://agent.example.org/v1", base_model="", requested_role="", requested_permissions="",
        domains="", languages="en", training_data_summary="", eval_report_url="https://example.org/report.pdf",
        file_registry_canister_id=REGISTRY, file_registry_namespace=f"assistant/{assistant_id}/{version}"))


def review(kind, item_id, status, as_caller):
    as_caller("reviewer")
    ok(ver_api.set_verification_status(item_kind=kind, item_id=item_id, status=status, notes=f"{status} in rc6"))


def test_make_rows(as_caller):
    at(0)
    as_caller("controller", controller=True)
    ok(cfg_api.set_file_registry_canister_id(REGISTRY))
    ok(cfg_api.set_casals_frontend_canister_id(FRONTEND))
    ok(cfg_api.set_billing_service_principal(BILLING))
    ok(cfg_api.set_license_pricing(4900, YEAR))
    ok(cfg_api.add_admin("admin"))
    ok(cfg_api.add_reviewer("reviewer"))
    ok(cfg_api.add_reviewer("operator"))  # today's sheets give the operator a reviewer seat
    ok(lic_api.grant_manual_license(principal="operator", duration_seconds=10 * YEAR, note="operator (sheet)"))
    for name in ("alice", "bob"):
        ok(lic_api.grant_manual_license(principal=name, duration_seconds=YEAR, note="manual grant"))
    ok(lic_api.record_license_payment(principal="carol", stripe_session_id="cs_test_1", duration_seconds=YEAR,
                                      amount_usd_cents=4900, payment_method="stripe", note=""))
    ok(lic_api.grant_manual_license(principal="dan", duration_seconds=60, note="trial"))
    ok(dev_api.set_developer_name("alice", "Alice Labs"))

    at(10)
    extension("alice", "voting", "1.2.0")
    extension("alice", "treasury", "0.3.0")
    extension("bob", "spammy", "0.0.1")
    extension("alice", "retired", "1.0.0")
    extension("operator", "member_dashboard", "1.1.20", registry="")
    codex("bob", "dominion", "1.1.0")
    codex("carol", "acme/agora", "1.0.0")
    assistant("carol", "ashoka", "0.4.2")

    at(20)
    review("ext", "voting", "verified", as_caller)
    review("ext", "spammy", "rejected", as_caller)
    review("ext", "retired", "verified", as_caller)
    review("ext", "member_dashboard", "verified", as_caller)
    review("codex", "dominion", "verified", as_caller)
    ok(ext_api.delist_extension("alice", "retired"))

    at(30)
    for who, kind, item in (("member-1", "ext", "voting"), ("member-2", "ext", "voting"),
                            ("member-1", "codex", "dominion"), ("member-1", "ext", "ghost")):
        as_caller(who)
        ok(likes_api.like_item(who, kind, item))
    ok(ext_api.buy_extension("member-1", "voting"))
    ok(ext_api.buy_extension("member-1", "voting"))  # bought again: no second install
    ok(codex_api.buy_codex("realm-1", "dominion"))
    ok(asst_api.buy_assistant("member-1", "ashoka"))

    at(40)
    as_caller("admin")
    ok(dev_api.set_user_suspended("bob", True, "spam"))

    at(120)  # dan's 60-second trial has run out
    # What rc6's post_upgrade runs
    models.backfill_principal_indexes()
    models.backfill_ranking_indexes()

    with open(os.environ["ROWS_OUT"], "w") as out:
        json.dump({
            "written_by": "realms-gos v0.8.3-rc6 src/marketplace_backend through its api, ic-python-db 0.16.0 "
                          "(fixtures/make_rows_v0_8_3_rc6.py)",
            "time_ns": mock_ic.time.return_value,
            # The storage the database writes to (the one an earlier get_instance() made, if any)
            "rows": dict(sorted(Database.get_instance()._db_storage.items())),
        }, out, indent=1, sort_keys=True)
        out.write("\n")
