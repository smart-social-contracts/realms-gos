"""`realms files reset` wipes a file registry only on a local replica (or with --allow-non-local), only after the
canister id is typed, and only with the file-registry release the product sheet pins, checked by its sha256 first."""

import hashlib
import io
import json
from pathlib import Path

import pytest

from realms.cli.commands import files, local

WASM = b"\0asm-file-registry"
REG = "uxrrr-q7777-77774-qaaaq-cai"
REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def world(monkeypatch, tmp_path):
    state = {"icp": [], "downloads": 0, "served": WASM}

    def run(cmd, **kw):
        state["icp"].append(cmd)
        return type("P", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    def urlopen(url, timeout=None):
        assert url == files.RESET_REGISTRY_URL
        state["downloads"] += 1
        return io.BytesIO(state["served"])

    monkeypatch.setattr(files.subprocess, "run", run)
    monkeypatch.setattr(local, "realms_home", lambda: tmp_path / "home")
    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setattr(files, "RESET_REGISTRY_SHA256", hashlib.sha256(WASM).hexdigest())
    monkeypatch.setattr(files.sys.stdin, "isatty", lambda: False, raising=False)
    return state


def test_a_reset_is_one_reinstall_of_the_pinned_wasm_as_the_identity_given(world):
    files.files_reset_command("local", REG, "alice", confirm_id=REG)
    assert len(world["icp"]) == 1
    cmd = world["icp"][0]
    assert cmd[:4] == ["icp", "canister", "install", REG]
    assert cmd[cmd.index("--mode") + 1] == "reinstall" and cmd[cmd.index("--identity") + 1] == "alice"
    assert Path(cmd[cmd.index("--wasm") + 1]).read_bytes() == WASM
    assert not any("uninstall" in c for c in world["icp"])


@pytest.mark.parametrize("network", ["ic", "staging", "test"])
def test_a_reset_off_a_local_replica_needs_the_flag_and_touches_nothing_without_it(world, network):
    with pytest.raises(RuntimeError, match="--allow-non-local"):
        files.files_reset_command(network, REG, "alice", confirm_id=REG)
    assert world["icp"] == [] and world["downloads"] == 0
    files.files_reset_command(network, REG, "alice", allow_non_local=True, confirm_id=REG)
    assert len(world["icp"]) == 1


def test_a_wasm_that_is_not_the_pinned_one_is_deleted_and_nothing_is_installed(world, tmp_path):
    world["served"] = WASM + b"changed"
    with pytest.raises(RuntimeError, match="not the pinned"):
        files.files_reset_command("local", REG, "alice", confirm_id=REG)
    assert world["icp"] == []
    assert not list((tmp_path / "home").rglob("file_registry.wasm.gz"))


@pytest.mark.parametrize("typed", ["aaaaa-aa", "", None], ids=["another id", "nothing", "no terminal"])
def test_nothing_is_installed_unless_the_canister_id_is_typed(world, typed):
    with pytest.raises(RuntimeError, match="nothing was changed"):
        files.files_reset_command("local", REG, "alice", confirm_id=typed)
    assert world["icp"] == []


def test_the_pin_is_the_file_registry_release_the_product_sheet_names():
    sheet = json.loads((REPO / "casals.json").read_text())
    pinned = [w for w in _wasms(sheet) if w.get("family") == "file-registry"]
    assert pinned, "casals.json names no file-registry wasm"
    assert {(w["source"].split("@")[1].split(":")[0], w["sha256"]) for w in pinned} == {
        (files.RESET_REGISTRY_RELEASE, files.RESET_REGISTRY_SHA256)}


def _wasms(node):
    if isinstance(node, dict):
        if "family" in node and "sha256" in node and "source" in node:
            yield node
        for v in node.values():
            yield from _wasms(v)
    elif isinstance(node, list):
        for v in node:
            yield from _wasms(v)
