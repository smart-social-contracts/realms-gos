"""`realms mundus deploy` asks the installer to check the frontend tarball too, and says "assets ✓" only when the
installer reports that it compared the hash it was sent."""

import json

import pytest

from realms.cli.commands import mundus

BACKEND, FRONTEND = "aa" * 32, "bb" * 32


def test_the_installer_is_asked_to_check_both_the_backend_and_the_frontend():
    assert mundus.expected_hashes_for(BACKEND, FRONTEND) == {"backend_wasm": BACKEND, "frontend_assets": FRONTEND}
    assert mundus.expected_hashes_for(BACKEND, "") == {"backend_wasm": BACKEND}
    manifest = mundus._build_manifest({"name": "r"}, "staging", "upgrade", "https://b", "https://f",
                                      infra={"registry_canister_id": "reg", "installer_canister_id": "inst"},
                                      expected_hashes=mundus.expected_hashes_for(BACKEND, FRONTEND))
    assert manifest["expected_hashes"]["frontend_assets"] == FRONTEND


def _deploy(monkeypatch, capsys, job):
    replies = iter([json.dumps({"success": True, "job_id": "job-1"}),
                    {"Ok": {"job_id": "job-1", "status": "completed", "backend_canister_id": "b-id",
                            "frontend_canister_id": "f-id", **job}}])

    def icp_call(canister, method, arg, network, query=False):
        return next(replies)

    monkeypatch.setattr(mundus, "_icp_call", icp_call)
    monkeypatch.setattr(mundus.time, "sleep", lambda s: None)
    manifest = {"name": "r", "registry_canister_id": "reg", "installer_canister_id": "inst",
                "expected_hashes": {"backend_wasm": BACKEND, "frontend_assets": FRONTEND}}
    assert mundus._submit_and_poll(manifest, "staging")
    return " ".join(capsys.readouterr().out.split())


@pytest.mark.parametrize("job", [{"assets_verified": 1}, {"assets_verified": 1, "expected_assets_hash": ""},
                                 {"assets_verified": 1, "expected_assets_hash": "cc" * 32}],
                         ids=["no hash reported", "an empty hash", "another hash"])
def test_a_deploy_whose_installer_compared_no_hash_says_the_assets_are_not_verified(monkeypatch, capsys, job):
    assert "assets not verified" in _deploy(monkeypatch, capsys, job)


def test_a_deploy_whose_installer_compared_the_hash_it_was_sent_says_nothing_more(monkeypatch, capsys):
    assert "assets not verified" not in _deploy(monkeypatch, capsys,
                                                 {"assets_verified": 1, "expected_assets_hash": FRONTEND})
