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


def launch(root, status, codex=None):
    did = []

    def op(state, name, args=None, **kw):
        if name == "setup_state":
            return {"status": status}
        did.append((name, args))
        return {"invite": {"code": "AAAA-BBBB"}}

    state = {"codex": codex, "port": 8000, "canisters": {"realm_frontend": "abc-cai"}}
    with (
        patch.object(local, "op", op),
        patch.object(local, "require_state", lambda: state),
        patch.object(
            local, "publish_command", lambda paths: did.append(("publish", paths))
        ),
        patch.object(
            local, "setup_command", lambda **kw: did.append(("setup", kw["codex"]))
        ),
    ):
        local.launch_codex(
            state, [root / "extensions" / "land", root / "codices" / "agora"]
        )
    return did


INVITE = ("invite_create", {"profile": "admin", "max_uses": 50})


def test_a_realm_in_setup_launches_with_the_codex_and_says_how_to_enter(pinned, capsys):
    root, _ = pinned
    paths = [str(root / "extensions" / "land"), str(root / "codices" / "agora")]
    assert launch(root, "setup") == [("publish", paths), ("setup", "agora"), INVITE]
    said = capsys.readouterr().out
    assert "http://abc-cai.localhost:8000/" in said and "AAAA-BBBB" in said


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
