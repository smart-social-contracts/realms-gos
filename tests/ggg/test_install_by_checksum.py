"""An install that names a ``checksum`` runs only on a package with that digest, whose manifest is the package the call
names. The name approves that digest and nothing else when a vote names it (GGG, "Decisions": the vote decides under
the rule fixed when it opened) or when the founder decides alone during setup; any other call still meets the trust
policy. A codex of the registry takes the same ``checksum`` beside ``codex`` and ``version``; a checksum with a
``url``, or with no ``codex``, is that of what is at the address (a change list, or a package's list), and a ``codex``
and ``version`` beside it are what the package must be."""

import json

import pytest

import asset_canister
import fake_chain
import ggg_api
import world
from ggg import Codex, Department, Extension, Proposal, Realm
from kit import call, ok
from test_package_digest import MANIFEST, b64, digest_of_files, package, serve, serve_codex

FOUR = ("alice", "bob", "dana", "carla")
OTHER = "sha256:" + "0" * 64


def unapproved():
    return serve(approval={"approved": False, "status": "unapproved"})


def install(**args):
    return call("extension_install", "ctl", extension="board", version="1.0.0", **args)


def by_vote(op, args):
    """``op`` with ``args`` as the action of a realm-wide proposal every member accepts; the proposal's row."""
    ok("governance_update", "ctl", voting_window=0)
    pid = ok("proposal_create", "alice", title="Install", action={"op": op, "args": args})["proposal"]
    for voter in FOUR:
        if Proposal[pid].status != "voting":
            break
        ok("proposal_vote", voter, proposal=pid, choice="yes")
    return Proposal[pid]


def launched_with_a_direct_root():
    Realm["1"].status = "alpha"
    world.policy(Department["Administration"], 1, 1)


def test_in_setup_the_founders_call_that_names_the_digest_installs_a_package_the_marketplace_never_saw():
    held, stored = unapproved()
    digest = digest_of_files(package(held))
    out = install(checksum=digest)
    assert out["ok"] and out["approved_by"] == "setup" and out["digest"] == digest, out
    assert Extension["board"].digest == digest and len(asset_canister.stored(stored)) == 2


@pytest.mark.parametrize("origin", ["task", "extension", "codex"])
def test_in_setup_a_call_that_is_not_the_founders_own_still_meets_the_trust_policy(origin):
    from core import op

    held, stored = unapproved()
    args = {"extension": "board", "version": "1.0.0", "checksum": digest_of_files(package(held))}
    fake_chain.state["caller"] = "ctl"
    out = json.loads(op.run(op.dispatch("extension_install", json.dumps(args), origin=origin,
                                        declared=("extension_install",))))
    assert not out["ok"] and "not approved by the marketplace" in out["error"], out
    assert Extension["board"] is None and stored.calls == []


def test_a_checksum_the_package_does_not_have_installs_nothing_and_names_both_digests():
    held, stored = serve()  # approved by the marketplace: the checksum still decides
    out = install(checksum=OTHER)
    digest = digest_of_files(package(held))
    assert not out["ok"] and f"is {digest}, not the {OTHER} the call names" in out["error"], out
    assert Extension["board"] is None and stored.calls == []


def test_with_a_checksum_the_manifest_must_be_the_package_the_call_names():
    held, stored = unapproved()
    held["manifest.json"] = json.dumps({**MANIFEST, "name": "other"}).encode()
    out = install(checksum=digest_of_files(package(held)))
    assert not out["ok"] and "manifest.json is 'other' '1.0.0', not the 'board' '1.0.0' the call names" in out["error"]
    held["manifest.json"] = json.dumps({**MANIFEST, "name": "board", "version": "9.9.9"}).encode()
    out = install(checksum=digest_of_files(package(held)))
    assert not out["ok"] and "not the 'board' '1.0.0' the call names" in out["error"], out
    assert Extension["board"] is None and stored.calls == []


@pytest.mark.parametrize("named", ["sha256:" + "A" * 64, "sha256:abc", "md5:" + "0" * 64, 5, None, ""])
def test_a_checksum_that_is_no_digest_is_refused_before_anything_is_fetched(named):
    unapproved()
    out = install(checksum=named)
    assert not out["ok"] and "checksum is sha256:<64 hex digits>" in out["error"], out
    assert fake_chain.state["peers"]["registry"].calls == []


