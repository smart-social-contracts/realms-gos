"""A canister id a listing or the configuration names is a canister's principal, the billing relay a principal that
signs, and an address a listing names is https. The pages link to and fetch from them, so anything else is refused
where it comes in."""

import base64
import binascii
import random
import sys

import pytest

from marketplace_backend.api import config as config_api

from .test_assistants import _create as create_assistant
from .test_codices import _create as create_codex
from .test_extensions import _create as create_extension

NOT_PRINCIPALS = ["evil.example/x?", "fr-1", "RRKAH-FQAAA-AAAAA-AAAAQ-CAI", "rrkah-fqaaa-aaaaa-aaaaq-caj",
                  "rrkahfqaaaaaaaaaaaaqcai", "javascript:alert(1)"]
SELF_AUTHENTICATING = "7fmw5-dyg37-hqjg5-w3eyf-vqz6d-kzune-cfq7l-hawuw-ktesm-e3poz-7ae"
NOT_CANISTERS = NOT_PRINCIPALS + ["2vxsx-fae", "aaaaa-aa", SELF_AUTHENTICATING]
NOT_HTTPS = ["javascript:alert(1)", "http://example.org/report", "data:text/html,x", "example.org", "https://",
             "https:// example.org"]


@pytest.mark.parametrize("value", NOT_CANISTERS)
def test_a_listing_names_its_registry_by_a_canister_id_or_not_at_all(as_caller, value):
    as_caller("dev-1")
    for create in (create_extension, create_codex, create_assistant):
        r = create(file_registry_canister_id=value)
        assert r["success"] is False and "must be a canister id" in r["error"], create
    assert create_extension(file_registry_canister_id="")["success"]


@pytest.mark.parametrize("value", NOT_HTTPS)
def test_a_listing_names_its_addresses_by_https_or_not_at_all(as_caller, value):
    as_caller("dev-1")
    assert "must be an https:// address" in create_extension(download_url=value)["error"]
    assert "must be an https:// address" in create_assistant(eval_report_url=value)["error"]
    assert "must be an https:// address" in create_assistant(endpoint_url=value)["error"]


def test_https_addresses_and_principals_are_taken(as_caller):
    """Today's use: a listing with its registry's id and https addresses."""
    as_caller("dev-1")
    assert create_extension(download_url="https://example.org/voting.tar.gz")["success"]
    assert create_assistant(eval_report_url="https://example.org/report.pdf",
                            endpoint_url="https://agent.example.org/v1")["success"]


@pytest.mark.parametrize("setter", ["set_file_registry_canister_id", "set_casals_frontend_canister_id"])
@pytest.mark.parametrize("value", NOT_CANISTERS)
def test_the_configuration_names_canisters_by_their_ids(as_caller, setter, value):
    as_caller("controller", controller=True)
    r = getattr(config_api, setter)(value)
    assert r["success"] is False and "must be a canister id" in r["error"]
    assert getattr(config_api, setter)("nfs6d-saaaa-aaaae-qkjya-cai")["success"]


@pytest.mark.parametrize("value", NOT_PRINCIPALS + ["2vxsx-fae", "aaaaa-aa"])
def test_the_configuration_names_the_billing_relay_by_a_principal_that_signs(as_caller, value):
    as_caller("controller", controller=True)
    r = config_api.set_billing_service_principal(value)
    assert r["success"] is False and "must be a principal that signs its calls" in r["error"]
    for principal in (SELF_AUTHENTICATING, "nfs6d-saaaa-aaaae-qkjya-cai", ""):
        assert config_api.set_billing_service_principal(principal)["success"], principal


@pytest.mark.parametrize("text, valid", [
    ("rrkah-fqaaa-aaaaa-aaaaq-cai", True), ("aaaaa-aa", True), ("2vxsx-fae", True),
    ("7fmw5-dyg37-hqjg5-w3eyf-vqz6d-kzune-cfq7l-hawuw-ktesm-e3poz-7ae", True),
    ("", False), ("fr-1", False), ("rrkah-fqaaa-aaaaa-aaaaq-caj", False), ("RRKAH-FQAAA-AAAAA-AAAAQ-CAI", False),
    ("rrkahfqaaaaaaaaaaaaqcai", False), (" rrkah-fqaaa-aaaaa-aaaaq-cai", False),
])
def test_principal_text(text, valid):
    assert config_api.is_principal_text(text) is valid


def _cpython_text_of(raw: bytes) -> str:
    data = binascii.crc32(raw).to_bytes(4, "big") + raw
    letters = base64.b32encode(data).decode().rstrip("=").lower()
    return "-".join(letters[i:i + 5] for i in range(0, len(letters), 5))


def test_principal_text_agrees_with_base32_and_crc32():
    rng = random.Random(7)
    for _ in range(300):
        raw = bytes(rng.randrange(256) for _ in range(rng.randrange(30)))
        text = _cpython_text_of(raw)
        assert config_api.is_principal_text(text), text
        assert config_api.is_canister_id(text) is (bool(raw) and raw[-1] == 1), text
        flipped = text[:-1] + ("a" if text[-1] != "a" else "b")
        assert config_api.is_principal_text(flipped) is False, flipped


def test_the_checks_need_no_c_modules(monkeypatch):
    """A canister has no working base64, binascii or zlib."""
    for name in ("base64", "binascii", "zlib"):
        monkeypatch.setitem(sys.modules, name, None)
    assert config_api.is_canister_id("rrkah-fqaaa-aaaaa-aaaaq-cai")
    assert config_api.canister_refusal("canister_id", "fr-1")
    assert config_api.principal_refusal("principal", SELF_AUTHENTICATING) is None
