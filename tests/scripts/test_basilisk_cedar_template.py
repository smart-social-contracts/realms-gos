"""Cedar is the only realm_backend pack path.

The plain CPython template is not selectable. These tests pin the leftover-free
recipe, CLI build lines, and docker setup to
``cpython_canister_template_cedar.wasm``.
"""

from __future__ import annotations

import gzip
import hashlib
import shutil
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import basilisk_cedar_template as bct  # noqa: E402
import pack_realm_backend as pack  # noqa: E402

CHECKOUT_SRC = pack.SRC  # the checkout's own source, which no test here writes
FAKE_TEMPLATE = b"fake-wasm cedar"


@pytest.fixture(autouse=True)
def own_source(tmp_path, monkeypatch):
    """A copy of what pack() writes and reads in the source, for each test: it stamps api/setup.py, copies the build
    variant over core/build_variant.py and reads realm_backend.did, and puts the first two back afterwards. On the
    checkout's own files, tests running at once (pytest-xdist) read each other's stamp, and one could put back what
    another had half written."""
    src = tmp_path / "copy" / "src" / "realm_backend"
    (src / "api").mkdir(parents=True)
    (src / "core").mkdir()
    shutil.copyfile(CHECKOUT_SRC / "api" / "setup.py", src / "api" / "setup.py")
    shutil.copyfile(CHECKOUT_SRC / "core" / "build_variant.py", src / "core" / "build_variant.py")
    shutil.copyfile(CHECKOUT_SRC / "realm_backend.did", src / "realm_backend.did")
    monkeypatch.setattr(pack, "SRC", src)
    monkeypatch.setattr(pack, "ACTIVE_VARIANT", src / "core" / "build_variant.py")
    return src


