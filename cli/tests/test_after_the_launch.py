"""After the launch a realm files what its codex puts to a vote as a proposal: the CLI says "proposed", casts the yes
of a founder who may vote, and never reports as done what is only proposed."""

import json
from pathlib import Path
from unittest.mock import patch

from realms.cli.commands import import_data, local, new
from realms.cli.realm_api import outcome

TEMPLATE = Path(__file__).resolve().parents[1] / "realms" / "templates" / "codex" / "manifest.json"
FILED = {"ok": True, "proposal": "P-7", "requires_vote": True}


def realm(**replies):
    """``call(op, args, read=False)`` answering each operation with ``replies``, and the calls it was given."""
    calls = []

    def call(op, args=None, read=False):
        calls.append((op, args))
        return replies.get(op, {"ok": True})

    return call, calls


# ---- what became of a call


def test_a_call_that_ran_is_done():
    assert outcome({"ok": True, "user": "bob"}) == (True, "done")


def test_a_filed_call_is_proposed_and_nobody_votes_unasked():
    call, calls = realm()
    assert outcome(FILED, call) == (False, "proposed, number P-7")
    assert calls == []


def test_the_founders_yes_carries_out_what_only_they_vote_on():
    call, calls = realm(proposal_get={"ok": True, "proposal": {"status": "executed"}})
    assert outcome(FILED, call, vote=True) == (True, "proposed, number P-7, voted yes: carried out")
    assert ("proposal_vote", {"proposal": "P-7", "choice": "yes"}) in calls


def test_a_proposal_that_needs_more_votes_says_until_when_it_is_open():
    call, _ = realm(proposal_get={"ok": True, "proposal": {"status": "voting", "deadline": 1_790_000_000}})
    ran, said = outcome(FILED, call, vote=True)
    assert not ran and said.startswith("proposed, number P-7, voted yes: open until ") and "more votes" in said


def test_a_refused_yes_and_a_proposal_that_ended_otherwise_are_said():
    call, _ = realm(proposal_vote={"ok": False, "error": "you were not a member when it opened"})
    assert outcome(FILED, call, vote=True) == (
        False, "proposed, number P-7; voting yes was refused: you were not a member when it opened")
    call, _ = realm(proposal_get={"ok": True, "proposal": {"status": "failed", "result": {"error": "no funds"}}})
    assert outcome(FILED, call, vote=True) == (False, "proposed, number P-7, voted yes: it ended failed (no funds)")


# ---- realms new


def calls_to(replies):
    calls = []

    def call_op(backend, name, args=None, **kw):
        calls.append((name, args))
        return replies.get(name, {"ok": True})

    return call_op, calls


def test_a_stage_call_the_realm_files_says_proposed_and_has_not_run(capsys):
    call_op, calls = calls_to({"realm_configure": FILED})
    with patch.object(new, "call_op", call_op):
        reply = new._realm_op("be-1", "realm_configure", {"open_registration": True}, "staging", "dev", stage="config")
    assert reply["ran"] is False and [name for name, _ in calls] == ["realm_configure"]  # no vote off this machine
    assert "realm_configure: proposed, number P-7" in capsys.readouterr().out


def test_on_this_machine_the_founder_votes_for_what_a_stage_filed():
    call_op, calls = calls_to({"realm_configure": FILED,
                               "proposal_get": {"ok": True, "proposal": {"status": "executed"}}})
    with patch.object(new, "call_op", call_op):
        assert new._realm_op("be-1", "realm_configure", {}, "local", "dev", stage="config")["ran"] is True
    assert ("proposal_vote", {"proposal": "P-7", "choice": "yes"}) in calls


def test_a_co_admin_whose_role_is_only_proposed_is_not_called_an_admin(capsys):
    call_op, _ = calls_to({"role_assign": FILED})
    with patch.object(new, "call_op", call_op):
        new.register_admin_principal("carol", "be-1", "staging", "dev")
    out = capsys.readouterr().out
    assert "role_assign: proposed, number P-7" in out and "is not an admin yet" in out
    assert "(admin profile)" not in out