def test_a_vote_that_names_the_digest_approves_it_and_nothing_else():
    held, stored = unapproved()
    digest = digest_of_files(package(held))
    row = by_vote("extension_install", {"extension": "board", "version": "1.0.0", "checksum": digest})
    assert row.status == "executed" and row.result["approved_by"] == f"vote {row.id}", row.result
    assert Extension["board"].digest == digest
    held["frontend/i18n/en.json"] = b"{}"  # other bytes: the same vote's checksum no longer installs anything
    row = by_vote("extension_install", {"extension": "board", "version": "1.0.0", "checksum": digest})
    assert row.status == "failed" and f"not the {digest} the call names" in row.result["error"], row.result


def test_after_the_launch_a_direct_call_with_a_checksum_still_meets_the_trust_policy():
    held, stored = unapproved()
    launched_with_a_direct_root()
    digest = digest_of_files(package(held))
    out = install(checksum=digest)
    assert not out["ok"] and "not approved by the marketplace" in out["error"], out
    ok("realm_configure_trust_policy", "ctl", trusted_approvers=[digest])
    assert install(checksum=digest)["approved_by"] == digest


def test_without_a_checksum_the_trust_policy_decides_as_before():
    unapproved()
    out = install()
    assert not out["ok"] and "not approved by the marketplace" in out["error"], out


def test_an_extension_install_that_names_a_checksum_shows_it_to_the_voters():
    from api.proposals import proposing_action

    held, _ = unapproved()
    digest = digest_of_files(package(held))
    action = {"op": "extension_install", "args": {"extension": "board", "version": "1.0.0", "checksum": digest}}
    shown = {line["label"]: line["value"] for line in proposing_action("alice", {"title": "x", "action": action}, "")}
    assert shown["Package checksum"] == digest and "installs nothing unless" in shown["Checked against"]
    plain = {"op": "extension_install", "args": {"extension": "board", "version": "1.0.0"}}
    assert "Package checksum" not in {line["label"] for line in proposing_action("alice", {"title": "x",
                                                                                           "action": plain}, "")}


# ---- a codex of the registry


def codex_digest(held):
    return digest_of_files(held)  # a codex package: its manifest and hooks


def test_in_setup_a_codex_package_named_with_its_digest_installs_without_the_marketplace():
    held, m = serve_codex(approval={"approved": False, "status": "unapproved"})
    out = ok("codex_install", "ctl", codex="test", version="1.0.0", checksum=codex_digest(held))
    assert Codex[out["codex"]].digest == codex_digest(held)


def test_a_codex_package_that_is_not_the_digest_named_is_not_installed():
    held, m = serve_codex()
    out = call("codex_install", "ctl", codex="test", version="1.0.0", checksum=OTHER)
    assert not out["ok"] and f"not the {OTHER} the call names" in out["error"], out
    assert Codex.count() == 0


def test_with_a_checksum_the_codex_manifest_must_be_the_codex_and_version_named():
    held, m = serve_codex(approval={"approved": False, "status": "unapproved"})
    out = call("codex_install", "ctl", codex="test", version="2.0.0", checksum=codex_digest(held))
    assert not out["ok"] and "not the 'test' '2.0.0' the call names" in out["error"], out


def test_a_vote_that_names_a_codex_package_digest_approves_it():
    held, m = serve_codex(approval={"approved": False, "status": "unapproved"})
    row = by_vote("codex_install", {"codex": "test", "version": "1.0.0", "checksum": codex_digest(held)})
    assert row.status == "executed", row.result
    assert Codex[row.result["codex"]].digest == codex_digest(held)


def test_a_codex_package_with_a_checksum_reads_as_a_package_and_a_url_keeps_it_a_change_list():
    from api.proposals import codex_lines
    from core import change_list

    named = {"codex": "test", "version": "1.0.0", "checksum": OTHER}
    assert change_list.names_package(named) and not change_list.names_change_list(named)
    lines = dict(codex_lines(named))
    assert OTHER in lines["Package checksum"] and "installs nothing unless" in lines["Checked against"]
    assert "Codex source" not in lines
    listed = {**named, "url": "https://example.org/list.json"}
    assert change_list.names_change_list(listed) and not change_list.names_package(listed)
    assert "Codex source" in dict(codex_lines(listed))
    assert change_list.names_change_list({"checksum": OTHER, "url": "https://example.org/list.json"})


