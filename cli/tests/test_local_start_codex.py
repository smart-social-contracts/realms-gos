"""``realms local start --codex``: which folders it publishes for a codex, and what it does with the realm."""

import json
from unittest.mock import patch

import pytest
import typer
from typer.testing import CliRunner

from realms.cli.commands import local
from realms.cli.main import app


def package(folder, **manifest):
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps(manifest))
    return folder


@pytest.fixture
def pinned(tmp_path):
    """The codices and extensions of the release v9.9.9; ``built`` collects the pages asked for."""
    package(
        tmp_path / "codices" / "agora", kind="codex", dependencies=["land", "system"]
    )
    package(tmp_path / "codices" / "dominion", kind="codex")
    package(
        tmp_path / "codices" / "broken", kind="codex", dependencies=["land", "nowhere"]
    )
    for ext in ("land", "system", "unused"):
        package(tmp_path / "extensions" / ext, name=ext)
    built = []
    with (
        patch.object(
            local, "fetch_pinned_source", lambda tag, packages: tmp_path / packages
        ),
        patch.object(local, "build_pages", lambda src, ids, what: built.extend(ids)),
    ):
        yield tmp_path, built


def test_a_codex_of_the_release_comes_after_the_extensions_it_needs(pinned):
    root, built = pinned
    assert local.codex_packages("agora", "v9.9.9") == [
        root / "extensions" / "land",
        root / "extensions" / "system",
        root / "codices" / "agora",
    ]
    assert built == ["land", "system"]
    assert local.codex_packages("dominion", "v9.9.9") == [root / "codices" / "dominion"]


def test_a_folder_is_a_codex_too_with_the_extensions_of_the_release(pinned):
    root, _ = pinned
    mine = package(root / "mine", kind="codex", dependencies={"land": "*"})
    assert local.codex_packages(str(mine), "v9.9.9") == [
        root / "extensions" / "land",
        mine,
    ]


@pytest.mark.parametrize(
    "codex, said",
    (
        ("atlantis", "agora, broken, dominion"),
        ("broken", "nowhere"),
    ),
)
def test_what_the_release_does_not_have_is_said_before_anything_starts(
    pinned, capsys, codex, said
):
    with pytest.raises(typer.Exit):
        local.codex_packages(codex, "v9.9.9")
    assert said in capsys.readouterr().out


def test_an_extension_is_not_a_codex(pinned):
    root, _ = pinned
    with pytest.raises(typer.Exit):
        local.codex_packages(str(root / "extensions" / "land"), "v9.9.9")


def test_the_packages_are_those_of_the_realm_that_runs_already():
    with patch.object(local, "load_state", lambda: {"version": "v1.0.0"}):
        assert local.release_tag("v2.0.0", fresh=False) == "v1.0.0"
        assert local.release_tag("v2.0.0", fresh=True) == "v2.0.0"


INVITED = {"ok": True, "invite": {"id": "IN-1", "code": "AAAA-BBBB"}}


def launch(root, status, codex=None, invited=INVITED):
    did = []

    def op(state, name, args=None, **kw):
        if name == "setup_state":
            return {"status": status}
        did.append((name, args))
        return invited

    def setup(**kw):  # the setup steps, then the launch; ``before_launch`` is the last step in setup
        did.append(("setup", kw["codex"]))
        kw["before_launch"]()
        did.append(("setup_launch", None))

    state = {"codex": codex, "port": 8000, "canisters": {"realm_frontend": "abc-cai"}}
    with (
        patch.object(local, "op", op),
        patch.object(local, "require_state", lambda: state),
        patch.object(
            local, "publish_command", lambda paths: did.append(("publish", paths))
        ),
        patch.object(local, "setup_command", setup),
    ):
        local.launch_codex(
            state, [root / "extensions" / "land", root / "codices" / "agora"]
        )
    return did


# An admin invitation is a key to the realm: one person, within a day.
INVITE = ("invite_create", {"profile": "admin", "max_uses": 1, "expires_in": 86400})


def test_a_realm_in_setup_is_invited_to_before_it_launches_and_says_how_to_enter(pinned, capsys):
    """After the launch the realm decides an invitation by its own rules: it is made in setup, where the founder's call
    makes it at once."""
    root, _ = pinned
    paths = [str(root / "extensions" / "land"), str(root / "codices" / "agora")]
    assert launch(root, "setup") == [("publish", paths), ("setup", "agora"), INVITE, ("setup_launch", None)]
    said = capsys.readouterr().out
    assert "http://abc-cai.localhost:8000/" in said and "AAAA-BBBB" in said and "one person, within 24 hours" in said


def test_an_invitation_the_realm_files_for_a_vote_says_so_and_gives_no_code(pinned, capsys):
    filed = {"ok": True, "requires_vote": True, "proposal": "P-7"}
    with patch.object(local, "decided", lambda state, reply: (False, "proposed, number P-7, voted yes: open until 12:00")):
        assert launch(pinned[0], "alpha", codex="agora", invited=filed) == [INVITE]
    said = capsys.readouterr().out
    assert "proposed, number P-7" in said and "takes the realm's vote" in said and "Invitation code" not in said


def test_a_refused_invitation_stops_with_the_realms_reason(pinned, capsys):
    with pytest.raises(typer.Exit):
        launch(pinned[0], "alpha", codex="agora", invited={"ok": False, "error": "you may not hand out admin"})
    assert "you may not hand out admin" in capsys.readouterr().out


def test_another_profile_is_invited_up_to_50_times(pinned):
    did = []
    state = {"port": 8000, "canisters": {"realm_frontend": "abc-cai"}}
    with patch.object(local, "op", lambda state, name, args=None, **kw: did.append((name, args)) or INVITED), \
            patch.object(local, "require_state", lambda: state):
        local.invite_command("member")
    assert did == [("invite_create", {"profile": "member", "max_uses": 50})]


@pytest.mark.parametrize("codex", ["../extensions/land", "agora/..", "..", "a\\b", ""])
def test_a_codex_of_the_release_is_named_by_its_id_alone(pinned, codex):
    with pytest.raises(typer.Exit):
        local.codex_packages(codex, "v9.9.9")


def test_a_realm_that_launched_with_it_only_gives_a_new_code(pinned):
    assert launch(pinned[0], "alpha", codex="agora") == [INVITE]


def test_a_realm_that_launched_with_another_codex_is_left_alone(pinned):
    with pytest.raises(typer.Exit):
        launch(pinned[0], "alpha", codex="dominion")


def test_a_codex_needs_the_pages_of_its_extensions():
    out = CliRunner().invoke(
        app, ["local", "start", "--codex", "agora", "--no-core-ui"]
    )
    assert out.exit_code == 2
