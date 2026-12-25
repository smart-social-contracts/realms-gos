"""`realms extension reinstall-by-list`: a realm's extensions installed again at the version and digest its release's
list names, checked against the catalog; what the list does not name is left alone."""

import base64
import hashlib
from unittest.mock import patch

import pytest
import typer

from realms.cli.commands import extension_reinstall as reinstall
from realms.cli.package_digest import build_lock

D = {c: "sha256:" + c * 64 for c in "abcdef"}
LISTED = [{"id": "alpha", "kind": "extension", "version": "1.0.0", "digest": D["a"]},
          {"id": "beta", "kind": "extension", "version": "1.0.0", "digest": D["b"]},
          {"id": "gamma", "kind": "extension", "version": "2.0.0", "digest": D["c"]},
          {"id": "delta", "kind": "extension", "version": "1.0.0", "digest": D["d"]},
          {"id": "lex", "kind": "codex", "version": "1.0.0", "digest": D["e"]}]
LOCK = build_lock(LISTED, "0.8.4")
INSTALLED = [{"id": "alpha", "version": "1.0.0", "digest": D["a"]},   # up to date
             {"id": "beta", "version": "1.0.0"},                       # installed before digests were kept
             {"id": "gamma", "version": "1.5.0", "digest": D["f"]},    # another version
             {"id": "delta", "version": "1.0.0", "digest": D["f"]},    # the listed version, another digest
             {"id": "echo", "version": "0.1.0", "digest": D["f"]}]     # the list does not name it


def registry(lock=LOCK):
    """The file registry's queries, holding release/0.8.4/packages.lock.json (none if ``lock`` is None)."""
    def call(method, payload):
        if method == "list_files":
            return [{"path": "packages.lock.json"}] if lock is not None else []
        return {"content_b64": base64.b64encode(lock[payload["offset"]:]).decode(), "eof": True}
    return call


def catalog(sha=hashlib.sha256(LOCK).hexdigest()):
    return lambda: {"success": True, "versions": [{"version": "0.8.4", "packages_lock_sha256": sha}]}


class Realm:
    """A realm's replies: its status, extensions and proposals; ``calls`` holds what it was asked."""

    def __init__(self, status="alpha", installed=INSTALLED, voting=(), install=None, decides="executed"):
        self.status, self.installed, self.voting, self.calls = status, list(installed), dict(voting), []
        self.install_reply, self.decides, self.filed = install or {"ok": True}, decides, 0

    def __call__(self, op, args=None, read=False):
        self.calls.append((op, args))
        if op == "status":
            return {"ok": True, "version": "v0.8.4", "status": self.status}
        if op == "extension_list":
            return {"ok": True, "extensions": self.installed, "next": None}
        if op == "proposal_list":
            return {"ok": True, "proposals": [{"id": i, "title": t, "action": a} for t, (i, a) in self.voting.items()],
                    "next": None}
        if op == "proposal_create":
            self.filed += 1
            self.voting[args["title"]] = (f"P-{self.filed}", args.get("action"))
            return {"ok": True, "proposal": f"P-{self.filed}"}
        if op == "proposal_get":
            return {"ok": True, "proposal": {"status": self.decides, "deadline": 0}}
        if op == "extension_install":
            return self.install_reply
        return {"ok": True}

    def asked(self, op):
        return [args for name, args in self.calls if name == op]


def run(realm, vote=False):
    status, rows = reinstall.survey(realm, registry(), catalog())
    return reinstall.carry_out(realm, status, rows, vote=vote)


def test_the_table_says_how_each_installed_extension_stands_against_the_list():
    _, rows = reinstall.survey(Realm(), registry(), catalog())
    assert {r["id"]: r["state"] for r in rows} == {
        "alpha": "up to date", "beta": "no digest", "gamma": "other version", "delta": "other digest",
        "echo": "not in the list"}


def test_in_setup_each_listed_one_that_is_not_up_to_date_is_installed_at_once_with_its_digest():
    realm = Realm(status="setup")
    rows = run(realm)
    assert realm.asked("extension_install") == [
        {"extension": "beta", "version": "1.0.0", "checksum": D["b"]},
        {"extension": "delta", "version": "1.0.0", "checksum": D["d"]},
        {"extension": "gamma", "version": "2.0.0", "checksum": D["c"]}]
    assert {r["id"]: r.get("result") for r in rows} == {"alpha": None, "beta": "done", "delta": "done",
                                                         "echo": None, "gamma": "done"}
    assert [r["said"] for r in rows if r["id"] == "echo"] == ["left as it is: the release's list does not name it"]