def test_ggg_shows_a_codex_package_named_with_its_digest_with_the_digest_kept():
    named = {"codex": "test", "version": "1.0.0", "checksum": OTHER}
    shown = ggg_api.action({"op": "codex_install", "args": named})
    assert shown["Call"]["method"] == "codex_install" and json.loads(shown["Call"]["arg"]) == named
    listed = ggg_api.action({"op": "codex_install", "args": {"checksum": OTHER, "url": "https://example.org/l.json"}})
    assert listed == {"Code": {"url": "https://example.org/l.json", "checksum": OTHER}}
    plain = ggg_api.action({"op": "codex_install", "args": {"codex": "test", "version": "1.0.0"}})
    assert plain["Call"]["method"] == "ggg_codex_install"


URL_ALONE = "a url without its checksum names nothing the realm checks"
CHANGE = {"url": "https://example.org/changes/list.json", "checksum": "sha256:" + "a" * 64}


def test_a_codex_named_with_a_url_and_no_checksum_is_refused_when_filed_and_when_called():
    from ggg import InstallJob
    from kit import denied

    serve_codex()
    before = (Proposal.count(), InstallJob.count())
    args = {"codex": "test", "version": "1.0.0", "url": CHANGE["url"]}
    assert URL_ALONE in denied("proposal_create", "alice", title="Both", action={"op": "codex_install", "args": args})
    assert URL_ALONE in denied("codex_install", "ctl", **args)
    assert (Proposal.count(), InstallJob.count()) == before and Codex.count() == 0


def test_a_name_beside_an_address_is_shown_and_kept_as_what_the_package_must_be():
    from api.proposals import codex_lines
    from core.pending import quoted
    from ggg import InstallJob

    serve_codex()
    ok("governance_update", "ctl", voting_window=0)
    named = {**CHANGE, "codex": "test", "version": "1.0.0"}
    pid = ok("proposal_create", "alice", title="Named", action={"op": "codex_install", "args": named})["proposal"]
    lines = dict(codex_lines(named))
    assert list(lines) == ["Codex source", "Codex checksum", "Installs only if the package is"]
    assert lines["Installs only if the package is"] == quoted("test 1.0.0")
    assert ggg_api.action(Proposal[pid].action) == {"Code": CHANGE}
    for voter in FOUR:
        if Proposal[pid].status != "voting":
            break
        ok("proposal_vote", voter, proposal=pid, choice="yes")
    [job] = InstallJob.load_some(1, 10)
    assert job.proposal == pid and job.change_list == {**CHANGE, "name": "test", "version": "1.0.0"}
    assert Codex.count() == 0  # the address, never the registry's package of that name


def test_the_realm_says_that_it_checks_the_checksum_an_install_names():
    serve_codex()
    assert ok("status", "alice")["installs_by_checksum"] is True


# ---- in setup, the founder's own call approves a named checksum; a delegate's meets the trust policy


@pytest.fixture
def delegated(monkeypatch):
    """A realm in setup whose founder is frank, and claude-conn holding frank's power of attorney over everything,
    with the installs reachable under a grant (a later phase of the rollout enables the setup group)."""
    from core import poa

    monkeypatch.setattr(poa, "ENABLED", poa.ENABLED | {"extension_install", "codex_install"})

    def setup():
        ok("setup_step", "ctl", step="install", network="ic", founder="frank")
        ok("delegation_grant", "frank", delegate="claude-conn", groups=["*"], expires_in=86400)

    return setup


def confirmed(op_name, args, signer="frank"):
    """``op_name`` as a call the founder confirmed from a pending action: dispatched as theirs, as action_approve does."""
    from core import op

    return json.loads(op.run(op.dispatch(op_name, json.dumps(args), origin="confirmed", signer=signer)))


EXTENSION = {"extension": "board", "version": "1.0.0"}
CODEX = {"codex": "test", "version": "1.0.0"}


def test_in_setup_the_founders_own_call_approves_a_named_extension_digest(delegated):
    held, stored = unapproved()
    delegated()
    assert ok("extension_install", "frank", **EXTENSION, checksum=digest_of_files(package(held)))["approved_by"] == "setup"


def test_in_setup_a_call_the_founder_confirmed_approves_a_named_extension_digest(delegated):
    held, stored = unapproved()
    delegated()
    out = confirmed("extension_install", {**EXTENSION, "checksum": digest_of_files(package(held))})
    assert out["ok"] and out["approved_by"] == "setup", out