def _write_fake_cedar(path: Path, monkeypatch) -> Path:
    """A stand-in template, and the pin set to its hash for this test."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(FAKE_TEMPLATE)
    monkeypatch.setattr(bct, "CEDAR_TEMPLATE_SHA256", hashlib.sha256(FAKE_TEMPLATE).hexdigest())
    return path


def test_plain_template_name_is_detected():
    assert bct.is_plain_cpython_template("/tmp/cpython_canister_template.wasm")
    assert not bct.is_plain_cpython_template(
        "/tmp/cpython_canister_template_cedar.wasm"
    )


def test_require_cedar_rejects_plain_template(tmp_path):
    plain = tmp_path / bct.PLAIN_TEMPLATE_NAME
    plain.write_bytes(FAKE_TEMPLATE)
    with pytest.raises(SystemExit, match="not a realm_backend pack path"):
        bct._require_cedar_template(plain)


def test_require_cedar_rejects_other_template_name(tmp_path):
    other = tmp_path / "some_other_template.wasm"
    other.write_bytes(FAKE_TEMPLATE)
    with pytest.raises(SystemExit, match="must pack with"):
        bct._require_cedar_template(other)


def test_apply_cedar_overwrites_plain_template_env(tmp_path, monkeypatch):
    dest = _write_fake_cedar(tmp_path / bct.CEDAR_TEMPLATE_NAME, monkeypatch)
    monkeypatch.setattr(bct, "cedar_template_cache_path", lambda: dest)
    env = bct.apply_cedar_template_env(
        {"BASILISK_TEMPLATE_WASM": str(tmp_path / bct.PLAIN_TEMPLATE_NAME)}
    )
    assert env["BASILISK_TEMPLATE_WASM"] == str(dest)
    assert Path(env["BASILISK_TEMPLATE_WASM"]).name == bct.CEDAR_TEMPLATE_NAME
    assert not bct.is_plain_cpython_template(env["BASILISK_TEMPLATE_WASM"])


class _BasiliskRan(Exception):
    """Raised by the stub in place of running basilisk: pack() stops there."""


def _stub_basilisk(monkeypatch):
    captured = {}

    def fake_run(cmd, cwd=None, env=None, check=False):
        captured["cmd"] = cmd
        captured["cwd"] = cwd
        captured["env"] = env
        raise _BasiliskRan

    monkeypatch.setattr(pack.subprocess, "run", fake_run)
    return captured


def test_the_pack_runs_basilisk_with_the_checked_cedar_template(tmp_path, monkeypatch):
    dest = _write_fake_cedar(tmp_path / bct.CEDAR_TEMPLATE_NAME, monkeypatch)
    monkeypatch.setattr(bct, "cedar_template_cache_path", lambda: dest)
    monkeypatch.setenv("BASILISK_TEMPLATE_WASM", str(tmp_path / bct.PLAIN_TEMPLATE_NAME))
    captured = _stub_basilisk(monkeypatch)
    with pytest.raises(_BasiliskRan):
        pack.pack(version="test")
    # Relative to the checkout: basilisk reads types under the first "src" on the entry's path.
    assert captured["cmd"][-2:] == ["realm_backend", "src/realm_backend/main.py"] and captured["cwd"] == pack.ROOT
    assert pack.ROOT / pack.ENTRY == CHECKOUT_SRC / "main.py"
    assert captured["env"]["BASILISK_TEMPLATE_WASM"] == str(dest)
    assert captured["env"]["CANISTER_CANDID_PATH"].endswith("src/realm_backend/realm_backend.did")


def test_the_pack_runs_basilisk_on_a_fixed_hash_seed(tmp_path, monkeypatch):
    dest = _write_fake_cedar(tmp_path / bct.CEDAR_TEMPLATE_NAME, monkeypatch)
    monkeypatch.setattr(bct, "cedar_template_cache_path", lambda: dest)
    monkeypatch.setenv("PYTHONHASHSEED", "random")
    captured = _stub_basilisk(monkeypatch)
    with pytest.raises(_BasiliskRan):
        pack.pack(version="test")
    assert captured["env"]["PYTHONHASHSEED"] == bct.BUILD_HASH_SEED == "0"


def test_the_marketplace_environment_runs_basilisk_on_the_fixed_hash_seed_too(monkeypatch):
    """``marketplace_candid.py`` builds on it."""
    monkeypatch.setattr(bct, "ensure_marketplace_template", lambda: "/pinned/template.wasm")
    env = bct.apply_marketplace_template_env({"PYTHONHASHSEED": "random"})
    assert env["PYTHONHASHSEED"] == bct.BUILD_HASH_SEED and env["BASILISK_TEMPLATE_WASM"] == "/pinned/template.wasm"


def test_every_other_wasm_build_runs_on_a_fixed_hash_seed():
    """The builds that run basilisk without the pack: the release's marketplace, ``up.sh``'s, and the registry's."""
    release = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text()
    step = release.split("- name: Build backend WASM\n", 1)[1].split("\n      - name:", 1)[0]
    seed = step.index("export PYTHONHASHSEED=0")
    assert seed < step.index("pack_realm_backend.py") and seed < step.index("-m basilisk marketplace_backend")
    up = (REPO_ROOT / "scripts" / "up.sh").read_text()
    assert 'PYTHONHASHSEED=0 CANISTER_CANDID_PATH="$PWD/src/marketplace_backend/' in up
    publish = (REPO_ROOT / "scripts" / "publish_build.py").read_text()
    build = publish.split("def _build_backend(", 1)[1].split("\ndef ", 1)[0]
    assert '"PYTHONHASHSEED": "0"' in build and build.index("PYTHONHASHSEED") < build.index('"-m", "basilisk"')


def test_the_pack_stops_before_basilisk_on_a_template_that_does_not_match(tmp_path, monkeypatch):
    dest = _write_fake_cedar(tmp_path / bct.CEDAR_TEMPLATE_NAME, monkeypatch)
    dest.write_bytes(FAKE_TEMPLATE + b" replaced")
    monkeypatch.setattr(bct, "cedar_template_cache_path", lambda: dest)
    captured = _stub_basilisk(monkeypatch)
    with pytest.raises(SystemExit, match="refusing to pack"):
        pack.pack(version="test")
    assert captured == {}  # basilisk never ran