def test_members_of_a_realm_with_closed_registration_join_with_an_invite_the_deployer_makes():
    call_op, calls = calls_to({"invite_create": {"ok": True, "invite": {"id": "i", "code": "JOIN-2"}}})
    ran = type("Done", (), {"returncode": 0, "stdout": "", "stderr": ""})()
    with patch.object(new, "call_op", call_op), patch.object(new.shutil, "which", return_value="/bin/geister"), \
            patch.object(new, "_existing_geister_indexes", return_value=[]), \
            patch.object(new, "_run", return_value=ran), \
            patch.object(new, "resolve_identity_principal", return_value="p"):
        new.join_geister_members({"members": 2, "open_registration": False}, "be-1", "local", "dev")
    assert calls[0] == ("invite_create", {"max_uses": 2, "expires_in": 3600})
    assert [args for name, args in calls if name == "realm_join"] == [{"code": "JOIN-2"}] * 2


def test_the_members_invite_is_made_before_the_launch_once(monkeypatch):
    call_op, calls = calls_to({"invite_create": {"ok": True, "invite": {"id": "i", "code": "JOIN-2"}}})
    monkeypatch.setattr(new, "call_op", call_op)
    merged = {"members": 2, "open_registration": False}
    for _ in ("before the launch", "in the members stage"):
        new.ensure_members_invite(merged, "be-1", "local", "dev")
    assert merged["invite_codes"] == ["JOIN-2"] and [name for name, _ in calls] == ["invite_create"]
    for none_needed in ({"members": 0}, {"members": 2, "open_registration": True}, {"members": 2, "invite_codes": ["X"]}):
        new.ensure_members_invite(none_needed, "be-1", "local", "dev")
    assert len(calls) == 1


# ---- realms local


def test_local_add_admin_says_when_the_admin_role_waits_for_the_realms_vote(capsys):
    replies = {"role_assign": FILED, "proposal_get": {"ok": True, "proposal": {"status": "voting", "deadline": 0}}}
    with patch.object(local, "require_state", return_value={}), \
            patch.object(local, "op", lambda state, name, args=None, **kw: replies.get(name, {"ok": True})):
        local.add_admin_command("carol")
    out = capsys.readouterr().out
    assert "role_assign carol: proposed, number P-7, voted yes" in out and "not an admin yet" in out
    assert "✓" not in out


# ---- realms db import


def test_an_import_whose_operations_are_proposed_is_not_called_complete(tmp_path, capsys):
    data = tmp_path / "data.json"
    data.write_text(json.dumps([{"_type": "User", "id": "u1"}]))
    with patch.object(import_data, "realm_op", lambda *a, **kw: FILED if a[1] != "proposal_get" else {"ok": True}):
        import_data.import_data_command(str(data), network="staging")
    out = capsys.readouterr().out
    assert "proposed, number P-7" in out and "Import Data Proposed" in out and "Complete" not in out


def test_an_import_leaves_out_the_founder_profile_of_an_earlier_release():
    rows = [{"id": "founder", "allowed_to": ["realm.configure"]}, {"id": "clerk", "allowed_to": ["request.file"]}]
    calls = list(import_data._operations({"UserProfile": rows, "Department": [{"id": "founder"}]}, 10))
    assert [args.get("profile") or args["department"] for _, args in calls] == ["clerk", "founder"]



# ---- the codex template


def test_the_codex_template_decides_how_its_root_department_decides():
    manifest = json.loads(TEMPLATE.read_text())
    (root,) = manifest["seed"]["departments"]
    assert root["name"] == "Administration" and root["policy"]["m"] >= 2 and root["policy"]["threshold_of"] == "cast"
    assert root["policy"]["quorum"] == manifest["governance"]["quorum_percent"] * 1_000_000
    for removed in ("proposal_types", "activation_requires", "transitions", "proposal_submission"):
        assert removed not in json.dumps(manifest)