def founder_votes(pid):
    for voter in ("frank", *FOUR):
        if Proposal[pid].status != "voting":
            break
        call("proposal_vote", voter, proposal=pid, choice="yes")
    return Proposal[pid]


def test_in_setup_a_delegates_call_that_names_a_digest_installs_nothing_until_a_vote(delegated):
    """A delegate's governed call is a proposal, in setup too (core.op): naming the checksum approves nothing, and the
    vote that accepts the proposal is the approval."""
    held, stored = unapproved()
    delegated()
    ok("governance_update", "frank", voting_window=0)
    digest = digest_of_files(package(held))
    out = ok("extension_install", "claude-conn", on_behalf_of="frank", **EXTENSION, checksum=digest)
    assert out["requires_vote"] and Extension["board"] is None and stored.calls == []
    row = founder_votes(out["proposal"])
    assert row.status == "executed" and row.result["approved_by"] == f"vote {row.id}", row.result


def test_in_setup_a_delegates_call_with_a_pinned_digest_is_a_proposal_as_well(delegated):
    held, stored = unapproved()
    delegated()
    digest = digest_of_files(package(held))
    ok("realm_configure_trust_policy", "ctl", trusted_approvers=[digest])
    out = ok("extension_install", "claude-conn", on_behalf_of="frank", **EXTENSION, checksum=digest)
    assert out["requires_vote"] and Extension["board"] is None


def test_a_delegates_call_that_would_run_directly_is_never_the_setup_authority(delegated):
    """Should a delegate's install ever run directly, naming the digest still approves nothing: it meets the trust
    policy, and the refusal says the founder can install it."""
    from api import extensions
    from core.op import Call

    unapproved()
    delegated()
    founder_call, shell_call = Call("frank", "frank", "user"), Call("ctl", "ctl", "shell")
    delegate_call = Call("frank", "claude-conn", "user", grant="D-1")
    task_call, extension_call = Call("frank", "frank", "task"), Call("frank", "frank", "extension")
    assert extensions.setup_authority(founder_call) and extensions.setup_authority(shell_call)
    assert not any(extensions.setup_authority(x) for x in (delegate_call, task_call, extension_call))
    assert extensions.setup_authority(Call("frank", "frank", "confirmed"))
    gen = extensions.trusted_or_founder(delegate_call, OTHER, OTHER, "ext/board/1.0.0", "0" * 64)
    with pytest.raises(extensions.Forbidden, match="the founder can install it, or confirm it"):
        while True:
            next(gen)
    Realm["1"].status = "alpha"
    assert not extensions.setup_authority(founder_call)  # after the launch only a vote approves


def test_in_setup_the_founders_own_call_approves_a_named_codex_digest(delegated):
    held, m = serve_codex(approval={"approved": False, "status": "unapproved"})
    delegated()
    out = ok("codex_install", "frank", **CODEX, checksum=codex_digest(held))
    assert Codex[out["codex"]].digest == codex_digest(held)


def test_in_setup_a_call_the_founder_confirmed_approves_a_named_codex_digest(delegated):
    held, m = serve_codex(approval={"approved": False, "status": "unapproved"})
    delegated()
    out = confirmed("codex_install", {**CODEX, "checksum": codex_digest(held)})
    assert out["ok"], out


def test_in_setup_a_delegates_codex_install_that_names_a_digest_installs_nothing_until_a_vote(delegated):
    held, m = serve_codex(approval={"approved": False, "status": "unapproved"})
    delegated()
    ok("governance_update", "frank", voting_window=0)
    out = ok("codex_install", "claude-conn", on_behalf_of="frank", **CODEX, checksum=codex_digest(held))
    assert out["requires_vote"] and Codex.count() == 0
    row = founder_votes(out["proposal"])
    assert row.status == "executed" and Codex[row.result["codex"]].digest == codex_digest(held), row.result


def test_after_the_launch_a_vote_still_approves_a_named_digest_whoever_filed_it():
    held, stored = unapproved()
    Realm["1"].status = "alpha"
    row = by_vote("extension_install", {**EXTENSION, "checksum": digest_of_files(package(held))})
    assert row.status == "executed" and row.result["approved_by"] == f"vote {row.id}", row.result