def test_the_pin_is_a_sha256():
    assert len(bct.CEDAR_TEMPLATE_SHA256) == 64
    assert set(bct.CEDAR_TEMPLATE_SHA256) <= set("0123456789abcdef")


def test_a_template_with_other_bytes_is_refused(tmp_path, monkeypatch):
    """The name and the version are right, the bytes are not (realms-gos#793:
    any bytes that held the symbol name used to be accepted)."""
    dest = _write_fake_cedar(tmp_path / bct.CEDAR_TEMPLATE_NAME, monkeypatch)
    dest.write_bytes(b"NOT A BASILISK TEMPLATE ... sandbox_sha256 ...")
    with pytest.raises(SystemExit, match="refusing to pack"):
        bct._require_cedar_template(dest)


def test_a_cached_template_is_checked_on_every_use(tmp_path, monkeypatch):
    """A cache that was right when fetched and changed since is refused: the
    check is not only on download."""
    dest = _write_fake_cedar(tmp_path / "cache" / bct.CEDAR_TEMPLATE_NAME, monkeypatch)
    monkeypatch.setattr(bct, "cedar_template_cache_path", lambda: dest)
    assert bct.ensure_cedar_template() == str(dest)
    dest.write_bytes(FAKE_TEMPLATE + b" changed")
    with pytest.raises(SystemExit, match="refusing to pack"):
        bct.ensure_cedar_template()
    with pytest.raises(SystemExit, match="refusing to pack"):
        bct.apply_cedar_template_env({})


def _serve(monkeypatch, payload: bytes):
    import urllib.request

    fetched = []

    def fake_urlretrieve(url, filename):
        fetched.append(url)
        Path(filename).write_bytes(payload)

    monkeypatch.setattr(urllib.request, "urlretrieve", fake_urlretrieve)
    return fetched


def test_a_download_that_does_not_match_never_reaches_the_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(bct, "CEDAR_TEMPLATE_SHA256", hashlib.sha256(FAKE_TEMPLATE).hexdigest())
    dest = tmp_path / "cache" / bct.CEDAR_TEMPLATE_NAME
    monkeypatch.setattr(bct, "cedar_template_cache_path", lambda: dest)
    fetched = _serve(monkeypatch, b"NOT A BASILISK TEMPLATE ... sandbox_sha256 ...")
    with pytest.raises(SystemExit, match="refusing to pack"):
        bct.ensure_cedar_template()
    assert fetched == [bct.CEDAR_TEMPLATE_URL]
    assert not dest.exists()
    assert list(dest.parent.iterdir()) == []  # no partial file left behind


def test_a_download_that_matches_is_cached_and_used(tmp_path, monkeypatch):
    monkeypatch.setattr(bct, "CEDAR_TEMPLATE_SHA256", hashlib.sha256(FAKE_TEMPLATE).hexdigest())
    dest = tmp_path / "cache" / bct.CEDAR_TEMPLATE_NAME
    monkeypatch.setattr(bct, "cedar_template_cache_path", lambda: dest)
    fetched = _serve(monkeypatch, FAKE_TEMPLATE)
    assert bct.ensure_cedar_template() == str(dest)
    assert dest.read_bytes() == FAKE_TEMPLATE
    assert bct.ensure_cedar_template() == str(dest)  # the second use reads the cache
    assert fetched == [bct.CEDAR_TEMPLATE_URL]