def test_after_the_launch_each_install_is_a_proposal_and_the_founders_yes_carries_it_out():
    realm = Realm()
    rows = run(realm, vote=True)
    assert realm.asked("extension_install") == []  # never a direct call after the launch
    assert [a["action"]["args"]["extension"] for a in realm.asked("proposal_create")] == ["beta", "delta", "gamma"]
    assert all(r["result"] == "done" and r["said"].endswith("carried out") for r in rows if "result" in r)


def test_a_proposal_the_vote_leaves_open_is_said_to_be_proposed_and_not_proposed_again():
    realm = Realm(decides="voting")
    first = run(realm)
    assert [r["said"] for r in first if "result" in r] == ["proposed, number P-1", "proposed, number P-2",
                                                           "proposed, number P-3"]
    assert all(r["result"] == "proposed" for r in first if "result" in r)
    again = run(realm)
    assert realm.filed == 3 and [r["said"] for r in again if "result" in r] == [
        "proposed already, number P-1", "proposed already, number P-2", "proposed already, number P-3"]


def test_a_second_run_on_a_realm_whose_extensions_the_list_names_does_nothing():
    realm = Realm(installed=[{"id": e["id"], "version": e["version"], "digest": e["digest"]}
                             for e in LISTED if e["kind"] == "extension"])
    rows = run(realm, vote=True)
    assert not any("result" in r for r in rows)
    assert not realm.asked("extension_install") and not realm.asked("proposal_create")


def test_a_list_the_catalog_does_not_keep_or_no_list_at_all_installs_nothing():
    with pytest.raises(ValueError, match="not the .* the catalog keeps"):
        reinstall.survey(Realm(), registry(), catalog(sha="0" * 64))
    with pytest.raises(ValueError, match="holds no list for release 0.8.4"):
        reinstall.survey(Realm(), registry(lock=None), catalog())
    with pytest.raises(ValueError, match="the catalog keeps no list for release 0.8.4"):
        reinstall.survey(Realm(), registry(), lambda: {"success": True, "versions": []})


def command(realm, dry_run=False):
    with patch.object(reinstall, "call_op", lambda canister, op, args=None, **kw: realm(op, args, kw.get("read"))), \
            patch.object(reinstall, "registry_caller", lambda *a: registry()), \
            patch("realms.cli.commands.extension._dfx_call",
                  lambda *a, **kw: '{"success": true, "versions": [{"version": "0.8.4", "packages_lock_sha256": "'
                  + hashlib.sha256(LOCK).hexdigest() + '"}]}'):
        reinstall.reinstall_by_list_command("realm-1", "registry-1", "realm-registry-1", "staging", "dev", dry_run)


def test_a_dry_run_shows_the_table_and_installs_nothing(capsys):
    realm = Realm(status="setup")
    command(realm, dry_run=True)
    assert not realm.asked("extension_install")
    assert "no digest" in capsys.readouterr().out


def test_a_refused_install_ends_with_exit_code_1(capsys):
    realm = Realm(status="setup", install={"ok": False, "error": "the trust policy refuses it"})
    with pytest.raises(typer.Exit) as exc:
        command(realm)
    assert exc.value.exit_code == 1 and "refused: the trust policy refuses it" in capsys.readouterr().out


def test_an_open_proposal_counts_as_an_earlier_runs_only_when_it_does_exactly_the_install():
    """Any member chooses a proposal's title: one that has the reinstall's title and does something else, or nothing,
    is not taken for it, and the reinstall is filed. One that does exactly the install is."""
    realm = Realm(decides="voting")
    status, rows = reinstall.survey(realm, registry(), catalog())
    asked = [row for row in rows if row["state"] in (reinstall.OTHER_VERSION, reinstall.NO_DIGEST,
                                                      reinstall.OTHER_DIGEST)]
    decoy, twin = asked[0], asked[1]
    other = reinstall.install_action(decoy)
    other = {**other, "args": {**other["args"], "checksum": "sha256:" + "0" * 64}}
    realm.voting[reinstall.install_title(decoy)] = ("P-90", other)  # its title, another install
    realm.voting["A member's own title"] = ("P-91", reinstall.install_action(twin))  # another title, this install
    done = reinstall.carry_out(realm, status, rows)
    said = {row["id"]: row.get("said") for row in done if "result" in row}
    assert said[decoy["id"]].startswith("proposed, number P-") and said[twin["id"]] == "proposed already, number P-91"
    filed = [args["action"] for args in realm.asked("proposal_create")]
    assert reinstall.install_action(decoy) in filed and reinstall.install_action(twin) not in filed