def test_setup_docker_dev_env_downloads_cedar_not_plain():
    text = (REPO_ROOT / "scripts" / "setup_docker_dev_env.sh").read_text()
    assert 'TEMPLATE="cpython_canister_template_cedar.wasm"' in text
    assert 'TEMPLATE="cpython_canister_template.wasm"' not in text
    # Versioned release, not the rolling asset that changes on every basilisk main build.
    assert "releases/download/v$BASILISK_VER/$TEMPLATE" in text
    assert "cpython-wasm-3.13.0-ic1" not in text


def test_cedar_template_pin_matches_requirements():
    req = (REPO_ROOT / "requirements.txt").read_text()
    assert f"ic-basilisk=={bct.CEDAR_TEMPLATE_BASILISK_VERSION}\n" in req
    assert bct.CEDAR_TEMPLATE_URL.endswith(
        f"/v{bct.CEDAR_TEMPLATE_BASILISK_VERSION}/{bct.CEDAR_TEMPLATE_NAME}"
    )
    assert f"v{bct.CEDAR_TEMPLATE_BASILISK_VERSION}" in str(bct.cedar_template_cache_path())


def test_mundus_leftover_free_uses_pack_script():
    text = (REPO_ROOT / "cli" / "realms" / "cli" / "commands" / "mundus.py").read_text()
    assert "pack_realm_backend.py" in text
    assert '["python", "-m", "basilisk", "realm_backend"' not in text


def test_build_base_wasm_dry_run_still_pins_cedar(tmp_path, monkeypatch):
    dest = _write_fake_cedar(tmp_path / bct.CEDAR_TEMPLATE_NAME, monkeypatch)
    monkeypatch.setattr(bct, "cedar_template_cache_path", lambda: dest)
    monkeypatch.setenv("BASILISK_TEMPLATE_WASM", str(tmp_path / bct.PLAIN_TEMPLATE_NAME))

    import build_base_wasm as bbw

    monkeypatch.setattr(bbw, "apply_cedar_template_env", bct.apply_cedar_template_env)
    out = bbw._run_basilisk(REPO_ROOT, dry_run=True)
    assert out.name == "realm_backend.wasm"


# What a realm packed on the plain template holds, measured on a real fallback pack (26 Nov 2026): the
# sandbox_sha256 symbol and the bundled Python's _basilisk_cedar, but no Cedar engine.
PLAIN_BUILD = b"\0asm sandbox_sha256 _basilisk_cedar"
CEDAR_BUILD = PLAIN_BUILD + b" cedar-policy-core-4.12.0/src/ast/request.rs"


def test_a_wasm_without_the_cedar_engine_is_refused(tmp_path):
    wasm = tmp_path / "realm_backend.wasm"
    wasm.write_bytes(PLAIN_BUILD)
    with pytest.raises(SystemExit, match="has no Cedar engine"):
        bct.require_cedar_build(wasm)
    wasm.write_bytes(CEDAR_BUILD)
    bct.require_cedar_build(wasm)


def _stub_basilisk_writing(wasm: Path, payload: bytes):
    def fake_run(cmd, cwd=None, env=None, check=False):
        wasm.parent.mkdir(parents=True, exist_ok=True)
        wasm.write_bytes(payload)
        return type("Done", (), {"returncode": 0})()

    return fake_run


@pytest.mark.parametrize("payload, refused", [(PLAIN_BUILD, True), (CEDAR_BUILD, False)], ids=["plain", "cedar"])
def test_the_pack_checks_the_wasm_basilisk_built(tmp_path, monkeypatch, payload, refused):
    dest = _write_fake_cedar(tmp_path / bct.CEDAR_TEMPLATE_NAME, monkeypatch)
    monkeypatch.setattr(bct, "cedar_template_cache_path", lambda: dest)
    wasm = tmp_path / ".basilisk" / "realm_backend" / "realm_backend.wasm"
    monkeypatch.setattr(pack, "WASM", wasm)
    monkeypatch.setattr(pack.subprocess, "run", _stub_basilisk_writing(wasm, payload))
    if refused:
        with pytest.raises(SystemExit, match="has no Cedar engine"):
            pack.pack(version="test")
    else:
        assert pack.pack(version="test") == wasm


@pytest.mark.parametrize(
    "payload, stops_at", [(PLAIN_BUILD, "has no Cedar engine"), (CEDAR_BUILD, "candid file")], ids=["plain", "cedar"]
)
def test_build_base_wasm_checks_the_wasm_basilisk_built(tmp_path, monkeypatch, payload, stops_at):
    """A Cedar wasm passes the check and stops later, at the candid file this stub does not write."""
    dest = _write_fake_cedar(tmp_path / bct.CEDAR_TEMPLATE_NAME, monkeypatch)
    monkeypatch.setattr(bct, "cedar_template_cache_path", lambda: dest)
    monkeypatch.delenv("CANISTER_CANDID_PATH", raising=False)
    root = tmp_path / "repo"
    (root / "src" / "realm_backend").mkdir(parents=True)
    (root / "src" / "realm_backend" / "main.py").write_text("")
    wasm = root / ".basilisk" / "realm_backend" / "realm_backend.wasm"

    import build_base_wasm as bbw

    monkeypatch.setattr(bbw, "apply_cedar_template_env", bct.apply_cedar_template_env)
    monkeypatch.setattr(bbw.subprocess, "run", _stub_basilisk_writing(wasm, payload))
    with pytest.raises(SystemExit, match=stops_at):
        bbw._run_basilisk(root, dry_run=False)


def test_no_python_a_realm_bundles_names_the_cedar_engine_marker():
    """Otherwise a realm packed on the plain template would carry the marker in its Python and pass the check."""
    import importlib.util

    roots = [REPO_ROOT / "src" / "realm_backend"]
    for name in ("ic_basilisk_toolkit", "ic_python_db", "ic_python_logging", "basilisk"):
        spec = importlib.util.find_spec(name)
        if spec and spec.submodule_search_locations:
            roots += [Path(p) for p in spec.submodule_search_locations]
    marker = bct.CEDAR_ENGINE_MARKER
    named = [str(f) for root in roots for f in root.rglob("*.py") if marker in f.read_bytes()]
    assert named == []


# ── one wasm, one .wasm.gz ──────────────────────────────────────────────────

WASM = b"\0asm\x01\0\0\0" + bytes(range(256)) * 64


def test_the_release_gzip_of_a_wasm_is_the_same_whenever_it_is_made(tmp_path, monkeypatch):
    wasm = tmp_path / "realm_backend.wasm"
    wasm.write_bytes(WASM)
    monkeypatch.setattr(pack, "embed_candid_service_metadata", lambda *_: None)
    first = pack.release_gzip(wasm).read_bytes()
    monkeypatch.setattr(time, "time", lambda: 2_000_000_000.0)  # another moment
    second = pack.release_gzip(wasm).read_bytes()
    assert first == second and first[4:8] == bytes(4) and gzip.decompress(first) == WASM  # MTIME 0


def test_the_base_wasm_gzip_is_the_same_whenever_it_is_made(tmp_path, monkeypatch):
    import build_base_wasm as bbw

    wasm = tmp_path / "realm_backend.wasm"
    wasm.write_bytes(WASM)
    first = bbw._gzip(wasm).read_bytes()
    monkeypatch.setattr(time, "time", lambda: 2_000_000_000.0)
    second = bbw._gzip(wasm).read_bytes()
    assert first == second and first[4:8] == bytes(4) and gzip.decompress(first) == WASM


def test_the_release_gzips_the_marketplace_wasm_with_no_name_or_time():
    release = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text()
    step = release.split("- name: Build backend WASM\n", 1)[1].split("\n      - name:", 1)[0]
    assert "gzip -nkf .basilisk/marketplace_backend/marketplace_backend.wasm" in step
    assert not [line for line in step.splitlines() if "gzip -" in line and "gzip -n" not in line]
